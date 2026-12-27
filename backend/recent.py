"""A read-only board. Never create ledger cases or workflow evidence for these rows."""

import re
import time
from datetime import date, datetime, timedelta

from .contracts import Closed, Fact, Problem, Query
from .domain import ReadFailure, window
from .preferences import Directory, board_allowed
from .sources import JiraCloudSource


class RecentResult(Closed):
    project: str
    start: date
    through: date
    cutoff: datetime
    items: list[Fact]


class RecentSource(JiraCloudSource):
    def parse(self, issue):
        fields = issue["fields"]
        user = fields["assignee"]
        name = (
            "未分配" if user is None else user.get("displayName") or user.get("name") or "未知用户"
        )
        kind = fields["issuetype"]
        label = kind.get("name") or self.cfg.jira_kinds.get(str(kind["id"])) or "其他"
        return self._row(issue, str(kind["id"]), "", label, name)

    def read(self, key, query, now, guard):
        cursor = None
        seen = set()
        rows = {}
        keys = {}
        start, end = window(query, self.cfg)
        deadline = time.monotonic() + 35
        for index in range(self.cfg.max_pages):
            if index:
                guard()
                if time.monotonic() > deadline:
                    raise ReadFailure("查询耗时过长，请稍后刷新")
            params = self._params(
                query, cursor if self.cfg.jira_auth_mode == "basic" else None, key
            )
            page = self._page(params, cursor, self.parse)
            for row in page.rows:
                fact = row.fact
                if (
                    row.project != key
                    or not re.fullmatch(key + r"-[0-9]+", fact.key)
                    or not isinstance(row.remote_id, str)
                    or not 0 < len(row.remote_id) <= 128
                    or not fact.created_at.tzinfo
                ):
                    raise ReadFailure("项目或事项标识不一致，已隔离此项目")
                if (
                    not start <= fact.created_at < end
                    or fact.created_at.timestamp() > now.timestamp()
                ):
                    continue
                if (row.remote_id in rows and rows[row.remote_id] != fact) or (
                    fact.key in keys and keys[fact.key] != row.remote_id
                ):
                    raise ReadFailure("分页中事项发生变化，请刷新")
                rows[row.remote_id] = fact
                keys[fact.key] = row.remote_id
            cursor = page.cursor
            if not cursor:
                return sorted(
                    rows.values(), key=lambda f: (f.created_at.timestamp(), f.key), reverse=True
                )
            if cursor in seen:
                raise ReadFailure("Jira 分页游标重复，请刷新")
            seen.add(cursor)
        raise ReadFailure("超过单项目查询页数上限，无法确认完整结果")


def read_recent(directory: Directory, key: str, *, now=None, transport=None):
    cfg = directory.cfg.board_config()

    def guard():
        data = directory.read()
        data.project(key)
        if "jira" in data.paused_connections:
            raise Problem(403, "Jira 连接已暂停")
        if not cfg.access_key or not board_allowed(cfg, key):
            raise Problem(403, "项目未获 Jira 只读授权，请检查 SEAL_ALLOWED_JIRA_PROJECTS")

    guard()
    now = (now or datetime.now(cfg.tz)).astimezone(cfg.tz)
    today = now.date()
    start = today - timedelta(days=2)
    if cfg._pilot_from and key == cfg.project:
        start = max(start, cfg._pilot_from)
    if start > today:
        raise Problem(403, "尚未到达项目采集起始日")
    query = Query(start=start, through=today)
    try:
        items = RecentSource(cfg, transport).read(key, query, now, guard)
    except ReadFailure as exc:
        raise Problem(502, exc.reason) from None
    guard()
    return RecentResult(project=key, start=start, through=today, cutoff=now, items=items)
