"""Shared FMS directory. Assignment data is optional and only describes UK POF."""

import re
from datetime import UTC, datetime

import httpx
from pydantic import Field

from .contracts import Closed, Problem

JIRA_SITE = "https://jira.westwell-lab.com"
GITLAB_SITE = "https://fde.westwell.cc"
CODE_REPO = "project-code/pof/fms"
CHILD_REPO = CODE_REPO + "/task_executor"
DOCS_REPO = "project-hub/pof"
PROJECT = "FEL2WD"
JQL = 'project = "FEL2WD" AND assignee in (membersOf(FMS)) ORDER BY id ASC'
PAGE = 100
MAX_PAGES = 100


class Candidate(Closed):
    account: str
    name: str
    assigned: bool


class Roster(Closed):
    source: str
    people: list[Candidate]
    checked: datetime
    issues: int | None
    note: str = ""

    def accounts(self):
        return {p.account: p.name for p in self.people}


class RefreshRoster(Closed):
    revision: int = Field(ge=0)


def sample_roster():
    people = [
        ("chen", "陈远", True),
        ("li", "李明哲", True),
        ("lin", "林夏", True),
        ("shen", "沈悦", True),
        ("su", "苏晓", True),
        ("zhou", "周宁", True),
        ("xu", "徐舟", True),
        ("tan", "谭越", False),
        ("ye", "叶云", False),
    ]
    return Roster(
        source="demo",
        checked=datetime.now(UTC),
        issues=None,
        people=[Candidate(account=a, name=n, assigned=active) for a, n, active in people],
        note="演示名单，仅用于体验筛选，未连接真实 Jira。",
    )


def _person(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get("active"), bool):
        raise TypeError
    if not raw["active"]:
        return None
    account = raw["name"]
    if not isinstance(account, str) or not re.fullmatch(r"[A-Za-z0-9:@._-]{1,150}", account):
        raise ValueError
    name = (raw.get("displayName") or account).strip()
    if not name or not name.isprintable():
        raise ValueError
    return account, name[:60]


def _pages(client, group):
    path = "group/member" if group else "search"
    query = (
        {"groupname": "FMS", "includeInactiveUsers": "false"}
        if group
        else {"jql": JQL, "fields": "assignee,project"}
    )
    offset = 0
    total = None
    people = {}
    seen = set()
    for _ in range(MAX_PAGES):
        response = client.get(
            JIRA_SITE + "/rest/api/2/" + path,
            params={**query, "startAt": offset, "maxResults": PAGE},
        )
        if response.status_code in (403, 404, 405) and not offset:
            return None
        if response.status_code != 200:
            raise Problem(502, "Jira 名单请求失败，请核对账号权限、接口版本和网络。")
        data = response.json()
        rows = data["values" if group else "issues"]
        if (
            not isinstance(rows, list)
            or type(data["startAt"]) is not int
            or data["startAt"] != offset
            or type(data["total"]) is not int
            or (total is not None and data["total"] != total)
            or data.get("warningMessages")
            or data.get("errorMessages")
            or len(rows) > PAGE
        ):
            raise ValueError
        total = data["total"]
        end = offset + len(rows)
        if (
            end > total
            or (not rows and end != total)
            or ("isLast" in data and data["isLast"] is not (end == total))
        ):
            raise ValueError
        for raw in rows:
            if not group:
                if raw["fields"]["project"]["key"] != PROJECT or not re.fullmatch(
                    r"FEL2WD-\d+", raw["key"]
                ):
                    raise ValueError
                identity = raw["key"]
                raw = raw["fields"]["assignee"]
            else:
                identity = raw["name"].casefold()
            if identity in seen:
                raise ValueError
            seen.add(identity)
            person = _person(raw)
            if not person:
                continue
            account, name = person
            previous = people.setdefault(account, name)
            if previous != name:
                raise ValueError
        if end == total:
            return people, total
        offset = end
    raise Problem(422, "Jira 名单超过分页上限，已停止，未载入不完整名单。")


def load_roster(cfg, transport=None):
    cfg = cfg.board_config()
    if (
        not cfg.uses_fms
        or cfg.jira_url.rstrip("/") != JIRA_SITE
        or cfg.jira_auth_mode != "bearer"
        or cfg._dashboard_keys == []
        or not cfg.access_key
        or not cfg.jira_token
    ):
        raise Problem(403, "请先启用 Jira 项目接入，并核对项目授权。")
    try:
        with httpx.Client(
            transport=transport,
            timeout=cfg.request_timeout_seconds,
            follow_redirects=False,
            headers={
                "Authorization": "Bearer " + cfg.jira_token.get_secret_value(),
                "Accept": "application/json",
            },
        ) as client:
            include_assignments = cfg._team and (
                cfg._dashboard_keys is None or PROJECT in cfg._dashboard_keys
            )
            group = _pages(client, True)
            assigned = None
            if include_assignments:
                try:
                    assigned = _pages(client, False)
                except (
                    Problem,
                    httpx.HTTPError,
                    httpx.InvalidURL,
                    ValueError,
                    TypeError,
                    KeyError,
                    AttributeError,
                    RecursionError,
                ):
                    # Assignment badges cannot invalidate a complete group directory.
                    if group is None:
                        raise
        if assigned is None and group is None:
            raise Problem(403, "无法读取 FMS 组或现场经办人，请检查 Jira 项目与用户组浏览权限。")
        active, issues = assigned or ({}, None)
        users = group[0] if group is not None else active
        if len({key.casefold() for key in users}) != len(users):
            raise Problem(409, "Jira 账号存在冲突，请刷新核对。未覆盖当前名单。")
        if not active.keys() <= users.keys():
            assigned, active, issues = None, {}, None
        note = ""
        if group is None:
            note = "组目录不可用，只列出当前在 FEL2WD 有指派事项的 FMS 组成员，可能缺少未接单人员。"
        elif include_assignments and assigned is None:
            note = "经办人查询不可用，已列出 FMS 活跃组成员，无法判断指派情况。"
        return Roster(
            source="assignees" if group is None else "group",
            issues=issues,
            checked=datetime.now(UTC),
            note=note,
            people=[
                Candidate(account=k, name=users[k], assigned=k in active)
                for k in sorted(users, key=lambda k: (k not in active, users[k], k))
            ],
        )
    except (httpx.HTTPError, httpx.InvalidURL):
        raise Problem(503, "无法连接 Jira，未更新 FMS 名单。请检查网络和证书。") from None
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise Problem(502, "无法核验 Jira 名单或分页，请刷新重试。未覆盖原名单。") from None
