"""Read-only project dashboard. Materialize evidence only on an explicit single-issue query."""

import time
from datetime import date, datetime, timedelta

from pydantic import Field

from .contracts import Closed, Fact, Problem, Query
from .domain import ReadFailure, validate_scope, verified_rows
from .preferences import Directory, board_allowed, scoped
from .sources import JiraCloudSource


class RecentItem(Fact):
    account: str
    reporter: str = ""
    versions: list[str] = Field(default_factory=list)
    origins: list[str] = Field(default_factory=list)
    updated_at: datetime | None = None


class RecentResult(Closed):
    project: str
    start: date
    through: date
    cutoff: datetime
    people: dict[str, str]
    items: list[RecentItem]


class RecentSource(JiraCloudSource):
    def read(self, query, now, guard):
        cursor = None
        seen = set()
        rows = {}
        keys = {}
        deadline = time.monotonic() + 35
        parser = self.parser(query, board=True)
        for index in range(self.cfg.max_pages):
            if index:
                guard()
                if time.monotonic() > deadline:
                    raise ReadFailure("查询耗时过长，请稍后刷新")
            params = self.params(query, cursor if self.cfg.jira_auth_mode == "basic" else None)
            page = self._page(params, cursor, parser)
            valid = verified_rows(page, query, self.cfg, now.timestamp())
            for row in page.rows:
                if row.remote_id not in valid:
                    continue
                fact = RecentItem(**row.fact.model_dump(), account=row.person)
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


def date_range(today: date, start: date | None, through: date | None, days: int):
    """Dates are inclusive in the configured project timezone."""
    if start is None and through is None:
        return (today - timedelta(days=days - 1) if days else date(1970, 1, 1)), today
    if (
        not start
        or not through
        or not date(1970, 1, 1) <= start <= through <= today
        or (through - start).days > 365
    ):
        raise Problem(422, "请选择完整的起止日期，不能晚于今天，最多 366 天。")
    return start, through


def read_recent(
    directory: Directory, key: str, *, start=None, through=None, now=None, transport=None
):
    def current():
        data = directory.read()
        project = data.project(key)
        if "jira" in data.paused_connections:
            raise Problem(403, "Jira 连接已暂停")
        if not directory.cfg.access_key or not board_allowed(directory.cfg, key):
            raise Problem(403, "项目未获 Jira 只读授权，请检查 SEAL_ALLOWED_JIRA_PROJECTS")
        return scoped(directory.cfg, project)

    cfg = current()

    def guard():
        if current().namespace != cfg.namespace:
            raise Problem(409, "项目成员已变更，请刷新工作台")

    now = (now or datetime.now(cfg.tz)).astimezone(cfg.tz)
    today = now.date()
    start, through = date_range(today, start, through, 3)
    if cfg._pilot_from:
        start = max(start, cfg._pilot_from)
    if start > through:
        raise Problem(403, f"所选日期早于项目采集起始日 {cfg._pilot_from}")
    query = Query(start=start, through=through)
    validate_scope(query, cfg)
    try:
        items = RecentSource(cfg, transport).read(query, now, guard)
    except ReadFailure as exc:
        raise Problem(502, exc.reason) from None
    guard()
    return RecentResult(
        project=key, start=start, through=through, cutoff=now, people=cfg.people, items=items
    )
