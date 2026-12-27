"""Atomic commands and scoped read models shared by API and worker."""

import time
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .contracts import EventInfo, Item, Items, Problem, Query, RunInfo, RunRequest
from .database import Database, Event, Observation, Receipt, Run, uid
from .domain import validate_scope
from .settings import Settings


def utc(epoch):
    return datetime.fromtimestamp(epoch, UTC)


def log_event(s, r, kind, message):
    r.seq += 1
    r.updated = time.time()
    s.add(Event(run=r.id, seq=r.seq, kind=kind, message=message, at=r.updated))


def run_info(r: Run):
    return RunInfo(
        run_id=r.id,
        input=r.query,
        status=r.status,
        complete=r.status == "SUCCEEDED",
        counts={"distinct": r.count, "first_seen": r.fresh, "known": r.count - r.fresh},
        missing=[r.reason] if r.reason else [],
        pages=r.pages,
        last_event_seq=r.seq,
        started_at=utc(r.started),
        updated_at=utc(r.updated),
        cutoff=utc(r.cutoff),
        resumable=r.retryable,
    )


def item_view(row: Observation):
    return Item(
        **row.snapshot,
        run_id=row.run,
        case_id=row.case,
        evidence_ref=row.evidence,
        observed_at=utc(row.at),
        page=row.page,
        first_seen=row.first_seen,
    )


class Ledger:
    def __init__(self, db: Database, cfg: Settings, guard=None):
        self.db = db
        self.cfg = cfg
        self.guard = guard

    def find(self, s, rid, lock=False):
        stmt = select(Run).where(Run.id == rid, Run.scope == self.cfg.namespace)
        r = s.scalar(stmt.with_for_update() if lock else stmt)
        if r is None:
            raise Problem(404, "该记录不存在或当前不可访问")
        validate_scope(Query.model_validate(r.query), self.cfg)
        return r

    def command(self, verb: str, key: str, request: RunRequest | None = None, rid=""):
        params = request.model_dump(mode="json", by_alias=True) if request else {}
        if request:
            validate_scope(request.input, self.cfg)
        scope = self.cfg.namespace
        token = f"{verb}/{rid}/{key}"

        def prior(s):
            receipt = s.get(Receipt, (scope, token))
            if receipt:
                if receipt.request != params:
                    raise Problem(409, "重复提交的查询条件发生变化")
                return run_info(self.find(s, receipt.run))

        try:
            with self.db.transaction() as s:
                if self.guard:
                    self.guard(s, self.cfg)
                if previous := prior(s):
                    return previous
                if verb == "start":
                    now = time.time()
                    r = Run(
                        id=uid(),
                        scope=scope,
                        query=params["input"],
                        started=now,
                        updated=now,
                        cutoff=now,
                        status="QUEUED",
                        seq=0,
                    )
                    s.add(r)
                    s.flush()
                    log_event(s, r, "QUEUED", "已核验查询条件，等待只读采集")
                else:
                    r = self.find(s, rid, True)
                    if previous := prior(s):
                        return previous
                    if verb == "cancel" and r.status in ("QUEUED", "RUNNING"):
                        r.status = "CANCELLED"
                        r.reason = "已停止后续读取，保留已核实事项"
                    elif verb == "resume" and r.retryable:
                        r.status = "QUEUED"
                        r.reason = ""
                    else:
                        raise Problem(409, "当前状态不支持该操作，请刷新运行记录")
                    r.retryable = False
                    r.lease = ""
                    r.lease_until = 0
                    log_event(s, r, r.status, r.reason or "沿用原查询窗口，从检查点继续")
                s.add(Receipt(scope=scope, token=token, run=r.id, request=params))
                s.flush()
                return run_info(r)
        except IntegrityError:
            # Two PostgreSQL requests can both have passed the initial check.
            # The unique receipt and job are in one transaction.
            with self.db.session() as s:
                if previous := prior(s):
                    return previous
            raise

    def history(self, limit=50):
        with self.db.session() as s:
            stmt = select(Run).where(Run.scope == self.cfg.namespace).order_by(Run.started.desc())
            return [run_info(r) for r in s.scalars(stmt.limit(limit))]

    def snapshot(self, rid):
        with self.db.session() as s:
            return run_info(self.find(s, rid))

    def events(self, rid, after=0):
        with self.db.session() as s:
            r = self.find(s, rid)
            rows = s.scalars(
                select(Event)
                .where(Event.run == rid, Event.seq > after, Event.seq <= r.seq)
                .order_by(Event.seq)
            )
            return [
                EventInfo(seq=e.seq, kind=e.kind, message=e.message, at=utc(e.at)) for e in rows
            ], r.status

    def items(self, rid, offset=0, limit=100):
        with self.db.session() as s:
            self.find(s, rid)
            stmt = (
                select(Observation)
                .where(Observation.run == rid)
                .order_by(Observation.page, Observation.case)
                .offset(offset)
                .limit(limit + 1)
            )
            rows = s.scalars(stmt).all()
            return Items(
                items=[item_view(row) for row in rows[:limit]],
                next_cursor=offset + limit if len(rows) > limit else None,
            )

    def case(self, cid):
        with self.db.session() as s:
            stmt = (
                select(Observation)
                .join(Run, Run.id == Observation.run)
                .where(Observation.case == cid, Run.scope == self.cfg.namespace)
                .order_by(Observation.at.desc())
            )
            obs = s.scalar(stmt)
            if obs is None:
                raise Problem(404, "找不到该事项")
            return item_view(obs)
