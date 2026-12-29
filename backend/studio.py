"""Project-scoped drafts, immutable releases and resumable graph runs."""

import hashlib
import json
import time
from datetime import datetime
from typing import Annotated, Literal

import httpx
from pydantic import Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from . import business
from .assistant import ModelGateway
from .connections import host
from .contracts import Closed, Item, Problem, Query
from .database import (
    Case,
    Dispatch,
    Observation,
    Run,
    StudioRelease,
    StudioRun,
    StudioTemplate,
    uid,
)
from .domain import Page, ReadFailure, verified_rows
from .flows import (
    INSTRUCTION,
    PRIVATE,
    Advice,
    FlowChoice,
    FlowStart,
    Mode,
    choices,
    numbered,
    resolve,
    source,
)
from .graph import (
    DESK,
    READS,
    Graph,
    NodeKey,
    RunState,
    Stage,
    Walk,
    assemble,
    compile_graph,
    input_fields,
    progress,
    simulate_action,
)
from .ledger import item_view, log_event, utc
from .routing import provider_config

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Ref = Annotated[str, StringConstraints(pattern="^[a-f0-9]{32}$")]


class SaveDraft(Closed):
    id: Ref | None = None
    name: Name
    revision: int = Field(ge=0)
    graph: Graph


class Revision(Closed):
    revision: int = Field(ge=1)


class Release(Closed):
    id: str
    number: int
    name: str
    created: datetime
    graph: Graph


class Template(Closed):
    id: str
    name: str
    revision: int
    latest: int
    graph: Graph
    updated: datetime
    release_id: str | None
    changed: bool


class RunHead(Closed):
    batch: str | None = None
    id: str
    release: str
    name: str
    number: int
    state: RunState
    key: str
    title: str
    updated: datetime


class StudioHome(Closed):
    repositories: list[str]
    destination: str
    notification_blocked: str
    workitem_blocked: str
    actions_blocked: str
    jira_blocked: str
    gitlab_blocked: str
    templates: list[Template]
    engines: list[FlowChoice]
    history: list[RunHead]


class BatchTarget(Closed):
    repo: str = Field("", max_length=200)
    iid: int | None = Field(None, ge=1, le=2147483647, strict=True)
    evidence: Ref


class StartGraph(BatchTarget):
    release: Ref
    mode: Mode


class BatchStart(Closed):
    release: Ref
    mode: Mode
    items: list[BatchTarget] = Field(min_length=2, max_length=30)


class StepCommand(Revision):
    action: Literal[
        "submit",
        "simulate_action",
        "confirm_model",
        "confirm_read",
        "approve",
        "reject",
        "renew",
        "send",
        "reconcile",
        "cancel",
    ]
    node: NodeKey | None = None
    text: str = Field(default="", max_length=32000)
    recipient: str = Field(default="", max_length=200)
    fields: dict[str, str] = Field(default_factory=dict, max_length=6)


class Instance(Walk):
    id: str
    revision: int
    mode: Mode
    needs_approval: bool = False
    release: Release
    item: Item
    updated: datetime


def release_view(r):
    return Release(id=r.id, number=r.number, name=r.name, created=utc(r.created), graph=r.graph)


def template_view(t, r):
    graph = Graph.model_validate(t.graph)
    return Template(
        id=t.id,
        name=t.name,
        revision=t.revision,
        latest=t.latest,
        graph=graph,
        updated=utc(t.updated),
        release_id=r.id if r else None,
        changed=not r
        or t.name != r.name
        or graph.execution() != Graph.model_validate(r.graph).execution(),
    )


def state(r):
    return "UNKNOWN" if r.state == "RUNNING" and time.time() - r.updated > 150 else r.state


def stages(row):
    steps = {k: Stage.model_validate(v) for k, v in row.steps.items()}
    if state(row) == "UNKNOWN":
        for step in steps.values():
            if step.status == "RUNNING":
                step.status = "UNKNOWN"
                step.output = "请求结果未知，请先核实远端记录。不会自动重试。"
    return steps


def persist(row, walk):
    row.steps = walk.model_dump(mode="json")["steps"]
    row.state = walk.state
    row.revision += 1
    row.updated = time.time()


def one(s, stmt):
    row = s.scalar(stmt)
    if not row:
        raise Problem(404, "当前项目没有这条工作流记录")
    return row


def current(t):
    return select(StudioRelease).where(
        StudioRelease.template == t.id, StudioRelease.number == t.latest
    )


class Studio:
    def __init__(self, directory, transport=None):
        self.directory = directory
        self.db = directory.db
        self.cfg = directory.cfg
        self.transport = transport
        self.session = uid()

    def home(self, scope):
        with self.db.session() as s:
            self.directory.guard(s, scope)
            engines, _ = choices(self.cfg, self.directory.read(s), scope.project)
            templates = s.execute(
                select(StudioTemplate, StudioRelease)
                .outerjoin(
                    StudioRelease,
                    (StudioRelease.template == StudioTemplate.id)
                    & (StudioRelease.number == StudioTemplate.latest),
                )
                .where(
                    StudioTemplate.scope == scope.namespace, StudioTemplate.deleted_name.is_(None)
                )
                .order_by(StudioTemplate.updated.desc())
            )
            rows = s.execute(
                select(StudioRun, StudioRelease, Observation)
                .join(StudioRelease, StudioRun.release == StudioRelease.id)
                .join(Observation, StudioRun.evidence == Observation.evidence)
                .where(StudioRun.scope == scope.namespace)
                .order_by(StudioRun.updated.desc())
                .limit(60)
            )
            history = []
            for row, r, obs in rows:
                history.append(
                    RunHead(
                        batch=row.batch,
                        id=row.id,
                        release=r.id,
                        name=r.name,
                        number=r.number,
                        key=obs.snapshot["key"],
                        title=obs.snapshot["title"],
                        state=state(row),
                        updated=utc(row.updated),
                    )
                )
            catalog = self.directory.read(s)
            project = catalog.project(scope.project)
            destination, blocked = business.destination(scope, catalog)
            repos = business.repositories(scope, project)
            jira_blocked = gitlab_blocked = workitem_blocked = ""
            if scope.mode == "jira":
                if "jira" in catalog.paused_connections or not scope.jira_token:
                    jira_blocked = "请配置 Jira 并恢复连接"
                if (
                    "gitlab" in catalog.paused_connections
                    or not scope.gitlab_url
                    or not scope.gitlab_token
                ):
                    gitlab_blocked = workitem_blocked = "请配置 GitLab 并恢复连接"
                elif not repos:
                    gitlab_blocked = "请在项目管理中配置可用的代码仓"
            return StudioHome(
                repositories=repos,
                workitem_blocked=workitem_blocked,
                actions_blocked="工作台操作节点需要本机个人版"
                if scope.mode == "jira" and not scope.personal
                else "",
                jira_blocked=jira_blocked,
                gitlab_blocked=gitlab_blocked,
                destination=destination,
                notification_blocked=blocked,
                templates=[template_view(t, r) for t, r in templates],
                engines=engines,
                history=history,
            )

    def template(self, s, scope, tid, revision=None):
        t = one(
            s,
            select(StudioTemplate).where(
                StudioTemplate.scope == scope.namespace,
                StudioTemplate.id == tid,
                StudioTemplate.deleted_name.is_(None),
            ),
        )
        if revision is not None and t.revision != revision:
            raise Problem(409, "草稿已在其他页面更新。请先导出你的改动，刷新后再核对。")
        return t

    def save(self, scope, body: SaveDraft):
        if PRIVATE.search(body.name):
            raise Problem(422, "请移除模板名称中的敏感信息或链接")
        with self.db.transaction() as s:
            self.directory.guard(s, scope)
            same = s.scalar(
                select(StudioTemplate.id).where(
                    StudioTemplate.scope == scope.namespace, StudioTemplate.name == body.name
                )
            )
            if same and same != body.id:
                raise Problem(409, "已有同名工作流，请换一个名称")
            if body.id:
                t = self.template(s, scope, body.id, body.revision)
                t.revision += 1
            else:
                if body.revision != 0:
                    raise Problem(409, "新模板请从初始版本创建")
                t = StudioTemplate(scope=scope.namespace, revision=1, latest=0)
                s.add(t)
            t.name = body.name
            t.graph = body.graph.model_dump(mode="json", exclude_none=True)
            t.updated = time.time()
            s.flush()
            return template_view(t, s.scalar(current(t)))

    def remove(self, scope, tid, revision):
        with self.db.transaction() as s:
            self.directory.guard(s, scope)
            t = self.template(s, scope, tid, revision)
            # Preserve release foreign keys for the inbox, history and read-back.
            t.deleted_name = t.name
            t.name = "deleted-" + t.id
            t.revision += 1
            return {"removed": tid}

    def publish(self, scope, tid, revision):
        with self.db.transaction() as s:
            self.directory.guard(s, scope)
            t = self.template(s, scope, tid, revision)
            graph = Graph.model_validate(t.graph)
            compile_graph(graph)
            known = {"auto", "local", *(m.id for m in self.directory.read(s).profiles if m.enabled)}
            if any(n.model and n.model not in known for n in graph.nodes):
                raise Problem(422, "存在已移除或停用的模型，请重新选择")
            last = s.scalar(current(t))
            if last and not template_view(t, last).changed:
                return template_view(t, last)
            t.revision += 1
            t.latest += 1
            t.updated = time.time()
            r = StudioRelease(
                template=t.id, number=t.latest, name=t.name, graph=t.graph, created=t.updated
            )
            s.add(r)
            s.flush()
            return template_view(t, r)

    def versions(self, scope, tid):
        with self.db.session() as s:
            self.template(s, scope, tid)
            return [
                release_view(r)
                for r in s.scalars(
                    select(StudioRelease)
                    .where(StudioRelease.template == tid)
                    .order_by(StudioRelease.number.desc())
                )
            ]

    def release(self, s, scope, rid):
        return one(
            s,
            select(StudioRelease)
            .join(StudioTemplate)
            .where(StudioTemplate.scope == scope.namespace, StudioRelease.id == rid),
        )

    def find(self, s, scope, rid):
        return one(
            s, select(StudioRun).where(StudioRun.id == rid, StudioRun.scope == scope.namespace)
        )

    def needs_approval(self, row, steps):
        return state(row) == "WAITING" and any(
            v.expires
            and (v.expires.timestamp() <= time.time() or (v.approver and v.session != self.session))
            for v in steps.values()
        )

    def view(self, s, scope, row):
        item, _ = source(s, scope, row.evidence)
        r = self.release(s, scope, row.release)
        steps = stages(row)
        return Instance(
            needs_approval=self.needs_approval(row, steps),
            id=row.id,
            revision=row.revision,
            state=state(row),
            mode=row.mode,
            release=release_view(r),
            item=item,
            updated=utc(row.updated),
            steps=steps,
        )

    def read(self, scope, rid):
        with self.db.session() as s:
            return self.view(s, scope, self.find(s, scope, rid))

    def refresh_jira(self, scope, evidence):
        # Fetch the same issue endpoint used for notification checks, not a possibly
        # lagging search index. Store a new observation and never edit the original.
        with self.db.session() as s:
            self.directory.guard_query(s, scope)
            item, complete = source(s, scope, evidence)
            if (
                scope.mode != "jira"
                or not complete
                or scope.project not in scope.allowed_jira_projects
            ):
                raise Problem(403, "只能刷新已完成查询中的真实 Jira。")
            external_id = s.get(Case, item.case_id).external_id
        try:
            with httpx.Client(
                transport=self.transport,
                timeout=scope.request_timeout_seconds,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                fresh = business.read_jira(client, scope, item, external_id)
            now = time.time()
            day = fresh.fact.created_at.astimezone(scope.tz).date()
            query = Query(start=day, through=day, issue_key=item.key)
            facts = verified_rows(Page([fresh], None), query, scope, now)
            if external_id not in facts:
                raise Problem(409, "当前事项超出查询范围，请核对 Jira。")
        except (ReadFailure, httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            raise Problem(502, "无法刷新 Jira，请核对连接、负责人和事项权限。") from None
        with self.db.transaction() as s:
            self.directory.guard_query(s, scope)
            run = Run(
                id=uid(),
                scope=scope.namespace,
                query=query.model_dump(mode="json", by_alias=True),
                status="SUCCEEDED",
                started=now,
                updated=now,
                cutoff=now,
                pages=1,
                count=1,
                seq=0,
            )
            s.add(run)
            s.flush()
            obs = Observation(
                run=run.id,
                case=item.case_id,
                at=now,
                page=1,
                first_seen=False,
                snapshot=fresh.fact.model_dump(mode="json"),
            )
            s.add(obs)
            log_event(s, run, "SUCCEEDED", "已从 Jira 详情刷新 1 项，原快照与审批保持独立。")
            s.flush()
            return item_view(obs)

    def start(self, scope, body: StartGraph, token):
        with self.db.transaction() as s:
            self.directory.guard(s, scope)
            return self._start(s, scope, body, token)

    def batch_start(self, scope, body: BatchStart, token):
        batch = hashlib.sha256(token.encode()).hexdigest()
        payload = body.model_dump_json()
        tokens = [
            hashlib.sha256(f"{batch}:{index}:{payload}".encode()).hexdigest()
            for index in range(len(body.items))
        ]
        with self.db.transaction() as s:
            self.directory.guard(s, scope)
            previous = set(
                s.scalars(
                    select(StudioRun.token).where(
                        StudioRun.scope == scope.namespace, StudioRun.batch == batch
                    )
                )
            )
            if previous and previous != set(tokens):
                raise Problem(409, "该批次已提交，不能替换事项、版本或 MR。")
            # No network I/O here. Validate and start the entire selection in one transaction.
            runs = []
            cases = set()
            for index, target in enumerate(body.items):
                request = StartGraph(release=body.release, mode=body.mode, **target.model_dump())
                try:
                    run = self._start(s, scope, request, tokens[index], batch)
                except Problem as exc:
                    raise Problem(
                        exc.status, f"第 {index + 1} 项未通过检查，未创建批次。{exc.message}"
                    ) from None
                if run.item.case_id in cases:
                    raise Problem(422, "同一事项只可选一个快照，请取消重复选择。")
                cases.add(run.item.case_id)
                runs.append(
                    RunHead(
                        id=run.id,
                        batch=batch,
                        release=run.release.id,
                        name=run.release.name,
                        number=run.release.number,
                        state=run.state,
                        key=run.item.key,
                        title=run.item.title,
                        updated=run.updated,
                    )
                )
            return runs

    def _start(self, s, scope, body, token, batch=None):
        prev = s.scalar(
            select(StudioRun).where(StudioRun.scope == scope.namespace, StudioRun.token == token)
        )
        if prev:
            if prev.batch != batch:
                raise Problem(409, "提交键已被其他运行使用")
            previous = next((v for v in stages(prev).values() if v.iid), Stage())
            if (prev.evidence, prev.release, prev.mode, previous.repo, previous.iid) != (
                body.evidence,
                body.release,
                body.mode,
                body.repo,
                body.iid,
            ):
                raise Problem(409, "此提交键已用于另一次运行")
            return self.view(s, scope, prev)
        item, complete = source(s, scope, body.evidence)
        if not complete:
            raise Problem(409, "本次查询尚未完成，请先完成采集")
        release = self.release(s, scope, body.release)
        self.template(s, scope, release.template)
        graph = Graph.model_validate(release.graph)
        catalog = self.directory.read(s)
        engines = {c.id: c for c in choices(self.cfg, catalog, scope.project)[0]}
        project = catalog.project(scope.project)
        has_mr = any(n.kind == "gitlab" for n in graph.nodes)
        notify = any(n.kind == "feishu" for n in graph.nodes)
        if has_mr and (not body.iid or body.repo not in business.repositories(scope, project)):
            raise Problem(403, "请指定已授权代码仓和 MR 编号")
        if not has_mr and (body.iid or body.repo):
            raise Problem(422, "此流程没有 GitLab 查询节点")
        to, blocked = business.destination(scope, catalog)
        if notify and blocked:
            raise Problem(403, blocked)
        steps = {}
        for n in graph.nodes:
            if n.kind in DESK and scope.mode == "jira":
                self.directory.guard_query(s, scope)
                if not scope.personal or not scope.jira_token or not scope.access_key:
                    raise Problem(403, "请在本机个人版配置 Jira 工作台")
                if n.kind == "workitem" and (
                    not scope.gitlab_url
                    or not scope.gitlab_token
                    or "gitlab" in catalog.paused_connections
                ):
                    raise Problem(403, "请配置 GitLab 并恢复连接")
            step = Stage(
                simulated=scope.mode == "fixture"
                and n.kind in (*READS, *DESK, "approval", "feishu")
            )
            if n.kind in READS:
                step.engine = "只读查询"
                step.recipient = (
                    host(scope.jira_url if n.kind == "jira" else scope.gitlab_url)
                    if not step.simulated
                    else ""
                )
                step.fields = (
                    {"事项": item.key}
                    if n.kind == "jira"
                    else {"代码仓": body.repo, "MR": f"!{body.iid}"}
                )
                if n.kind == "gitlab":
                    step.repo, step.iid = body.repo, body.iid
                    step.manual_mr = scope.personal
                    if step.manual_mr:
                        step.fields["手动关联"] = item.key
            if notify and n.kind in ("approval", "feishu"):
                step.recipient = to
            if n.kind in (*READS, "feishu") and not step.simulated:
                business.check_scope(scope, catalog, n.kind, step)
            if n.model and body.mode == "assist":
                m = engines.get(n.model)
                if not m or m.reason:
                    raise Problem(403, f"「{n.name}」模型不可用，请检查授权或选手动逐步")
                step.engine = m.label
                step.recipient = m.recipient
            steps[n.id] = step
        row = StudioRun(
            scope=scope.namespace,
            release=release.id,
            evidence=body.evidence,
            mode=body.mode,
            revision=0,
            token=token,
            batch=batch,
            created=time.time(),
            config=catalog.revision,
        )
        persist(row, progress(graph, item, body.mode, steps))
        s.add(row)
        s.flush()
        return self.view(s, scope, row)

    def route(self, s, scope, row, graph, node, step, item, steps):
        body = FlowStart(
            evidence=item.evidence_ref,
            mode=row.mode,
            goal=graph.goal,
            model=node.model,
            revision=row.config,
            recipient=step.recipient,
        )
        p = resolve(self.cfg, self.directory.read(s), scope.project, body)
        if not p or step.fields != input_fields(graph, item, node, steps) or row.mode != "assist":
            raise Problem(409, "接收方或输入已变化，请重新发起")
        return p

    def check_business(self, s, scope, row, run, node, recheck=False):
        catalog = self.directory.read(s)
        # A read-back of an already recorded message cannot send. Revalidate the
        # current scope, recipient, approval and dispatch even after unrelated edits.
        if row.config != catalog.revision and not (
            recheck and node.kind == "feishu" and run.steps[node.id].message_id
        ):
            raise Problem(409, "项目配置已改变，请重新发起")
        step = run.steps[node.id]
        if not step.simulated:
            business.check_scope(scope, catalog, node.kind, step)
        if node.kind != "feishu":
            return
        if not step.simulated and not recheck:
            for mr in run.steps.values():
                if mr.mr_state and mr.status == "DONE":
                    business.check_scope(scope, catalog, "gitlab", mr)
        gate = next(run.steps[n.id] for n in run.release.graph.nodes if n.kind == "approval")
        if (
            gate.status != "DONE"
            or gate.approver != scope.operator
            or step.recipient != gate.recipient
            or step.fields != gate.fields
            or step.fields != {"事项": run.item.key, "正文": run.steps["review"].output}
        ):
            raise Problem(403, "审批人与本次通知或定稿不一致")
        if not recheck and (
            gate.session != self.session
            or not gate.expires
            or gate.expires.timestamp() <= time.time()
        ):
            raise Problem(409, "授权已失效，请重新审批")
        if not step.simulated and len(business.notification(step).encode()) > 18000:
            raise Problem(422, "通知过长，请精简定稿后重新发起")

    def advance(self, scope, rid, body: StepCommand):
        with self.db.transaction() as s:
            self.directory.guard(s, scope)
            row = self.find(s, scope, rid)
            run = self.view(s, scope, row)
            steps = run.steps
            graph = run.release.graph
            if run.revision != body.revision:
                raise Problem(409, "进度已变化，请刷新核对")
            if body.action == "cancel" and run.state in ("WAITING", "RUNNING"):
                if any(n.kind == "feishu" and steps[n.id].status == "RUNNING" for n in graph.nodes):
                    raise Problem(409, "已发起通知或对账，无法撤回，请等待结果")
                for step in steps.values():
                    if step.status in ("WAITING", "CONSENT", "RUNNING", "PENDING"):
                        step.finish("已取消", "CANCELLED")
                persist(row, Walk(state="CANCELLED", steps=steps))
                return self.view(s, scope, row)
            reconcile = body.action == "reconcile" and run.state == "UNKNOWN"
            if (run.state != "WAITING" and not reconcile) or body.node not in steps:
                raise Problem(409, "当前运行不接受该操作")
            step = steps[body.node]
            node = next(n for n in graph.nodes if n.id == body.node)
            k = node.kind
            if body.action in (
                "approve",
                "send",
                "confirm_model",
                "confirm_read",
                "reconcile",
            ) and (step.recipient != body.recipient or step.fields != body.fields):
                raise Problem(409, "请核对本次接收方及字段")
            if k in DESK:
                if (
                    step.status != "WAITING"
                    or not step.simulated
                    or body.action != "simulate_action"
                ):
                    raise Problem(409, "请从该节点打开工作台，核对并确认本次操作")
                simulate_action(node, step)
            elif body.action == "renew" and run.needs_approval and k in ("approval", "feishu"):
                for n in graph.nodes:
                    if n.kind in ("approval", "feishu"):
                        old = steps[n.id]
                        steps[n.id] = Stage(simulated=old.simulated, recipient=old.recipient)
            elif (
                k == "approval"
                and step.status == "WAITING"
                and body.action in ("approve", "reject")
            ):
                step.approver = scope.operator
                step.session = self.session
                if body.action == "reject":
                    step.finish("已驳回，未发送。", "CANCELLED")
                    for other in steps.values():
                        if other.status == "PENDING":
                            other.finish("已取消", "CANCELLED")
                    persist(row, Walk(state="CANCELLED", steps=steps))
                    return self.view(s, scope, row)
                if (
                    run.needs_approval
                    or not step.expires
                    or step.expires.timestamp() <= time.time()
                ):
                    raise Problem(409, "审批已过期，请刷新后重新审批")
                step.finish("审批通过 · " + scope.operator)
            elif body.action == "submit" and step.status == "WAITING" and k != "approval":
                if not body.text.strip() or (
                    k not in ("draft", "review") and len(body.text) > 1500
                ):
                    raise Problem(422, "请填写有效内容。核对和补充信息最多 1500 字。")
                step.finish(body.text.strip())
            elif (
                step.status == "CONSENT"
                and body.action
                == ("confirm_read" if k in READS else "send" if k == "feishu" else "confirm_model")
            ) or (reconcile and k == "feishu" and step.status == "UNKNOWN" and step.message_id):
                if k in (*READS, "feishu"):
                    self.check_business(s, scope, row, run, node, reconcile)
                    if k == "feishu" and not step.simulated:
                        fingerprint = business.fingerprint(scope, step)
                        if reconcile:
                            existing = s.get(Dispatch, fingerprint)
                            if (
                                not existing
                                or existing.run != rid
                                or existing.message_id != step.message_id
                            ):
                                raise Problem(409, "对账记录不匹配")
                        else:
                            # A unique reservation also serializes requests across owner scopes.
                            try:
                                with s.begin_nested():
                                    s.add(
                                        Dispatch(
                                            fingerprint=fingerprint,
                                            run=rid,
                                            state="RESERVED",
                                            updated=time.time(),
                                        )
                                    )
                                    s.flush()
                            except IntegrityError:
                                raise Problem(
                                    409, "相同通知已有发送记录，请先核对运行历史，禁止重复发送"
                                ) from None
                else:
                    self.route(s, scope, row, graph, node, step, run.item, steps)
                if k == "feishu" and step.simulated:
                    step.finish("模拟通知完成，未发送真实消息。")
                else:
                    step.status = "RUNNING"
                    step.claimed = False
                    step.started = utc(time.time())
                    step.ended = None
                    step.output = ""
                    persist(row, Walk(state="RUNNING", steps=steps))
                    return self.view(s, scope, row)
            else:
                raise Problem(409, "当前步骤不接受此操作")
            persist(row, progress(graph, run.item, row.mode, steps))
            return self.view(s, scope, row)

    def generate(self, scope, rid, node_id, revision):
        # One claim per confirmed revision. Do not hold the DB lock during network I/O.
        with self.db.transaction() as s:
            self.directory.lock(s)
            row = self.find(s, scope, rid)
            if row.revision != revision or state(row) != "RUNNING":
                return
            run = self.view(s, scope, row)
            graph = run.release.graph
            step = run.steps[node_id]
            node = next(n for n in graph.nodes if n.id == node_id)
            if step.status != "RUNNING" or step.claimed:
                return
            tool = node.kind in (*READS, "feishu")
            recheck = bool(step.message_id)
            try:
                self.directory.guard(s, scope)
                if tool:
                    self.check_business(s, scope, row, run, node, recheck)
                    external_id = s.get(Case, run.item.case_id).external_id
                else:
                    profile = self.route(s, scope, row, graph, node, step, run.item, run.steps)
            except Problem as e:
                result = "UNKNOWN" if recheck else "FAILED"
                step.finish(e.message, result)
                if node.kind == "feishu" and not recheck:
                    s.delete(s.get(Dispatch, business.fingerprint(scope, step)))
                persist(row, Walk(state=result, steps=run.steps))
                return
            step.claimed = True
            row.steps = run.model_dump(mode="json")["steps"]

        def check_before_send():
            with self.db.transaction() as s:
                self.directory.guard(s, scope)
                current = self.find(s, scope, rid)
                if current.revision != revision or state(current) != "RUNNING":
                    raise Problem(409, "运行已失效")
                self.check_business(s, scope, current, run, node, recheck)

        def remember_message():
            # Save the remote ID before read-back so a crash can be reconciled without resending.
            with self.db.transaction() as s:
                self.directory.lock(s)
                current = self.find(s, scope, rid)
                if current.revision != revision or current.state != "RUNNING":
                    raise Problem(409, "运行状态已变化")
                record = s.get(Dispatch, business.fingerprint(scope, step))
                record.message_id = step.message_id
                record.updated = time.time()
                record.state = "VERIFYING"
                current.steps = run.model_dump(mode="json")["steps"]

        try:
            if tool:
                mr = next(
                    (v for v in run.steps.values() if v.mr_state and v.status == "DONE"), None
                )
                # An approved transfer can change the expected owner of this run.
                # Retain the original observation and still require a live member check.
                expected = run.item
                order, _ = compile_graph(graph)
                for earlier in order:
                    action = run.steps[earlier.id]
                    if action.verified_owner and action.ticket == run.item.key:
                        expected = expected.model_copy(
                            update={"assignee": scope.people.get(action.verified_owner, "")}
                        )
                value = business.execute(
                    scope,
                    self.transport,
                    expected,
                    external_id,
                    node.kind,
                    step,
                    check_before_send,
                    remember_message,
                    mr,
                )
            else:
                gateway = ModelGateway(provider_config(self.cfg, profile), self.transport)
                advice = gateway.structured(
                    profile.provider,
                    INSTRUCTION
                    + (
                        "按给定的分析重点提出核实建议，未指定时侧重风险排查。"
                        if node.kind == "plan"
                        else "将建议写成可供协调人跟进的简明留言。"
                    ),
                    json.dumps(step.fields, ensure_ascii=False),
                    Advice,
                    limit=1000,
                )
                value = numbered(advice.steps) + "\n\n待确认\n" + numbered(advice.questions)
            result = "DONE"
        except Problem as exc:
            result = "UNKNOWN" if exc.status == 503 else "FAILED"
            step.refreshable = isinstance(exc, business.JiraChanged)
            value = exc.message
        with self.db.transaction() as s:
            self.directory.lock(s)
            row = self.find(s, scope, rid)
            if row.revision != revision or state(row) != "RUNNING":
                return
            if node.kind == "feishu":
                record = s.get(Dispatch, business.fingerprint(scope, step))
                if result == "FAILED" and not recheck:
                    s.delete(record)  # Preflight failed before sending a message.
                else:
                    record.state = result
                    record.message_id = step.message_id
                    record.updated = time.time()
            elif not self.directory.matches(scope, row.config, s):
                value, result = "配置已改变，未采用本次结果", "FAILED"
            if result == "DONE" and node.kind == "draft":
                value = assemble(graph, run.steps, value)
            step.finish(value, result)
            walk = (
                progress(graph, run.item, row.mode, run.steps)
                if result == "DONE"
                else Walk(state=result, steps=run.steps)
            )
            persist(row, walk)
