"""Pure scope checks. Upstream filtering is an optimization, never the boundary."""

import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from .contracts import Fact, Problem, Query
from .settings import Settings


@dataclass(frozen=True)
class Row:
    remote_id: str
    project: str
    kind: str
    person: str
    fact: Fact


@dataclass(frozen=True)
class Page:
    rows: list[Row]
    cursor: str | None


class ReadFailure(Exception):
    """Only predefined public reasons may go into the ledger."""

    def __init__(self, reason="无法核验 Jira 响应", retryable=False):
        self.reason = reason
        self.retryable = retryable


def validate_scope(q: Query, cfg: Settings):
    if (
        cfg.mode == "jira"
        and cfg._pilot_from
        and (q.start < cfg._pilot_from or q.through > datetime.now(cfg.tz).date())
    ):
        raise Problem(403, "英国 POF 试点仅限 2026-12-10 至今天创建的事项")
    if (
        not cfg.people
        or not cfg.kinds
        or not set(q.kinds or ()) <= cfg.kinds.keys()
        or not set(q.assignees or ()) <= cfg.people.keys()
    ):
        raise Problem(403, "查询范围未获授权，请重新选择")


def window(q: Query, cfg: Settings):
    return (
        datetime.combine(q.start, time.min, cfg.tz),
        datetime.combine(q.through + timedelta(days=1), time.min, cfg.tz),
    )


def verified_rows(page: Page, q: Query, cfg: Settings, cutoff: float):
    validate_scope(q, cfg)
    start, end = window(q, cfg)
    unique = {}
    for row in page.rows:
        f = row.fact
        if (
            row.project != cfg.project
            or row.kind not in cfg.kinds
            or row.person not in cfg.people
            or not re.fullmatch(cfg.project + r"-\d+", f.key)
            or f.assignee != cfg.people[row.person]
            or f.type != cfg.kinds[row.kind]
        ):
            raise ReadFailure("上游返回范围不符，已隔离此页")
        if (q.assignees and row.person not in q.assignees) or (q.kinds and row.kind not in q.kinds):
            raise ReadFailure("上游筛选结果异常，已隔离此页")
        if not f.created_at.tzinfo or not row.remote_id or len(row.remote_id) > 128:
            raise ReadFailure()
        if not start <= f.created_at < end or f.created_at.timestamp() > cutoff:
            continue
        if row.remote_id in unique and unique[row.remote_id] != f:
            raise ReadFailure("同一事项出现冲突，请重新查询")
        unique[row.remote_id] = f
    return unique
