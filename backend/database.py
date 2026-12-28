"""Relational ledger. One run is also a durable, single-consumer query job."""

from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Float,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def uid():
    return uuid4().hex


class Base(DeclarativeBase):
    pass


class IssueFlow(Base):
    __tablename__ = "issue_flows"
    __table_args__ = (
        UniqueConstraint("scope", "token", name="uq_flow_start"),
        Index("ix_flow_history", "scope", "updated"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    scope: Mapped[str] = mapped_column(String(64))
    evidence: Mapped[str] = mapped_column(ForeignKey("observations.evidence"))
    token: Mapped[str] = mapped_column(String(72))
    request: Mapped[dict] = mapped_column(JSON)
    document: Mapped[dict] = mapped_column(JSON)
    state: Mapped[str] = mapped_column(String(20))
    version: Mapped[int] = mapped_column(default=1)
    created: Mapped[float] = mapped_column(Float(53))
    updated: Mapped[float] = mapped_column(Float(53))


class ConnectionCheck(Base):
    __tablename__ = "connection_checks"
    __table_args__ = (
        UniqueConstraint("scope", "key", name="uq_check_request"),
        Index("ix_checks_by_scope", "scope", "created"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    scope: Mapped[str] = mapped_column(String(64))
    key: Mapped[str] = mapped_column(String(72))
    service: Mapped[str] = mapped_column(String(20))
    target: Mapped[str] = mapped_column(String(200))
    snapshot: Mapped[str] = mapped_column(String(64))
    created: Mapped[float] = mapped_column(Float(53))
    status: Mapped[str] = mapped_column(String(20))
    message: Mapped[str]
    duration_ms: Mapped[int | None]


class Experiment(Base):
    __tablename__ = "experiments"
    __table_args__ = (
        UniqueConstraint("scope", "key", name="uq_experiment_request"),
        Index("ix_experiment_queue", "owner", "state", "updated"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    owner: Mapped[str] = mapped_column(String(64))
    scope: Mapped[str] = mapped_column(String(64))
    project: Mapped[str] = mapped_column(String(24))
    key: Mapped[str] = mapped_column(String(72))
    state: Mapped[str]
    reason: Mapped[str] = mapped_column(default="")
    request: Mapped[dict] = mapped_column(JSON)
    models: Mapped[list] = mapped_column(JSON)
    results: Mapped[list] = mapped_column(JSON, default=list)
    claim: Mapped[str] = mapped_column(default="")
    created: Mapped[float] = mapped_column(Float(53))
    updated: Mapped[float] = mapped_column(Float(53))


class Preferences(Base):
    """Append-only revisions. An identical revision cannot be written twice."""

    __tablename__ = "preference_revisions"
    owner: Mapped[str] = mapped_column(String(64), primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    document: Mapped[dict] = mapped_column(JSON)
    updated: Mapped[float] = mapped_column(Float(53))


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (Index("ix_run_queue", "scope", "status", "lease_until", "started"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    scope: Mapped[str] = mapped_column(String(64))
    query: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str]
    reason: Mapped[str] = mapped_column(default="")
    retryable: Mapped[bool] = mapped_column(default=False)
    started: Mapped[float] = mapped_column(Float(53))
    updated: Mapped[float] = mapped_column(Float(53))
    cutoff: Mapped[float] = mapped_column(Float(53))
    lease_until: Mapped[float] = mapped_column(Float(53), default=0)
    lease: Mapped[str] = mapped_column(default="")
    cursor: Mapped[str | None]
    cursors: Mapped[list] = mapped_column(JSON, default=list)
    pages: Mapped[int] = mapped_column(default=0)
    seq: Mapped[int] = mapped_column(default=0)
    count: Mapped[int] = mapped_column(default=0)
    fresh: Mapped[int] = mapped_column(default=0)


class Receipt(Base):
    __tablename__ = "receipts"
    scope: Mapped[str] = mapped_column(String(64), primary_key=True)
    token: Mapped[str] = mapped_column(String(160), primary_key=True)
    run: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    request: Mapped[dict] = mapped_column(JSON)


class Case(Base):
    __tablename__ = "cases"
    __table_args__ = (UniqueConstraint("scope", "external_id", name="uq_remote"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    scope: Mapped[str] = mapped_column(String(64))
    external_id: Mapped[str] = mapped_column(String(128))


class Observation(Base):
    __tablename__ = "observations"
    run: Mapped[str] = mapped_column(ForeignKey("runs.id"), primary_key=True)
    case: Mapped[str] = mapped_column(ForeignKey("cases.id"), primary_key=True, index=True)
    evidence: Mapped[str] = mapped_column(unique=True, default=uid)
    at: Mapped[float] = mapped_column(Float(53))
    page: Mapped[int]
    first_seen: Mapped[bool]
    snapshot: Mapped[dict] = mapped_column(JSON)


class Event(Base):
    __tablename__ = "events"
    run: Mapped[str] = mapped_column(ForeignKey("runs.id"), primary_key=True)
    seq: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str]
    message: Mapped[str]
    at: Mapped[float] = mapped_column(Float(53))


class Database:
    def __init__(self, url: str):
        u = make_url(url)
        self.sqlite = u.get_backend_name() == "sqlite"
        if self.sqlite and u.database:
            Path(u.database).parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(url, pool_pre_ping=True, hide_parameters=True)
        if self.sqlite:

            @event.listens_for(self.engine, "connect")
            def setup(conn, _):
                conn.execute("PRAGMA foreign_keys=ON")
                conn.execute("PRAGMA busy_timeout=10000")

        self.session = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def transaction(self):
        with self.session.begin() as session:
            if self.sqlite:
                session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            yield session


class StudioTemplate(Base):
    __tablename__ = "studio_templates"
    __table_args__ = (UniqueConstraint("scope", "name", name="uq_studio_name"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    scope: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(60))
    revision: Mapped[int] = mapped_column(default=1)
    latest: Mapped[int] = mapped_column(default=0)
    deleted_name: Mapped[str | None] = mapped_column(String(60))
    graph: Mapped[dict] = mapped_column(JSON)
    updated: Mapped[float] = mapped_column(Float(53))


class StudioRelease(Base):
    __tablename__ = "studio_releases"
    __table_args__ = (UniqueConstraint("template", "number", name="uq_studio_release"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    template: Mapped[str] = mapped_column(ForeignKey("studio_templates.id"))
    number: Mapped[int]
    name: Mapped[str] = mapped_column(String(60))
    graph: Mapped[dict] = mapped_column(JSON)
    created: Mapped[float] = mapped_column(Float(53))


class StudioRun(Base):
    __tablename__ = "studio_runs"
    batch: Mapped[str | None] = mapped_column(String(64))
    __table_args__ = (
        UniqueConstraint("scope", "token", name="uq_studio_start"),
        Index("ix_studio_history", "scope", "updated"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    scope: Mapped[str] = mapped_column(String(64))
    release: Mapped[str] = mapped_column(ForeignKey("studio_releases.id"))
    evidence: Mapped[str] = mapped_column(ForeignKey("observations.evidence"))
    token: Mapped[str] = mapped_column(String(72))
    mode: Mapped[str] = mapped_column(String(12))
    revision: Mapped[int]
    config: Mapped[int]
    state: Mapped[str] = mapped_column(String(16))
    steps: Mapped[dict] = mapped_column(JSON)
    created: Mapped[float] = mapped_column(Float(53))
    updated: Mapped[float] = mapped_column(Float(53))


class Dispatch(Base):
    """One durable reservation per distinct Feishu message, even across workflow runs."""

    __tablename__ = "studio_dispatches"
    fingerprint: Mapped[str] = mapped_column(String(64), primary_key=True)
    run: Mapped[str] = mapped_column(ForeignKey("studio_runs.id"), unique=True)
    state: Mapped[str] = mapped_column(String(16))
    message_id: Mapped[str] = mapped_column(String(128), default="")
    updated: Mapped[float] = mapped_column(Float(53))


class JiraChange(Base):
    """A single approved attempt. Held issue slots survive crashes and uncertain responses."""

    __tablename__ = "jira_changes"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    fingerprint: Mapped[str | None] = mapped_column(String(64), unique=True)
    slot: Mapped[str | None] = mapped_column(String(64), unique=True)
    owner: Mapped[str] = mapped_column(String(64))
    issue: Mapped[str] = mapped_column(String(50))
    action: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16))
    proof: Mapped[dict] = mapped_column(JSON)
    created: Mapped[float] = mapped_column(Float(53))
    updated: Mapped[float] = mapped_column(Float(53))
