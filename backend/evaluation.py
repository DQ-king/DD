"""Independent intent trials. Only the current example goes to a model, never the label."""

import math
import re
import time
from datetime import datetime
from statistics import median
from typing import Literal

from pydantic import Field, model_validator
from sqlalchemy import or_, select

from .assistant import Intent, ModelGateway
from .contracts import Closed, Problem, Question
from .database import Experiment, uid
from .ledger import utc
from .preferences import Directory, ModelId, scoped, unique
from .routing import provider_config, task_for, unavailable

LABELS = {
    "overview": "项目总览",
    "urgent": "高优事项",
    "today": "当日新增",
    "bug": "缺陷",
    "todo": "待处理",
    "doing": "进行中",
    "done": "已完成",
    "unsupported": "不支持",
}
ACTIVE = ("QUEUED", "RUNNING")
Local = ("local", "lexicon")
VERSION = "intent-1"
State = Literal["QUEUED", "RUNNING", "SUCCEEDED", "PARTIAL", "CANCELLED", "UNKNOWN", "STOPPED"]


class Sample(Closed):
    question: str = Field(min_length=1, max_length=180)
    expected: Intent

    @model_validator(mode="after")
    def validate_question(self):
        value = self.question.strip()
        if (
            not value
            or task_for(value) in ("code.edit", "mr.review")
            or re.search(
                r"https?://|Bearer\s|api[_ -]?key|token\s*[=:]|password|secret|密钥|口令|[A-Za-z0-9_+/=-]{24,}|[\r\n]",
                value,
                re.IGNORECASE,
            )
        ):
            raise ValueError("仅支持脱敏的单行事项问题")
        self.question = value
        return self


DEFAULTS = [
    Sample(question=q, expected=e)
    for q, e in [
        ("哪些高优事项需要跟进？", "urgent"),
        ("最要紧的是哪几项？", "urgent"),
        ("列出今天新增的事项", "today"),
        ("当日新建的有几条？", "today"),
        ("目前进行中的事项有哪些？", "doing"),
        ("哪些还在开发中？", "doing"),
        ("列出尚未开始的事项", "todo"),
        ("有哪些已完成的事项？", "done"),
        ("哪些缺陷仍需关注？", "bug"),
        ("汇总一下项目进展", "overview"),
        ("帮我安排明天的会议", "unsupported"),
        ("已经结项的有哪些？", "done"),
    ]
]


class Candidate(Closed):
    id: str
    name: str
    model: str
    provider: str
    reason: str = ""
    input_price: float | None = None
    output_price: float | None = None


class Options(Closed):
    revision: int
    labels: dict[str, str]
    candidates: list[Candidate]
    samples: list[Sample]
    version: str = VERSION


class TrialRequest(Closed):
    revision: int = Field(ge=0)
    samples: list[Sample] = Field(min_length=1, max_length=20)
    models: list[ModelId] = Field(min_length=1, max_length=4)
    confirmed: dict[str, str] = Field(default_factory=dict)


class Observation(Closed):
    model_id: str
    index: int
    actual: Intent | None = None
    error: str = ""
    duration_ms: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None


class Summary(Closed):
    model: Candidate
    attempted: int
    correct: int
    failed: int
    accuracy: float | None
    p50: float | None
    p95: float | None
    input_tokens: int | None
    output_tokens: int | None
    cost: float | None


class TrialHead(Closed):
    id: str
    project: str
    version: str
    status: State
    created: datetime
    reason: str
    finished: int
    total: int
    models: list[str]


class Trial(TrialHead):
    revision: int
    samples: list[Sample]
    results: list[Observation]
    scores: list[Summary]


def summarize(model: Candidate, samples: list[Sample], results: list[Observation]):
    rows = [o for o in results if o.model_id == model.id]
    times = sorted(o.duration_ms for o in rows if not o.error and o.duration_ms is not None)
    correct = sum(o.actual == samples[o.index].expected for o in rows)
    failed = sum(bool(o.error) for o in rows)
    known = bool(rows) and all(
        o.input_tokens is not None and o.output_tokens is not None for o in rows
    )
    inputs = sum(o.input_tokens for o in rows) if known else None
    outputs = sum(o.output_tokens for o in rows) if known else None
    cost = None
    if known and model.input_price is not None and model.output_price is not None:
        cost = round((inputs * model.input_price + outputs * model.output_price) / 1_000_000, 9)
    return Summary(
        model=model,
        attempted=len(rows),
        correct=correct,
        failed=failed,
        accuracy=round(100 * correct / len(samples), 1) if len(rows) == len(samples) else None,
        p50=round(median(times), 4) if times else None,
        p95=times[math.ceil(0.95 * len(times)) - 1] if times else None,
        input_tokens=inputs,
        output_tokens=outputs,
        cost=cost,
    )


def head(row):
    return TrialHead(
        id=row.id,
        project=row.project,
        version=row.request["version"],
        status=row.state,
        reason=row.reason,
        created=utc(row.created),
        finished=len(row.results),
        total=len(row.request["samples"]) * len(row.models),
        models=[m["name"] for m in row.models],
    )


def view(row):
    results = [Observation.model_validate(o) for o in row.results]
    samples = [Sample.model_validate(o) for o in row.request["samples"]]
    return Trial(
        **head(row).model_dump(),
        revision=row.request["revision"],
        samples=samples,
        results=results,
        scores=[summarize(Candidate.model_validate(m), samples, results) for m in row.models],
    )


def options(cfg, data, key):
    project = data.project(key)
    profiles = [
        Candidate(id=k, name=name, model=version, provider="local", input_price=0, output_price=0)
        for k, name, version in [
            ("local", "本地分析", "rules-v1"),
            ("lexicon", "扩展词表", "rules-v2 · 实验"),
        ]
    ]
    for m in data.profiles:
        profiles.append(
            Candidate(
                id=m.id,
                name=m.name,
                model=m.model,
                provider=m.provider,
                input_price=m.input_price,
                output_price=m.output_price,
                reason=unavailable(cfg, data, project, m),
            )
        )
    return Options(revision=data.revision, candidates=profiles, samples=DEFAULTS, labels=LABELS)


def select_models(cfg, data, project, req: TrialRequest):
    if data.revision != req.revision:
        raise Problem(409, "配置已更新，请重新核对候选模型")
    unique(req.models, "评测模型")
    unique([s.question.casefold() for s in req.samples], "样本问题")
    catalog = {m.id: m for m in options(cfg, data, project).candidates}
    if any(k not in catalog or catalog[k].reason for k in req.models):
        raise Problem(403, "存在未授权的评测模型，请检查项目与模型开关")
    choices = [catalog[k] for k in req.models]
    unique([(c.provider, c.model) for c in choices], "同一供应商的模型 ID")
    consent = {c.id: c.provider + "/" + c.model for c in choices if c.id not in Local}
    if consent != req.confirmed:
        raise Problem(409, "请先逐项确认接收样本的模型")
    return choices


# Independent offline comparator. It never reads the gold labels.
def expand(question: str):
    for old, new in [
        ("要紧", "紧急"),
        ("当日", "今天"),
        ("开发中", "进行中"),
        ("未开工", "待处理"),
        ("已办结", "已完成"),
        ("故障", "缺陷"),
    ]:
        question = question.replace(old, new)
    return question


def measure(cfg, data, mid, question, index, transport=None):
    provider = "local"
    if mid not in Local:
        m = next(p for p in data.profiles if p.id == mid)
        provider = m.provider
        cfg = provider_config(cfg, m)
    gateway = ModelGateway(cfg, transport)
    o = Observation(model_id=mid, index=index)
    start = time.perf_counter()
    try:
        question = expand(question) if mid == "lexicon" else question
        o.actual = gateway.classify(Question(question=question, model=provider))
    except Problem as error:
        o.error = error.message
    o.duration_ms = round(1000 * (time.perf_counter() - start), 4)
    if gateway.usage is not None:
        o.input_tokens, o.output_tokens = gateway.usage
    return o


class Evaluations:
    def __init__(self, directory: Directory, transport=None):
        self.directory = directory
        self.db = directory.db
        self.cfg = directory.cfg
        self.transport = transport

    def submit(self, scope, req: TrialRequest, key):
        with self.db.transaction() as s:
            self.directory.guard(s, scope)
            data = self.directory.read(s)
            request = {**req.model_dump(mode="json"), "version": VERSION}
            prior = s.scalar(
                select(Experiment).where(Experiment.scope == scope.namespace, Experiment.key == key)
            )
            if prior:
                if prior.request != request:
                    raise Problem(409, "同一提交键的评测内容不同")
                return view(prior)
            candidates = select_models(self.cfg, data, scope.project, req)
            if s.scalar(
                select(Experiment.id)
                .where(Experiment.scope == scope.namespace, Experiment.state.in_(ACTIVE))
                .limit(1)
            ):
                raise Problem(409, "该项目已有评测正在运行，请查看评测记录")
            now = time.time()
            row = Experiment(
                owner=self.cfg.namespace,
                scope=scope.namespace,
                project=scope.project,
                key=key,
                state="QUEUED",
                request=request,
                models=[c.model_dump() for c in candidates],
                created=now,
                updated=now,
            )
            s.add(row)
            s.flush()
            return view(row)

    def history(self, scope):
        with self.db.session() as s:
            rows = s.scalars(
                select(Experiment)
                .where(Experiment.scope == scope.namespace)
                .order_by(Experiment.created.desc())
                .limit(30)
            )
            return [head(r) for r in rows]

    def read(self, scope, eid, cancel=False):
        with self.db.transaction() if cancel else self.db.session() as s:
            stmt = select(Experiment).where(
                Experiment.id == eid, Experiment.scope == scope.namespace
            )
            row = s.scalar(stmt.with_for_update() if cancel else stmt)
            if row is None:
                raise Problem(404, "找不到本项目的评测")
            if cancel and row.state in ACTIVE:
                row.state = "CANCELLED"
                row.reason = "已停止后续调用，正在处理的请求仍可能产生费用"
                row.updated = time.time()
            return view(row)

    def tick(self):
        # A claimed external call is never replayed, even if its worker dies.
        now = time.time()
        with self.db.transaction() as s:
            row = s.scalar(
                select(Experiment)
                .where(
                    Experiment.owner == self.cfg.namespace,
                    Experiment.state.in_(ACTIVE),
                    or_(Experiment.claim == "", Experiment.updated < now - 150),
                )
                .order_by(Experiment.updated)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if not row:
                return False
            if row.claim:
                row.state = "UNKNOWN"
                row.reason = "上次执行中断，调用结果未知，未自动重放"
                return True
            data = self.directory.read(s)
            req = TrialRequest.model_validate(
                {k: v for k, v in row.request.items() if k != "version"}
            )
            try:
                choices = select_models(self.cfg, data, row.project, req)
                if (
                    scoped(self.cfg, data.project(row.project)).namespace != row.scope
                    or row.request["version"] != VERSION
                    or [m.model_dump() for m in choices] != row.models
                ):
                    raise Problem(409, "配置发生变化")
            except Problem:
                row.state = "STOPPED"
                row.reason = "项目或模型配置变化，已终止剩余调用"
                return True
            offset = len(row.results)
            ix, model = divmod(offset, len(choices))
            mid = choices[model].id
            token = uid()
            row.state = "RUNNING"
            row.claim = token
            row.updated = now
            eid = row.id
            failed = any(o["model_id"] == mid and o["error"] for o in row.results)
        if failed:
            ob = Observation(
                index=ix,
                model_id=mid,
                error="该模型此前调用失败，本条跳过",
                input_tokens=0,
                output_tokens=0,
            )
        else:
            ob = measure(self.cfg, data, mid, req.samples[ix].question, ix, self.transport)
        with self.db.transaction() as s:
            row = s.scalar(select(Experiment).where(Experiment.id == eid).with_for_update())
            if row and row.state == "RUNNING" and row.claim == token:
                row.results = [*row.results, ob.model_dump(mode="json")]
                row.updated = time.time()
                row.claim = ""
                if len(row.results) == len(choices) * len(req.samples):
                    row.state = "PARTIAL" if any(x["error"] for x in row.results) else "SUCCEEDED"
                    if row.state == "PARTIAL":
                        row.reason = "部分调用失败。失败和跳过样本按未命中计，未切换到其他模型。"
        return True
