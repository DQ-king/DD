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


def is_fix(name):
    return re.sub(r"[ _-]", "", name.casefold()) in {"bugfix", "缺陷修复", "问题修复"}


def fix_allowed(cfg, data):
    return (
        cfg.jira_home
        and cfg.board_config().jira_auth_mode == "bearer"
        and any(p.key == PROJECT and p.bugfix_key == FIX for p in data.projects)
        and all(board_allowed(cfg, k) for k in (PROJECT, FIX))
    )


def numeric(value):
    if not re.fullmatch("[0-9]{1,24}", str(value)):
        raise ValueError
    return str(value)


def linked(fields, project):
    for link in fields["issuelinks"]:
        for side in ("outward", "inward"):
            if side + "Issue" in link:
                other = link[side + "Issue"]
                if re.fullmatch(project + "-[0-9]{1,24}", other["key"]):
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


class JiraChoices(Closed):
    versions: dict[str, str] = Field(default_factory=dict)
    links: dict[str, str] = Field(default_factory=dict)
    transitions: dict[str, str] = Field(default_factory=dict)
    gates: dict[str, str] = Field(default_factory=dict)
    kind: str = ""
    members: dict[str, str] = Field(default_factory=dict)


class Desk:
    def __init__(self, directory, project, transport=None):
        self.directory = directory
        self.client_transport = transport
        self.data = data = directory.read()
        base = directory.cfg
        self.cfg = cfg = scoped(base, data.project(project))
        if (
            not base.access_key
            or not board_allowed(base, project)
            or not cfg.people
            or "jira" in data.paused_connections
        ):
            raise Problem(403, "请核对 Jira 连接、项目授权和已选成员。")
        self.pilot = project == PROJECT and fix_allowed(base, data)
        self.fix_people = dict(cfg.people) if self.pilot else {}
        if self.pilot and any(p.key == FIX for p in data.projects):
            selected = scoped(base, data.project(FIX)).people
            self.fix_people = {k: v for k, v in cfg.people.items() if k in selected}
        dc = cfg.jira_auth_mode == "bearer"
        self.identity = "name" if dc else "accountId"
        token = cfg.jira_token.get_secret_value()
        self.client = httpx.Client(
            base_url=cfg.jira_url.rstrip("/") + ("/rest/api/2/" if dc else "/rest/api/3/"),
            transport=transport,
            timeout=cfg.request_timeout_seconds,
            follow_redirects=False,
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
            or not me["name"]
            or (self.cfg.jira_account and self.cfg.jira_account != me["name"])
        ):
            raise Problem(403, "无法核验当前 Jira 账号。")
        return me["name"]

    def fix_kind(self):
        data = self.get("project/FMS")
        if data["key"] != FIX:
            raise ValueError
        valid = [k for k in data["issueTypes"] if k.get("subtask") is False and is_fix(k["name"])]
        if len(valid) != 1:
            raise Problem(409, "FMS 未找到唯一的 Bugfix 类型，请核对 Jira 项目设置。")
        return numeric(valid[0]["id"])

    def load(self, key):
        own = re.fullmatch(self.cfg.project + r"-\d{1,24}", key)
        fix = self.pilot and bool(re.fullmatch(r"FMS-\d{1,24}", key))
        if not own and not fix:
            raise Problem(403, "事项不属于已授权项目。")
        issue = self.get("issue/" + key, fields=FIELDS + ",description")
        f = issue["fields"]
        people = self.fix_people if fix else self.cfg.people
        if (
            issue["key"] != key
            or f["project"]["key"] != key.split("-")[0]
            or (f["assignee"] or {}).get(self.identity) not in people
            or (
                not fix
                and not self.cfg._any_jira_type
                and str(f["issuetype"]["id"]) not in self.cfg.kinds
            )
            or (fix and (not is_fix(f["issuetype"]["name"]) or not any(linked(f, PROJECT))))
        ):
            raise Problem(403, "事项已转派或不在当前项目、成员和关联范围内。")
        # Explicit lookups by number are independent of the automatic collection window.
        return issue

    def slot(self, issue):
        return digest(self.cfg.jira_url.rstrip("/"), numeric(issue["id"]))

    def detail(self, issue):
        f = issue["fields"]
        fix = self.pilot and f["project"]["key"] == FIX
        related = {}
        if self.pilot and "issuelinks" in f:
            for other, side, kind in linked(f, PROJECT if fix else FIX):
                related[other["key"]] = kind[side]
        writable = self.pilot and self.cfg.jira_write_enabled
        block = ""
        if not fix:
            if "issuelinks" not in f:
                block = "无法核验 Issue Links，已停用创建。"
            elif f["issuetype"]["name"].casefold() not in {"bug", "defect", "缺陷", "故障", "问题"}:
                block = "仅现场缺陷可创建 Fix。"
            elif any(
                is_fix(other.get("fields", {}).get("issuetype", {}).get("name", "Bugfix"))
                for other, _, _ in linked(f, FIX)
            ):
                block = "已有 FMS 关联，请先核对已有 Fix。"
            elif not self.fix_people:
                block = "请先配置可分配的 FMS 成员。"
        with self.directory.db.session() as s:
            pending = s.scalar(select(JiraChange.action).where(JiraChange.slot == self.slot(issue)))
        return JiraDetail(
            key=issue["key"],
            url=self.cfg.jira_url.rstrip("/") + "/browse/" + issue["key"],
            title=f["summary"],
            description=text_only(f.get("description")).strip(),
            kind=f["issuetype"]["name"],
            status=f["status"]["name"],
            owner=f["assignee"][self.identity],
            members=self.fix_people if fix else self.cfg.people,
            versions=[v["name"] for v in f.get("fixVersions", [])],
            related=related,
            fix=fix,
            snapshot=digest(self.cfg.namespace, self.data.revision, issue, self.fix_people),
            writable=writable,
            create_block=block,
            pending=pending or "",
        )

    def choices(self, detail, action, actor=None):
        if not detail.writable:
            raise Problem(403, "仅可在本机配置启用英国 POF 的 Jira 写入。")
        if action == "follow":
            return JiraChoices(members=detail.members)
        if action == "create" and not detail.fix:
            if detail.create_block:
                raise Problem(409, detail.create_block)
            if (actor or self.actor()) != detail.owner:
                raise Problem(409, "创建 Fix 前，请先将现场缺陷转给当前 Jira 账号。")
            links = {}
            self.link_names = {}
            for kind in self.get("issueLinkType")["issueLinkTypes"]:
                self.link_names[numeric(kind["id"])] = kind["name"]
                for side in ("outward", "inward"):
                    links[numeric(kind["id"]) + "-" + side] = kind[side] + " · " + kind["name"]
            return JiraChoices(kind=self.fix_kind(), links=links, members=self.fix_people)
        if not detail.fix:
            raise Problem(403, "此操作仅支持已关联的 FMS Bugfix。")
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
            valid = {}
            for move in moves:
                target = move["to"]
                name = target["name"].strip().upper()
                if (
                    name in GATES
                    and target["statusCategory"]["key"] in {"new", "indeterminate"}
                    and name != detail.status.strip().upper()
                    and sum(m["to"]["name"].strip().upper() == name for m in moves) == 1
                ):
                    valid[numeric(move["id"])] = name
            return JiraChoices(transitions=valid, gates={k: GATES[v] for k, v in valid.items()})
        raise Problem(422, "操作与事项不匹配。")

    def fixes(self, days=None, start=None, through=None):
        if not self.pilot or not self.fix_people:
            raise Problem(403, "请核对 FEL2WD 的 FMS 映射、项目授权和共同成员。")
        cfg = self.cfg
        now = datetime.now(cfg.tz)
        if days is not None and (start or through):
            raise Problem(422, "更新时间只能选一种范围。")
        start, through = date_range(now.date(), start, through, 90 if days is None else days)
        people = ",".join(f'"{a}"' for a in sorted(self.fix_people))
        owner = "assignee in (" + people + ")"
        if cfg.uses_fms:
            group = "assignee in (membersOf(FMS))"
            if cfg._team:
                group = f'({group} OR assignee = "{cfg.jira_account}")'
            owner = group if len(people) > 4000 else owner + " AND " + group
        kind = self.fix_kind()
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
            "fields": FIELDS,
            "maxResults": cfg.page_size,
            "jql": f'project = "FMS" AND issuetype = {kind} AND {owner}{since} ORDER BY id DESC',
        }
        source = JiraCloudSource(cfg, self.client_transport)

        def parse(issue):
            f = issue["fields"]
            if (
                f["project"]["key"] != FIX
                or not re.fullmatch(r"FMS-\d+", issue["key"])
                or str(f["issuetype"]["id"]) != kind
            ):
                raise ValueError
            who = (f["assignee"] or {}).get("name")
            if who not in self.fix_people:
                return None
            origins = sorted({o["key"] for o, _, _ in linked(f, PROJECT)})
            stamp = datetime.fromisoformat(f["updated"])
            if not stamp.tzinfo:
                raise ValueError
            if (
                not origins
                or not start <= stamp.astimezone(cfg.tz).date() <= through
                or stamp > now
            ):
                return None
            row = source._row(issue, kind, who, f["issuetype"]["name"], self.fix_people[who])
            return RecentItem(
                **row.fact.model_dump(),
                account=who,
                updated_at=stamp,
                versions=[v["name"] for v in f["fixVersions"]],
                origins=origins,
            )

        cursor = None
        rows = {}
        deadline = time.monotonic() + 40
        for _ in range(cfg.max_pages):
            self.guard()
            page = source._page(params, cursor, parse)
            for item in page.rows:
                if item.key in rows:
                    raise Problem(409, "Fix 分页结果有变化，请刷新。")
                rows[item.key] = item
            cursor = page.cursor
            if not cursor:
                return RecentResult(
                    project=PROJECT,
                    start=start,
                    through=through,
                    cutoff=now,
                    people=self.fix_people,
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
