import base64
import json
import secrets
import threading
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal

import anyio
from fastapi import BackgroundTasks, Depends, FastAPI, Header, Request
from fastapi import Query as Param
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .assistant import TASKS, question_key
from .connections import CheckRequest, CheckResult, ConnectionOverview, Connections
from .contracts import (
    TERMINAL,
    Answer,
    Capability,
    EventInfo,
    Item,
    Items,
    PilotReport,
    Problem,
    Query,
    Question,
    RunInfo,
    RunRequest,
)
from .database import Database
from .evaluation import Evaluations, Options, Trial, TrialHead, TrialRequest, options
from .flows import Flow, FlowHead, FlowOptions, FlowStart, FlowTransition, Workflows
from .graph import Rehearsal, Walk, rehearse
from .inbox import Inbox, read_inbox
from .jira_changes import Action, JiraApproval, JiraApprovals, JiraEdit, JiraPreview, JiraResult
from .jira_desk import JiraChoices, JiraDetail, fix_allowed, fix_reporter, open_desk
from .ledger import Ledger
from .local import LocalConfig, register_local
from .preferences import Catalog, Directory, DirectoryView, Service, board_allowed, scoped
from .recent import RecentResult, read_recent
from .roster import RefreshRoster, Roster
from .routing import Decision, Simulation, decide, routed_answer, task_for, unavailable
from .settings import Settings
from .studio import (
    BatchStart,
    Instance,
    Release,
    Revision,
    RunHead,
    SaveDraft,
    StartGraph,
    StepCommand,
    Studio,
    StudioHome,
    Template,
)
from .studio_desk import DeskCommand, DeskResponse, run_desk
from .worker import Worker


def problem(status, message):
    return JSONResponse({"message": message}, status_code=status)


Key = Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[a-zA-Z0-9._-]{8,72}$")]


def create_app(
    cfg: Settings | None = None,
    db: Database | None = None,
    source=None,
    pilot: PilotReport | None = None,
    local: LocalConfig | None = None,
):
    cfg = cfg or Settings()
    db = db or Database(cfg.database_url)
    ledger = Ledger(db, cfg)
    worker = Worker(ledger, source)
    directory = Directory(cfg, db)
    connections = Connections(directory)
    workflows = Workflows(directory)
    studio = Studio(directory)

    @asynccontextmanager
    async def lifespan(app):
        if (
            cfg.seed
            and not cfg.jira_home
            and not directory.read().revision
            and not ledger.history(1)
        ):
            today = datetime.now(cfg.tz).date()
            ledger.command(
                "start",
                "fixture-initial",
                RunRequest(
                    task="jira.collect",
                    scope="uk_pof",
                    mode="read_only",
                    input=Query(start=today - timedelta(days=6), through=today),
                ),
            )
        stop = threading.Event()
        thread = threading.Thread(target=worker.loop, args=(stop,), daemon=True)
        if cfg.embedded_worker:
            thread.start()
        yield
        stop.set()
        if thread.is_alive():
            thread.join(timeout=3)
        db.engine.dispose()

    app = FastAPI(title="Seal", version="0.15.0", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.ledger = ledger
    app.state.pilot_scope = (
        scoped(cfg, directory.read().project(cfg.project)).namespace if pilot else None
    )
    app.state.worker = worker

    @app.middleware("http")
    async def perimeter(req: Request, call_next):
        # Private, single-owner installation. Real mode requires an access key.
        if cfg.access_key:
            credential = base64.b64encode(("seal:" + cfg.access_key.get_secret_value()).encode())
            if not secrets.compare_digest(
                req.headers.get("authorization", "").encode(), b"Basic " + credential
            ):
                return JSONResponse(
                    {"message": "请登录 Seal"},
                    401,
                    headers={"WWW-Authenticate": 'Basic realm="Seal"'},
                )
        if req.method not in ("GET", "HEAD"):
            origin = req.headers.get("origin")
            same_origin = (
                origin is None or origin == f"{req.url.scheme}://{req.headers.get('host')}"
            )
            if not same_origin or req.headers.get("x-seal-client") != "workspace":
                return problem(403, "仅接受工作台同源请求")
        if (
            local
            and local.notice
            and not cfg._team
            and req.url.path.startswith("/api/")
            and req.method != "GET"
            and req.url.path != "/api/v1/local"
            and not req.url.path.startswith(("/api/v1/local/models/", "/api/v1/connections/"))
        ):
            return problem(503, "Jira 连接中断，请在本机配置中重新连接。")
        resp = await call_next(req)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; "
            "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
        )
        if req.url.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=cfg.allowed_hosts, www_redirect=False)

    @app.exception_handler(Problem)
    async def on_problem(_, error):
        return problem(error.status, error.message)

    @app.exception_handler(RequestValidationError)
    async def invalid(_req, _error):
        if _req.url.path.startswith("/api/v1/studio"):
            return problem(422, "请检查模板名称、节点参数、必填项与字段长度，勿填写链接和凭据。")
        if _req.url.path == "/api/v1/flows":
            return problem(422, "请核对处理参数。补充说明仅限脱敏短句，请移除链接、凭据和代码。")
        if _req.url.path == "/api/v1/evaluations":
            return problem(
                422, "请检查评测参数。每条样本限 180 字的脱敏短句，请移除链接、凭据和代码。"
            )
        return problem(422, "参数无效，请检查范围和必填项")

    register_local(app, local, directory)

    @app.get("/api/v1/settings")
    def settings() -> DirectoryView:
        return directory.view()

    @app.post("/api/v1/settings/fms")
    def fms_members(body: RefreshRoster, project: str = cfg.project) -> Roster:
        directory.read().project(project)
        return directory.refresh_roster(body.revision)

    @app.post("/api/v1/settings")
    def save_settings(data: Catalog) -> Catalog:
        return directory.save(data)

    @app.post("/api/v1/routing/simulate")
    def simulate(body: Simulation) -> Decision:
        return decide(
            cfg,
            body.catalog,
            body.project,
            body.task,
            down=body.unavailable,
            assume_connected=body.assume_connected,
        )

    def project_ledger(project: str = cfg.project):
        current = directory.read().project(project)
        return Ledger(db, scoped(cfg, current), directory.guard_query)

    Context = Annotated[Ledger, Depends(project_ledger)]

    @app.get("/api/v1/inbox")
    def inbox(
        project: str | None = None,
        offset: Annotated[int, Param(ge=0)] = 0,
        limit: Annotated[int, Param(ge=0, le=100)] = 20,
    ) -> Inbox:
        return read_inbox(studio, project, offset, limit)

    @app.get("/api/v1/studio")
    def studio_home(ledger: Context) -> StudioHome:
        return studio.home(ledger.cfg)

    @app.post("/api/v1/studio/drafts")
    def save_draft(ledger: Context, body: SaveDraft) -> Template:
        return studio.save(ledger.cfg, body)

    @app.post("/api/v1/studio/templates/{tid}/delete")
    def delete_template(ledger: Context, tid: str, body: Revision) -> dict[str, str]:
        return studio.remove(ledger.cfg, tid, body.revision)

    @app.post("/api/v1/studio/batches", status_code=201)
    def start_batch(ledger: Context, body: BatchStart, key: Key) -> list[RunHead]:
        return studio.batch_start(ledger.cfg, body, key)

    @app.post("/api/v1/studio/templates/{tid}/publish")
    def publish(ledger: Context, tid: str, body: Revision) -> Template:
        return studio.publish(ledger.cfg, tid, body.revision)

    @app.get("/api/v1/studio/templates/{tid}/versions")
    def versions(ledger: Context, tid: str) -> list[Release]:
        return studio.versions(ledger.cfg, tid)

    @app.post("/api/v1/studio/simulate")
    def simulate_studio(ledger: Context, body: Rehearsal) -> Walk:
        return rehearse(body)

    @app.post("/api/v1/studio/evidence/{evidence}/refresh")
    def refresh_evidence(ledger: Context, evidence: str) -> Item:
        return studio.refresh_jira(ledger.cfg, evidence)

    @app.post("/api/v1/studio/runs", status_code=201)
    def start_graph(ledger: Context, body: StartGraph, key: Key) -> Instance:
        return studio.start(ledger.cfg, body, key)

    @app.get("/api/v1/studio/runs/{rid}")
    def read_graph(ledger: Context, rid: str) -> Instance:
        return studio.read(ledger.cfg, rid)

    @app.post("/api/v1/studio/runs/{rid}/advance")
    def advance_graph(
        ledger: Context, rid: str, body: StepCommand, tasks: BackgroundTasks
    ) -> Instance:
        run = studio.advance(ledger.cfg, rid, body)
        if run.state == "RUNNING":
            tasks.add_task(studio.generate, ledger.cfg, rid, body.node, run.revision)
        return run

    @app.get("/api/v1/flows/options")
    def flow_options(ledger: Context, evidence: str) -> FlowOptions:
        return workflows.options(ledger.cfg, evidence)

    @app.get("/api/v1/flows")
    def flow_history(ledger: Context) -> list[FlowHead]:
        return workflows.history(ledger.cfg)

    @app.post("/api/v1/flows", status_code=201)
    def start_flow(ledger: Context, body: FlowStart, key: Key, tasks: BackgroundTasks) -> Flow:
        flow, dispatch = workflows.start(ledger.cfg, body, key)
        if dispatch:
            tasks.add_task(workflows.generate, ledger.cfg, flow.id)
        return flow

    @app.get("/api/v1/flows/{fid}")
    def read_flow(ledger: Context, fid: str) -> Flow:
        return workflows.read(ledger.cfg, fid)

    @app.post("/api/v1/flows/{fid}/advance")
    def advance_flow(ledger: Context, fid: str, body: FlowTransition) -> Flow:
        return workflows.advance(ledger.cfg, fid, body)

    approvals = JiraApprovals()

    @app.post("/api/v1/studio/runs/{rid}/desk/{node}")
    def desk_action(ledger: Context, rid: str, node: str, body: DeskCommand) -> DeskResponse:
        scope = ledger.cfg
        if not scope.personal or scope.mode != "jira":
            raise Problem(403, "此操作需要接入真实 Jira 的本机工作台")
        with open_desk(directory, scope.project) as desk:
            return run_desk(studio, scope, approvals, desk, rid, node, body)

    @app.get("/api/v1/jira/fixes")
    def fix_board(
        project: str = "FEL2WD",
        match: Literal["combined", "linked", "reported"] = "combined",
        days: Annotated[int | None, Param(ge=0, le=365)] = None,
        start: Annotated[date | None, Param(alias="from")] = None,
        through: date | None = None,
    ) -> RecentResult:
        selected = project
        if project == "*":
            selected = next(
                (p.key for p in directory.read().projects if board_allowed(cfg, p.key)), cfg.project
            )
        with open_desk(directory, selected) as desk:
            return desk.fixes(days, start, through, all_projects=project == "*", match=match)

    @app.get("/api/v1/jira/issues/{key}")
    def jira_detail(project: str, key: str) -> JiraDetail:
        with open_desk(directory, project) as desk:
            return desk.detail(desk.load(key))

    @app.get("/api/v1/jira/issues/{key}/options")
    def jira_options(project: str, key: str, action: Action) -> JiraChoices:
        with open_desk(directory, project) as desk:
            return desk.choices(desk.detail(desk.load(key)), action)

    @app.post("/api/v1/jira/issues/{key}/preview")
    def jira_preview(project: str, key: str, body: JiraEdit) -> JiraPreview:
        with open_desk(directory, project) as desk:
            return approvals.preview(desk, key, body)

    @app.post("/api/v1/jira/issues/{key}/confirm")
    def jira_confirm(project: str, key: str, body: JiraApproval) -> JiraResult:
        with open_desk(directory, project) as desk:
            return approvals.confirm(desk, key, body)

    @app.post("/api/v1/jira/issues/{key}/reconcile")
    def jira_reconcile(project: str, key: str) -> JiraResult:
        with open_desk(directory, project) as desk:
            return approvals.reconcile(desk, key)

    @app.get("/api/v1/recent/{key}")
    def recent(
        key: str,
        start: Annotated[date | None, Param(alias="from")] = None,
        through: date | None = None,
    ) -> RecentResult:
        return read_recent(directory, key, start=start, through=through)

    @app.get("/api/v1/connections")
    def connection_status() -> ConnectionOverview:
        return connections.overview()

    @app.post("/api/v1/connections/{service}/check")
    def check_connection(service: Service, body: CheckRequest, key: Key) -> CheckResult:
        return connections.check(service, body, key)

    assessments = Evaluations(directory)

    @app.get("/api/v1/evaluations/options")
    def trial_options(ledger: Context) -> Options:
        return options(cfg, directory.read(), ledger.cfg.project)

    @app.get("/api/v1/evaluations")
    def recent_trials(ledger: Context) -> list[TrialHead]:
        return assessments.history(ledger.cfg)

    @app.post("/api/v1/evaluations", status_code=202)
    def new_trial(ledger: Context, body: TrialRequest, key: Key) -> Trial:
        return assessments.submit(ledger.cfg, body, key)

    @app.get("/api/v1/evaluations/{eid}")
    def trial(ledger: Context, eid: str) -> Trial:
        return assessments.read(ledger.cfg, eid)

    @app.post("/api/v1/evaluations/{eid}/cancel")
    def stop_trial(ledger: Context, eid: str) -> Trial:
        return assessments.read(ledger.cfg, eid, cancel=True)

    @app.get("/api/v1/capabilities")
    def capabilities(project: str = cfg.project) -> Capability:
        data = directory.read()
        current = data.project(project)
        settings = scoped(cfg, current)
        names = {"local": "本地分析", **{p.id: p.name for p in data.profiles}}
        return Capability(
            jira_home=cfg.jira_home,
            fix_board=fix_allowed(cfg, data),
            fix_reporter=fix_reporter(settings),
            local_config=local is not None,
            setup_required=local is not None and not cfg.access_key,
            local_notice=local.notice if local else "",
            first_day=settings._pilot_from if settings.mode == "jira" else None,
            pilot=pilot
            if settings.mode == "jira" and app.state.pilot_scope == settings.namespace
            else None,
            scope="uk_pof" if project == cfg.project else project,
            project_name=current.name,
            source_name="模拟数据"
            if settings.mode == "fixture"
            else ("Jira Data Center" if settings.jira_auth_mode == "bearer" else "Jira Cloud"),
            projects={p.key: p.name for p in data.projects},
            member_roles={
                m.account: m.role for m in current.members if m.account in settings.people
            },
            source=settings.mode,
            people=settings.people,
            project=settings.project,
            kinds=settings.kinds,
            today=datetime.now(settings.tz).date(),
            operator=cfg.operator,
            timezone=settings.timezone,
            model_names=names,
            models=[
                "local",
                *[p.id for p in data.profiles if not unavailable(cfg, data, current, p)],
            ],
            tasks=list(TASKS),
        )

    @app.post("/api/v1/routing/question")
    def preview_question(body: Question, project: str = cfg.project) -> Decision:
        question_key(project, body.question)
        return decide(cfg, directory.read(), project, task_for(body.question), body.model)

    @app.get("/api/v1/runs")
    def history(ledger: Context, limit: Annotated[int, Param(ge=1, le=200)] = 50) -> list[RunInfo]:
        return ledger.history(limit)

    @app.post("/api/v1/runs", status_code=202)
    def submit(ledger: Context, body: RunRequest, key: Key) -> RunInfo:
        if body.scope != ("uk_pof" if ledger.cfg.project == cfg.project else ledger.cfg.project):
            raise Problem(403, "项目与提交范围不一致")
        return ledger.command("start", key, body)

    @app.get("/api/v1/runs/{rid}")
    def snapshot(ledger: Context, rid: str) -> RunInfo:
        return ledger.snapshot(rid)

    @app.post("/api/v1/runs/{rid}/cancel")
    def cancel(ledger: Context, rid: str, key: Key) -> RunInfo:
        return ledger.command("cancel", key, rid=rid)

    @app.post("/api/v1/runs/{rid}/resume", status_code=202)
    def resume(ledger: Context, rid: str, key: Key) -> RunInfo:
        return ledger.command("resume", key, rid=rid)

    @app.get("/api/v1/runs/{rid}/items")
    def issues(
        ledger: Context,
        rid: str,
        cursor: Annotated[int, Param(ge=0)] = 0,
        limit: Annotated[int, Param(ge=1, le=200)] = 100,
    ) -> Items:
        return ledger.items(rid, cursor, limit)

    @app.get("/api/v1/runs/{rid}/timeline")
    def timeline(ledger: Context, rid: str) -> list[EventInfo]:
        return ledger.events(rid)[0]

    @app.get("/api/v1/cases/{cid}")
    def case(ledger: Context, cid: str) -> Item:
        return ledger.case(cid)

    @app.post("/api/v1/runs/{rid}/ask")
    def ask(ledger: Context, rid: str, body: Question) -> Answer:
        data = directory.read()
        if scoped(cfg, data.project(ledger.cfg.project)).namespace != ledger.cfg.namespace:
            raise Problem(409, "配置已变更，请刷新")
        return routed_answer(directory, data, ledger, rid, body)

    @app.get("/api/v1/runs/{rid}/events")
    def events(ledger: Context, rid: str, last_event_id: Annotated[int, Header(ge=0)] = 0):
        ledger.snapshot(rid)

        async def stream():
            last = last_event_id
            idle = 0
            while True:
                entries, status = await anyio.to_thread.run_sync(ledger.events, rid, last)
                for e in entries:
                    last = e.seq
                    yield f"id: {e.seq}\ndata: {e.model_dump_json()}\n\n"
                if status in TERMINAL:
                    yield "event: end\ndata: {}\n\n"
                    return
                if idle % 25 == 0:
                    yield ": keep-alive\n\n"
                idle += 1
                await anyio.sleep(0.35)

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
        )

    web = Path(__file__).resolve().parents[1] / "apps/web/dist"
    if web.is_dir():
        app.mount("/", StaticFiles(directory=web, html=True), name="web")
    return app


if __name__ == "__main__":
    Path(".data").mkdir(exist_ok=True)
    Path(".data/openapi.json").write_text(json.dumps(create_app().openapi()), encoding="utf-8")
