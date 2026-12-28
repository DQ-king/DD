"""Explicit Jira desk reads. Keep descriptions, comments and metadata out of snapshots."""

import hashlib
import json
import re
import time
from contextlib import contextmanager
from datetime import datetime, timedelta

import httpx
from pydantic import Field
from sqlalchemy import select

from .business import repositories
from .contracts import Closed, Problem
from .database import JiraChange
from .domain import ReadFailure
from .preferences import board_allowed, scoped
from .recent import RecentItem, RecentResult, date_range
from .roster import PROJECT
from .sources import JiraCloudSource

FIX = "FMS"
FIELDS = "summary,status,priority,assignee,created,issuetype,project,updated,issuelinks,fixVersions"
BAD_RESPONSE = (KeyError, IndexError, TypeError, ValueError, AttributeError, RecursionError)
GATES = {
    "DESIGNING": "已明确方案并创建 GitLab 工作项",
    "DEVELOPING": "工作项已到计划开始日",
    "IN CODE REVIEW": "工作项已关联 MR",
    "WAITING GCP": "所有关联 MR 的当前提交均已评审且无阻塞",
}


def digest(*value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def is_task(name):
    return name.strip().casefold() in {"task", "任务"}


def is_fix(name):
    return is_task(name) or re.sub(r"[ _-]", "", name.casefold()) in {
        "bugfix",
        "缺陷修复",
        "问题修复",
    }


def fix_reporter(cfg):
    if cfg.personal and cfg.jira_auth_mode == "bearer":
        return cfg.fix_reporter
    return ""


def fix_allowed(cfg, data):
    return board_allowed(cfg, FIX) and (
        bool(fix_reporter(cfg.board_config()))
        or any(p.key != FIX and board_allowed(cfg, p.key) for p in data.projects)
    )


def numeric(value):
    if not re.fullmatch("[0-9]{1,24}", str(value)):
        raise ValueError
    return str(value)


def linked(fields, project=None):
    for link in fields["issuelinks"]:
        for side in ("outward", "inward"):
            if side + "Issue" in link:
                other = link[side + "Issue"]
                if re.fullmatch(r"[A-Z][A-Z0-9_]{1,23}-[0-9]{1,24}", other["key"]) and (
                    not project or other["key"].startswith(project + "-")
                ):
                    yield other, side, link["type"]


def text_only(content):
    # Jira Cloud descriptions can use Atlassian Document Format. Never render upstream HTML.
    if isinstance(content, str):
        return content
    if not content:
        return ""
    if content.get("type") == "hardBreak":
        return "\n"
    value = content.get("text", "") + "".join(text_only(c) for c in content.get("content", []))
    return value + ("\n" if content.get("type") in ("paragraph", "heading", "listItem") else "")


class JiraDetail(Closed):
    key: str
    url: str
    title: str
    description: str
    status: str
    kind: str
    owner: str
    members: dict[str, str]
    versions: list[str]
    related: dict[str, str]
    fix: bool
    snapshot: str
    writable: bool
    create_block: str
    pending: str
    repos: list[str] = Field(default_factory=list)
    gitlab: bool = False
    work_item: str = ""
    account_field: str = "name"


class JiraChoices(Closed):
    versions: dict[str, str] = Field(default_factory=dict)
    links: dict[str, str] = Field(default_factory=dict)
    transitions: dict[str, str] = Field(default_factory=dict)
    status_names: dict[str, str] = Field(default_factory=dict)
    gates: dict[str, str] = Field(default_factory=dict)
    kind: str = ""
    members: dict[str, str] = Field(default_factory=dict)


class Desk:
    def __init__(self, directory, project, transport=None):
        self.directory = directory
        self.client_transport = transport
        self.data = data = directory.read()
        base = directory.cfg
        self.project = data.project(project)
        self.cfg = cfg = scoped(base, self.project)
        if (
            not base.access_key
            or not board_allowed(base, project)
            or not cfg.jira_token
            or "jira" in data.paused_connections
        ):
            raise Problem(403, "请核对 Jira 连接和项目配置。")
        self.can_fix = board_allowed(base, FIX)
        self.projects = {p.key for p in data.projects if board_allowed(base, p.key)}
        self.fix_people = dict(cfg.people)
        if FIX in self.projects:
            selected = scoped(base, data.project(FIX)).people
            if cfg.personal:
                self.fix_people.update(selected)
            else:
                self.fix_people = {k: v for k, v in cfg.people.items() if k in selected}
        self.manual = cfg.personal or (
            cfg.jira_write_enabled
            and project == PROJECT
            and self.can_fix
            and cfg.jira_auth_mode == "bearer"
        )
        self.gitlab = bool(
            cfg.personal
            and cfg.gitlab_token
            and cfg.gitlab_url
            and "gitlab" not in data.paused_connections
        )
        dc = cfg.jira_auth_mode == "bearer"
        self.identity = "name" if dc else "accountId"
        token = cfg.jira_token.get_secret_value()
        self.client = httpx.Client(
            base_url=cfg.jira_url.rstrip("/") + ("/rest/api/2/" if dc else "/rest/api/3/"),
            transport=transport,
            timeout=cfg.request_timeout_seconds,
            follow_redirects=False,
            trust_env=False,
            auth=None if dc else (cfg.jira_account, token),
            headers={
                "Accept": "application/json",
                **({"Authorization": "Bearer " + token} if dc else {}),
            },
        )

    def guard(self, session=None):
        if not self.directory.matches(self.cfg, self.data.revision, session):
            raise Problem(409, "项目或成员配置已变化，请重新读取。")

    def get(self, path, **params):
        response = self.client.get(path, params=params)
        if response.status_code != 200:
            if response.status_code in (401, 403, 404):
                raise Problem(403, "无法读取 Jira 事项或配置，请检查编号、权限与连接。")
            raise Problem(502, "Jira 读取失败，请稍后刷新。")
        value = response.json()
        if isinstance(value, dict) and (value.get("errorMessages") or value.get("warningMessages")):
            raise ValueError
        return value

    def actor(self):
        me = self.get("myself")
        if (
            me["active"] is not True
            or not me[self.identity]
            or (
                not self.cfg.personal
                and self.cfg.jira_account
                and self.cfg.jira_account != me[self.identity]
            )
        ):
            raise Problem(403, "无法核验当前 Jira 账号。")
        return me[self.identity]

    def body(self, value):
        if self.identity == "name":
            return value
        return {
            "type": "doc",
            "version": 1,
            "content": [
                {"type": "paragraph", "content": [{"type": "text", "text": line}] if line else []}
                for line in value.replace("\r\n", "\n").split("\n")
            ],
        }

    def fix_types(self):
        data = self.get("project/FMS")
        if data["key"] != FIX:
            raise ValueError
        return [k for k in data["issueTypes"] if k.get("subtask") is False and is_fix(k["name"])]

    def fix_kind(self):
        tasks = [numeric(k["id"]) for k in self.fix_types() if is_task(k["name"])]
        if len(tasks) != 1:
            raise Problem(
                409, "FMS 中未找到唯一的 Task（任务）类型，已停止建单。请核对 Jira 项目设置。"
            )
        return tasks[0]

    def load(self, key):
        project = key.partition("-")[0]
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,23}-[0-9]{1,24}", key) or not (
            self.cfg.personal or project == self.project.key or (project == FIX and self.can_fix)
        ):
            raise Problem(403, "请先在项目管理中登记来源项目。")
        issue = self.get("issue/" + key, fields=FIELDS + ",description")
        f = issue["fields"]
        # Dashboard filters apply to the list, never to manual lookups or post-transfer verification.
        if issue["key"] != key or f["project"]["key"] != project:
            raise Problem(409, "Jira 返回的编号或项目与请求不一致。")
        if not self.cfg.personal:
            people = self.fix_people if project == FIX else self.cfg.people
            if (
                (f.get("assignee") or {}).get(self.identity) not in people
                or (
                    project == FIX
                    and self.project.key != FIX
                    and (not is_fix(f["issuetype"]["name"]) or not any(linked(f, self.project.key)))
                )
                or (
                    project != FIX
                    and not self.cfg._any_jira_type
                    and str(f["issuetype"]["id"]) not in self.cfg.kinds
                )
            ):
                raise Problem(403, "事项不在服务端读取范围内。")
        return issue

    def slot(self, issue):
        return digest(self.cfg.jira_url.rstrip("/"), numeric(issue["id"]))

    def work_fingerprint(self, issue):
        return digest(self.slot(issue), "gitlab", self.cfg.gitlab_url.rstrip("/"))

    def detail(self, issue):
        f = issue["fields"]
        project = f["project"]["key"]
        fix = project == FIX
        related = {}
        if "issuelinks" in f:
            for other, side, kind in linked(f):
                target = other["key"].partition("-")[0]
                if (
                    fix and target != FIX and (self.cfg.personal or target == self.project.key)
                ) or (not fix and self.can_fix and target == FIX):
                    related[other["key"]] = kind[side]
        block = ""
        if not fix:
            if not self.can_fix:
                block = "当前部署未接入 FMS。"
            elif "issuelinks" not in f:
                block = "无法核验 Issue Links，已停用创建。"
            elif not self.cfg.personal and f["issuetype"]["name"].casefold() not in {
                "bug",
                "defect",
                "缺陷",
                "故障",
                "问题",
            }:
                block = "当前服务端仅允许现场缺陷创建 Fix。"
            elif any(
                is_fix(other.get("fields", {}).get("issuetype", {}).get("name", "Task"))
                for other, _, _ in linked(f, FIX)
            ):
                block = "已有 FMS 关联，请先核对已有 Fix。"
        assignee = f.get("assignee") or {}
        owner = assignee.get(self.identity, "")
        members = dict(self.fix_people if fix else self.cfg.people)
        if owner:
            members.setdefault(owner, assignee.get("displayName") or owner)
        with self.directory.db.session() as session:
            pending = session.scalar(
                select(JiraChange.action).where(JiraChange.slot == self.slot(issue))
            )
            previous = session.scalar(
                select(JiraChange).where(
                    JiraChange.fingerprint == self.work_fingerprint(issue),
                    JiraChange.state == "VERIFIED",
                )
            )
        repo_project = self.project
        if not fix:
            repo_project = self.data.project(project) if project in self.projects else None
        elif self.project.key == FIX or not any(
            k.startswith(self.project.key + "-") for k in related
        ):
            source_keys = {
                k.partition("-")[0] for k in related if k.partition("-")[0] in self.projects
            }
            if len(source_keys) == 1:
                repo_project = self.data.project(next(iter(source_keys)))
            elif self.project.key != FIX:
                repo_project = None
        work_item = ""
        if previous and self.gitlab:
            from .gitlab_items import item_url

            work_item = item_url(self, previous.proof)
        return JiraDetail(
            key=issue["key"],
            url=self.cfg.jira_url.rstrip("/") + "/browse/" + issue["key"],
            title=f["summary"],
            description=text_only(f.get("description")).strip(),
            kind=f["issuetype"]["name"],
            status=f["status"]["name"],
            owner=owner,
            members=members,
            gitlab=self.gitlab,
            repos=repositories(self.cfg, repo_project) if repo_project else [],
            account_field=self.identity,
            work_item=work_item,
            versions=[v["name"] for v in f.get("fixVersions", [])],
            related=related,
            fix=fix,
            snapshot=digest(self.cfg.namespace, self.data.revision, issue, self.fix_people),
            writable=self.manual,
            create_block=block,
            pending=pending or "",
        )

    def choices(self, detail, action):
        if not detail.writable:
            raise Problem(403, "当前服务端为只读部署。")
        if action == "follow":
            return JiraChoices(members=detail.members)
        if action == "create" and not detail.fix:
            if detail.create_block:
                raise Problem(409, detail.create_block)
            if not self.cfg.personal and self.actor() != detail.owner:
                raise Problem(409, "请先将原单转给当前账号。")
            links = {}
            self.link_names = {}
            for kind in self.get("issueLinkType")["issueLinkTypes"]:
                self.link_names[numeric(kind["id"])] = kind["name"]
                for side in ("outward", "inward"):
                    links[numeric(kind["id"]) + "-" + side] = kind[side] + " · " + kind["name"]
            return JiraChoices(kind=self.fix_kind(), links=links, members=self.fix_people)
        if not detail.fix:
            raise Problem(422, "请在 FMS 事项中选择版本和状态。")
        if action == "version":
            return JiraChoices(
                versions={
                    numeric(v["id"]): v["name"]
                    for v in self.get("project/FMS/versions")
                    if not v.get("archived")
                }
            )
        if action == "transition":
            moves = self.get("issue/" + detail.key + "/transitions")["transitions"]
            valid, names, gates = {}, {}, {}
            for move in moves:
                target = move["to"]
                name = target["name"].strip()
                number = numeric(move["id"])
                if not name or number in valid:
                    raise Problem(409, "无法唯一确认流转，请刷新。")
                names[number] = name
                same = sum(m["to"]["name"].strip().casefold() == name.casefold() for m in moves)
                if not self.cfg.personal and (
                    same != 1
                    or name.upper() not in GATES
                    or target.get("statusCategory", {}).get("key") == "done"
                ):
                    continue
                valid[number] = (
                    name if same == 1 else f"{name} · {move.get('name', '流转')} #{number}"
                )
                if target.get("statusCategory", {}).get("key") == "done" or name.upper() == "DONE":
                    gates[number] = "业务验收已完成，确认由本人将此事项置为完成状态"
                elif name.upper() in GATES:
                    gates[number] = GATES[name.upper()]
            return JiraChoices(transitions=valid, status_names=names, gates=gates)
        raise Problem(422, "操作与事项不匹配。")

    def fixes(self, days=None, start=None, through=None, *, all_projects=False, match="combined"):
        if not self.can_fix:
            raise Problem(403, "当前部署未接入 FMS。")
        data, base = self.data, self.directory.cfg
        sources = {
            p.key: scoped(base, p).people
            for p in data.projects
            if p.key != FIX
            and p.key in self.projects
            and (all_projects or self.project.key in {FIX, p.key})
        }
        selected = {a: name for group in sources.values() for a, name in group.items()}
        if FIX in self.projects:
            fms = scoped(base, data.project(FIX)).people
            selected = {a: name for a, name in selected.items() if a in fms}
        cfg = self.cfg
        reporter = fix_reporter(cfg) if match != "linked" else ""
        if match == "reported" and not reporter:
            raise Problem(422, "当前连接未配置 FMS 报告人。")
        if not selected and not reporter:
            raise Problem(403, "请核对来源项目和 FMS 的已选成员。")
        names = dict(selected) if match != "reported" else {}
        now = datetime.now(cfg.tz)
        if days is not None and (start or through):
            raise Problem(422, "更新时间只能选一种范围。")
        start, through = date_range(now.date(), start, through, 90 if days is None else days)
        people = ",".join(f'"{a}"' for a in sorted(selected))
        owner = "assignee in (" + people + ")"
        if cfg.uses_fms:
            group = "assignee in (membersOf(FMS))"
            if cfg._team:
                group = f'({group} OR assignee = "{cfg.jira_account}")'
            owner = group if len(people) > 4000 else owner + " AND " + group
        if reporter:
            by_reporter = f'reporter = "{reporter}"'
            owner = (
                by_reporter
                if not selected or match == "reported"
                else f"(({owner}) OR {by_reporter})"
            )
        types = {numeric(t["id"]) for t in self.fix_types()}
        if not types:
            raise Problem(409, "FMS 未找到 Task 或历史 Bugfix 类型。")
        kind_ids = ",".join(sorted(types))
        # Widen Jira date literals (account timezone), then trim in the business timezone.
        since = (
            ""
            if days == 0
            else (
                f' AND updated >= "{start - timedelta(days=2)}"'
                f' AND updated < "{through + timedelta(days=3)}"'
            )
        )
        params = {
            "fields": FIELDS + (",reporter" if reporter else ""),
            "maxResults": cfg.page_size,
            "jql": f'project = "FMS" AND issuetype in ({kind_ids}) AND {owner}{since} ORDER BY id DESC',
        }
        source = JiraCloudSource(cfg, self.client_transport)

        def parse(issue):
            f = issue["fields"]
            if (
                f["project"]["key"] != FIX
                or not re.fullmatch(r"FMS-\d+", issue["key"])
                or str(f["issuetype"]["id"]) not in types
                or not is_fix(f["issuetype"]["name"])
            ):
                raise ValueError
            assignee = f.get("assignee") or {}
            who = assignee.get(self.identity)
            reported = bool(reporter) and (f.get("reporter") or {}).get("name") == reporter
            if match == "reported" and not reported:
                return None
            if not reported and who not in selected:
                return None
            # Jira may omit Issue Links when a field is hidden. The reporter
            # still identifies an FMS task, but does not prove a site link.
            if reported and f.get("issuelinks") is None:
                f = {**f, "issuelinks": []}
            origins = sorted(
                {
                    o["key"]
                    for key, group in sources.items()
                    if reported or who in group
                    for o, _, _ in linked(f, key)
                }
            )
            # An unlinked Task belongs in FMS, never attribute it to an arbitrary site.
            if not origins and not (reported and (all_projects or self.project.key == FIX)):
                return None
            stamp = datetime.fromisoformat(f["updated"])
            if not stamp.tzinfo:
                raise ValueError
            if not start <= stamp.astimezone(cfg.tz).date() <= through or stamp > now:
                return None
            who = who or "(unassigned)"
            name = names.setdefault(
                who, assignee.get("displayName") or ("未分配" if who == "(unassigned)" else who)
            )
            row = source._row(issue, str(f["issuetype"]["id"]), who, f["issuetype"]["name"], name)
            return RecentItem(
                **row.fact.model_dump(),
                account=who,
                reporter=reporter if reported else "",
                updated_at=stamp,
                versions=[v["name"] for v in f["fixVersions"]],
                origins=origins,
            )

        cursor = None
        rows = {}
        deadline = time.monotonic() + 40
        for _ in range(cfg.max_pages):
            self.guard()
            if self.identity == "accountId" and cursor:
                params["nextPageToken"] = cursor
            page = source._page(params, cursor, parse)
            for item in page.rows:
                if item.key in rows:
                    raise Problem(409, "Fix 分页结果有变化，请刷新。")
                rows[item.key] = item
            cursor = page.cursor
            if not cursor:
                return RecentResult(
                    project="*" if all_projects else self.project.key,
                    start=start,
                    through=through,
                    cutoff=now,
                    people=names,
                    items=sorted(rows.values(), key=lambda i: i.updated_at, reverse=True),
                )
            if time.monotonic() > deadline:
                break
        raise Problem(502, "Fix 数量或耗时超限，请缩短查询时间。")


@contextmanager
def open_desk(directory, project, transport=None):
    desk = Desk(directory, project, transport)
    try:
        with desk.client:
            yield desk
            desk.guard()
    except ReadFailure as exc:
        raise Problem(502, exc.reason) from None
    except httpx.HTTPError:
        raise Problem(502, "Jira 连接失败，请检查网络。") from None
    except BAD_RESPONSE:
        raise Problem(502, "无法核验 Jira 数据，请核对字段、类型和权限。") from None
