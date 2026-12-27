"""Short transactions, one read per lease. No external call holds a DB lock."""

import logging
import time
from dataclasses import dataclass
from threading import Event as Stop
from threading import Thread

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .contracts import Query
from .database import Case, Database, Observation, Run, uid
from .domain import ReadFailure, validate_scope, verified_rows
from .evaluation import Evaluations
from .ledger import Ledger, log_event
from .preferences import Directory, scoped
from .settings import Settings
from .sources import FixtureSource, JiraCloudSource, Source

logger = logging.getLogger("seal.worker")


@dataclass(frozen=True)
class Claim:
    run_id: str
    token: str
    query: Query
    cursor: str | None
    cutoff: float


class Worker:
    def __init__(self, ledger: Ledger, source: Source | None = None):
        self.db, self.cfg = ledger.db, ledger.cfg
        self.custom = source
        self.source = source or (
            FixtureSource(self.cfg) if self.cfg.mode == "fixture" else JiraCloudSource(self.cfg)
        )

    def claim(self, only: str | None = None):
        with self.db.transaction() as s:
            now = time.time()
            stmt = (
                select(Run)
                .where(
                    Run.scope == self.cfg.namespace,
                    Run.id == only if only is not None else True,
                    Run.status.in_(["QUEUED", "RUNNING"]),
                    Run.lease_until <= now,
                )
                .order_by(Run.updated)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            r = s.scalar(stmt)
            if not r:
                return None
            if r.lease:
                log_event(s, r, "RECOVERED", "上一次读取中断，已接管未提交的页")
            r.status = "RUNNING"
            r.lease = uid()
            r.lease_until = now + 45
            log_event(s, r, "FETCH", f"读取第 {r.pages + 1} 页")
            return Claim(r.id, r.lease, Query.model_validate(r.query), r.cursor, r.cutoff)

    def _locked(self, s, job):
        r = s.scalar(
            select(Run)
            .where(Run.id == job.run_id, Run.scope == self.cfg.namespace)
            .with_for_update()
        )
        if r and r.status == "RUNNING" and r.lease == job.token and r.lease_until > time.time():
            return r

    def store(self, job, rows, token):
        with self.db.transaction() as s:
            r = self._locked(s, job)
            if not r:
                return
            if token and (token in r.cursors or token == r.cursor):
                raise ReadFailure("分页游标重复，无法确认范围")
            before = r.count
            for remote_id in sorted(rows):
                data = rows[remote_id].model_dump(mode="json")
                insert = sqlite_insert if self.db.sqlite else pg_insert
                candidate = uid()
                stmt = insert(Case).values(id=candidate, external_id=remote_id, scope=r.scope)
                s.execute(stmt.on_conflict_do_nothing(index_elements=["scope", "external_id"]))
                cid = s.scalar(
                    select(Case.id).where(Case.scope == r.scope, Case.external_id == remote_id)
                )
                obs = s.get(Observation, (r.id, cid))
                if obs:
                    if obs.snapshot != data:
                        raise ReadFailure("翻页时发现数据变化，请重新查询")
                    continue
                s.add(
                    Observation(
                        run=r.id,
                        case=cid,
                        at=time.time(),
                        first_seen=cid == candidate,
                        page=r.pages + 1,
                        snapshot=data,
                    )
                )
                r.fresh += int(cid == candidate)
                r.count += 1
            r.pages += 1
            if r.cursor:
                r.cursors = [*r.cursors, r.cursor]
            r.cursor = token
            r.lease = ""
            r.lease_until = 0
            log_event(s, r, "PAGE", f"第 {r.pages} 页核验完成，计入 {r.count - before} 项")
            if not token:
                r.status = "SUCCEEDED"
                log_event(s, r, r.status, f"已读至末页，匹配 {r.count} 项，首次入账 {r.fresh} 项")
            elif r.pages >= self.cfg.max_pages:
                r.status = "PARTIAL"
                r.reason = "达到页数上限，请缩小查询范围"
                log_event(s, r, r.status, r.reason)

    def fail(self, job, exc):
        with self.db.transaction() as s:
            r = self._locked(s, job)
            if not r:
                return
            r.status = "PARTIAL" if r.pages else "FAILED"
            r.reason = f"第 {r.pages + 1} 页 · {exc.reason}"
            r.lease = ""
            r.lease_until = 0
            r.retryable = exc.retryable
            log_event(s, r, r.status, r.reason)

    def tick(self, only: str | None = None):
        job = self.claim(only)
        if not job:
            return False
        try:
            validate_scope(job.query, self.cfg)
            page = self.source.fetch(job.query, job.cursor, job.cutoff)
            rows = verified_rows(page, job.query, self.cfg, job.cutoff)
            self.store(job, rows, page.cursor)
        except ReadFailure as exc:
            self.fail(job, exc)
        except Exception as exc:  # noqa: BLE001 - isolate a malformed job, keep secrets out of logs
            logger.error("Job %s failed (%s)", job.run_id, type(exc).__name__)
            self.fail(job, ReadFailure("采集异常，请检查服务配置"))
        return True

    def dispatch(self):
        catalog = Directory(self.cfg, self.db).read()
        projects = [scoped(self.cfg, p) for p in catalog.projects]
        allowed = {c.namespace: c for c in projects}
        with self.db.session() as s:
            key = s.scalar(
                select(Run.scope)
                .where(
                    Run.scope.in_(allowed.keys()),
                    Run.status.in_(["QUEUED", "RUNNING"]),
                    Run.lease_until <= time.time(),
                )
                .order_by(Run.updated)
                .limit(1)
            )
        if not key:
            return False
        return Worker(Ledger(self.db, allowed[key]), self.custom).tick()

    def loop(self, stop: Stop):
        # A slow provider must not delay Jira collection.
        runner = Evaluations(Directory(self.cfg, self.db))
        thread = Thread(target=self._consume, args=(stop, runner.tick, 0.006), daemon=True)
        thread.start()
        self._consume(stop, self.dispatch, 0.06)
        thread.join(timeout=1)

    def _consume(self, stop, tick, delay):
        while not stop.is_set():
            try:
                active = tick()
                stop.wait(delay if active else 0.45)
            except Exception as e:  # noqa: BLE001 - keep the consumer alive on transient DB errors
                logger.error("Worker unavailable (%s)", type(e).__name__)
                stop.wait(3)


if __name__ == "__main__":
    cfg = Settings()
    Worker(Ledger(Database(cfg.database_url), cfg)).loop(Stop())
