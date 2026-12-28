from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Query(Closed):
    start: date = Field(alias="from")
    issue_key: str | None = Field(None, pattern=r"^[A-Z][A-Z0-9_]{1,23}-[0-9]{1,24}$")
    through: date
    kinds: list[str] | None = Field(None, min_length=1, max_length=100)
    assignees: list[str] | None = Field(None, min_length=1, max_length=10000)

    @model_validator(mode="after")
    def check_window(self):
        days = (self.through - self.start).days
        if self.start.year < 1970 or self.through.year > 9998 or not 0 <= days <= 365:
            raise ValueError("请选择有效的日期范围，最多 366 天")
        return self


class RunRequest(Closed):
    task: Literal["jira.collect"]
    mode: Literal["read_only"]
    scope: str = Field(pattern=r"^(uk_pof|[A-Z][A-Z0-9_]{1,23})$")
    input: Query


class PilotReport(Closed):
    initial: str
    run: str
    count: int
    start: date
    through: date
    sample: str = ""
    flow: str = ""


class Capability(BaseModel):
    jira_home: bool = False
    fix_board: bool = False
    fix_reporter: str = ""
    local_config: bool = False
    setup_required: bool = False
    local_notice: str = ""
    first_day: date | None = None
    pilot: PilotReport | None = None
    scope: str
    project_name: str
    source_name: str
    projects: dict[str, str]
    member_roles: dict[str, str]
    model_names: dict[str, str]
    source: Literal["fixture", "jira"]
    project: str
    operator: str
    timezone: str
    today: date
    kinds: dict[str, str]
    people: dict[str, str]
    models: list[str]
    tasks: list[str]


State = Literal["QUEUED", "RUNNING", "PARTIAL", "FAILED", "CANCELLED", "SUCCEEDED"]
TERMINAL = {"PARTIAL", "FAILED", "CANCELLED", "SUCCEEDED"}


class Counts(BaseModel):
    distinct: int
    first_seen: int
    known: int


class RunInfo(BaseModel):
    run_id: str
    input: Query
    status: State
    complete: bool
    counts: Counts
    missing: list[str]
    pages: int
    last_event_seq: int
    started_at: datetime
    updated_at: datetime
    cutoff: datetime
    resumable: bool


class EventInfo(BaseModel):
    seq: int
    kind: str
    message: str
    at: datetime


class Fact(BaseModel):
    key: str
    title: str
    type: str
    status: str
    category: Literal["todo", "doing", "done"]
    priority: str
    rank: Literal["high", "medium", "low", "other"]
    assignee: str
    created_at: datetime
    url: str | None


class Item(Fact):
    run_id: str
    case_id: str
    evidence_ref: str
    observed_at: datetime
    first_seen: bool
    page: int


class Items(BaseModel):
    items: list[Item]
    next_cursor: int | None


class Question(Closed):
    question: str = Field(min_length=1, max_length=260)
    model: str = Field("local", min_length=1, max_length=64)
    confirmed_revision: int | None = None


class Answer(BaseModel):
    answer: str
    model: str
    route: list[str] = Field(default_factory=list)
    revision: int = 0
    evidence: list[Item]
    complete: bool


class Problem(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message
