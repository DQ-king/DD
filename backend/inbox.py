"""Read-only projection of unfinished work. No commands, recipients or draft bodies."""

from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import load_only

from .contracts import Closed, Problem
from .database import IssueFlow, Observation, Run, StudioRelease, StudioRun, StudioTemplate
from .flows import GOALS
from .graph import DESK
from .ledger import utc
from .preferences import scoped
from .studio import Studio, stages, state


class Pending(Closed):
    project: str
    key: str
    title: str
    source: Literal["flow", "studio"]
    id: str
    name: str
    kind: Literal["unknown", "approval", "confirm", "draft"]
    reason: str
    action: str
    updated: datetime
    observed: datetime
    expires: datetime | None = None


class Inbox(Closed):
    total: int
    issues: int
    attention: int
    entries: list[Pending]


DRAFTS = {
    "CHECKING": ("待核对信息", "继续核对"),
    "DRAFT": ("待起草", "继续起草"),
    "REVIEW": ("草稿待确认", "继续草稿"),
}
ORDER = {"unknown": 0, "approval": 1, "confirm": 2, "draft": 3}


def waiting(studio, row, release, revision):
    # Match the existing runner's default selection, including parallel waiting steps.
    steps = stages(row)
    kinds = {node["id"]: node["kind"] for node in release.graph["nodes"]}
    if state(row) == "UNKNOWN":
        for key, step in steps.items():
            if step.status == "UNKNOWN" and kinds[key] in DESK:
                return "unknown", "工作台操作待核验", "只读核验", None
            if step.status == "UNKNOWN" and kinds[key] == "feishu" and not step.simulated:
                if step.message_id:
                    return "unknown", "投递待对账", "查看对账", None
                return "unknown", "投递结果未知", "人工核实", None
        return None
    if state(row) != "WAITING":
        return None
    if studio.needs_approval(row, steps):
        return "approval", "需重新审批", "重新核对", None
    for status in ("WAITING", "CONSENT"):
        for key, step in steps.items():
            if step.status != status:
                continue
            kind = kinds[key]
            if kind in DESK:
                return "confirm", DESK[kind], "继续流程", None
            if kind in ("approval", "feishu"):
                prefix = "模拟 · " if step.simulated else ""
                reason = "待审批" if kind == "approval" else "待确认通知"
                if not step.simulated and row.config != revision:
                    return "approval", "配置已变化", "核对流程", None
                return (
                    "approval",
                    prefix + reason,
                    "查看审批" if kind == "approval" else "核对通知",
                    step.expires,
                )
            if status == "CONSENT":
                reason = {"jira": "待核验 Jira", "gitlab": "待核验 MR"}.get(kind, "模型调用待确认")
                if row.config != revision:
                    reason = "配置已变化"
            else:
                reason = {"ask": "待补充信息", "review": "定稿待确认", "draft": "待起草"}.get(
                    kind, "待核对信息"
                )
            return "confirm", reason, "继续流程", None
    return None


def scopes(directory, catalog, project):
    projects = [catalog.project(project)] if project is not None else catalog.projects
    return {scoped(directory.cfg, p).namespace: p.key for p in projects}


def read_inbox(studio: Studio, project=None, offset=0, limit=20):
    directory = studio.directory
    catalog = directory.read()
    allowed = scopes(directory, catalog, project)
    entries = []
    cases = set()

    def append(row, obs, name, source, kind, reason, action, expires=None):
        cases.add((row.scope, obs.case))
        entries.append(
            Pending(
                project=allowed[row.scope],
                key=obs.snapshot["key"],
                title=obs.snapshot["title"],
                id=row.id,
                source=source,
                name=name,
                kind=kind,
                reason=reason,
                action=action,
                updated=utc(row.updated),
                observed=utc(obs.at),
                expires=expires,
            )
        )

    # Filter by current policy before looking at either history. Never apply the
    # recent Jira window or the history screen's 60-row cap to unfinished work.
    def candidates(model):
        return (
            select(model, Observation)
            .join(Observation, Observation.evidence == model.evidence)
            .join(Run, Run.id == Observation.run)
            .where(model.scope.in_(allowed), Run.scope == model.scope)
        )

    with directory.db.session() as s:
        drafts = (
            candidates(IssueFlow)
            .options(
                load_only(IssueFlow.scope, IssueFlow.request, IssueFlow.state, IssueFlow.updated)
            )
            .where(IssueFlow.state.in_(DRAFTS.keys()))
        )
        for row, obs in s.execute(drafts):
            append(row, obs, GOALS[row.request["goal"]], "flow", "draft", *DRAFTS[row.state])
        workflows = (
            candidates(StudioRun)
            .add_columns(StudioRelease)
            .options(
                load_only(
                    StudioRun.scope,
                    StudioRun.state,
                    StudioRun.steps,
                    StudioRun.config,
                    StudioRun.updated,
                )
            )
            .join(StudioRelease, StudioRelease.id == StudioRun.release)
            .join(StudioTemplate, StudioTemplate.id == StudioRelease.template)
            .where(
                StudioTemplate.scope == StudioRun.scope,
                StudioRun.state.in_(("WAITING", "UNKNOWN", "RUNNING")),
            )
        )
        for row, obs, release in s.execute(workflows):
            pending = waiting(studio, row, release, catalog.revision)
            if pending:
                append(row, obs, f"{release.name} · v{release.number}", "studio", *pending)
    current = directory.read()
    if current.revision != catalog.revision or scopes(directory, current, project) != allowed:
        raise Problem(409, "项目范围已变化，请刷新待办")
    entries.sort(key=lambda e: (ORDER[e.kind], e.expires or e.updated, e.id))
    return Inbox(
        total=len(entries),
        issues=len(cases),
        attention=sum(e.kind in ("unknown", "approval") for e in entries),
        entries=entries[offset : offset + limit],
    )
