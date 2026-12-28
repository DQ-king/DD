"""Per-owner workspace catalog. A project can narrow server access, never grant it."""

import re
import time
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from . import gemini
from .contracts import Closed, Problem
from .database import ConnectionCheck, Database, Experiment, Preferences, Run
from .roster import CHILD_REPO, CODE_REPO, DOCS_REPO, Roster, load_roster, sample_roster
from .settings import PEOPLE, Settings

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Key = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]{1,23}$")]
ModelId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Provider = Literal["openai_gpt", "DSH", "kimi", "gemini"]
Service = Literal["jira", "gitlab", "feishu", Provider]

TASKS = {
    "jira.ask": "事项问答",
    "jira.urgent": "高优事项",
    "jira.bug": "缺陷查询",
    "jira.progress": "进度查询",
    "issue.plan": "事项处理建议",
    "daily": "日报",
    "weekly": "周报",
    "analysis": "项目分析",
    "management": "项目管理",
    "product": "产品方案",
    "progress": "进度管理",
    "release": "版本管理",
    "chat": "日常对话",
    "plan": "任务规划",
    "summary": "内容摘要",
    "notification": "通知草稿",
}
LOCKED = {"jira.collect": "Jira 采集与计数", "mr.review": "MR 评审", "code.edit": "代码修改"}
LIVE = {"jira.ask", "jira.urgent", "jira.bug", "jira.progress", "jira.collect", "issue.plan"}


class Member(Closed):
    account: str = Field(pattern=r"^[a-zA-Z0-9:@._-]{1,150}$")
    name: Name
    gitlab_username: str = Field("", pattern=r"^[a-zA-Z0-9_.-]{0,100}$")
    feishu_open_id: str = Field("", pattern=r"^(ou_[a-zA-Z0-9_-]{1,120})?$")
    role: Literal["协调人", "研发项目经理", "FDE", "产品经理", "测试", "其他"]


class Project(Closed):
    key: Key
    name: Name
    members: list[Member] = Field(max_length=10000)
    allow_remote: bool
    bugfix_key: Key | None = None
    docs_repo: str = Field("", max_length=200)
    code_repos: list[str] = Field(default_factory=list, max_length=40)


class Profile(Closed):
    id: ModelId
    name: Name
    provider: Provider
    model: str = Field(max_length=150, pattern=r"^[A-Za-z0-9_./:-]*$")
    enabled: bool
    note: str = Field(max_length=120)
    input_price: float | None = Field(None, ge=0, le=1000000, allow_inf_nan=False)
    output_price: float | None = Field(None, ge=0, le=1000000, allow_inf_nan=False)

    @model_validator(mode="after")
    def normalize_model(self):
        if self.provider == "gemini" and self.model:
            self.model = gemini.model_id(self.model)
        return self


class Rule(Closed):
    project: str
    task: str
    order: list[ModelId] = Field(min_length=1, max_length=4)


class Catalog(Closed):
    schema_version: Literal[2] = 2
    paused_connections: list[Service] = Field(default_factory=list, max_length=7)
    revision: int = Field(ge=0)
    projects: list[Project] = Field(min_length=1, max_length=25)
    profiles: list[Profile] = Field(max_length=32)
    rules: list[Rule] = Field(max_length=400)

    def project(self, key):
        for p in self.projects:
            if p.key == key:
                return p
        raise Problem(403, "未授权的项目，请切换至已配置的项目")


class DirectoryView(Closed):
    catalog: Catalog
    tasks: dict[str, str]
    fixed: dict[str, str]
    live: list[str]
    allowed: dict[str, list[str]]
    remote_enabled: bool
    connected: dict[str, bool]
    default_members: list[Member]
    jira_members: dict[str, str]
    jira_auth_mode: str
    roster: Roster | None = None
    roster_notice: str = ""
    team: bool = False
    jira_home: bool = False


def unique(values, what):
    if len(set(values)) != len(values):
        raise Problem(422, what + "不能重复")


def initial_members(cfg: Settings):
    # A complete active group is the default, never a list inferred from assigned tickets.
    if cfg.uses_fms and cfg._roster and cfg._roster.source == "group":
        people = cfg._roster.accounts()
    elif cfg._board_site:
        people = {}
    else:
        people = cfg.people
    users = []
    taken = set()
    for account, name in people.items():
        label = name[:60]
        index = 1
        while label in taken:
            index += 1
            label = f"{name[:28]} · {account[:22]} ({index})"
        taken.add(label)
        role = "其他"
        if account == cfg.jira_account or (not cfg.jira_home and name == cfg.operator):
            role = "协调人"
        elif not cfg.jira_home:
            role = "研发项目经理" if account == "shen" else "FDE"
        users.append(Member(account=account, name=label, role=role))
    return users


def defaults(cfg: Settings):
    users = initial_members(cfg)
    return Catalog(
        revision=0,
        projects=[
            Project(
                key=cfg.project,
                name="英国 POF",
                members=users,
                allow_remote=False,
                bugfix_key="FMS",
                docs_repo=DOCS_REPO,
                code_repos=[CODE_REPO, CHILD_REPO],
            )
        ],
        profiles=[
            Profile(
                id="openai_gpt",
                name="OpenAI GPT",
                provider="openai_gpt",
                model=cfg.openai_model,
                enabled=True,
                note="可试用复杂分析、方案起草，先测试引用准确率。",
            ),
            Profile(
                id="DSH",
                name="DSH",
                provider="DSH",
                model=cfg.dsh_model or "deepseek-v4-flash",
                enabled=True,
                note="可试用日常整理和摘要，关注延迟与单次成本。",
            ),
            Profile(
                id="kimi_plan",
                name="Kimi Pro",
                provider="kimi",
                model=cfg.kimi_model or "kimi-k3.1-pro",
                enabled=True,
                note="用于非代码任务规划和意图评测。独立于受限的代码评审流程。",
            ),
            Profile(
                id="gemini",
                name="Gemini",
                provider="gemini",
                model=cfg.gemini_model or next(iter(cfg.gemini_models), ""),
                enabled=True,
                note="Google Gemini，可用于事项问答、拟定跟进步骤和生成工作流草稿。",
            ),
        ],
        rules=[],
    )


def providers(cfg: Settings):
    return {
        k: sorted(set(v) - {""})
        for k, v in {
            "openai_gpt": [cfg.openai_model, *cfg.openai_models],
            "DSH": [cfg.dsh_model, *cfg.dsh_models],
            "kimi": [cfg.kimi_model, *cfg.kimi_models],
            "gemini": [cfg.gemini_model, *cfg.gemini_models],
        }.items()
    }


def connected(cfg: Settings):
    return {
        "openai_gpt": bool(cfg.openai_key),
        "DSH": bool(cfg.dsh_url and cfg.dsh_key),
        "kimi": bool(cfg.kimi_url and cfg.kimi_key),
        "gemini": bool(cfg.gemini_key),
    }


def eligible(cfg: Settings):
    return {**(cfg._roster.accounts() if cfg.uses_fms and cfg._roster else {}), **cfg.jira_people}


def board_allowed(cfg: Settings, key: str):
    """Caller must resolve the key against the saved catalog first."""
    if not cfg.jira_home:
        return False
    if cfg.personal:
        return cfg._dashboard_keys != [] and bool(cfg.jira_token)
    if cfg._team or cfg._board_site:
        return cfg._dashboard_keys is None or key in cfg._dashboard_keys
    if cfg.jira_auth_mode == "bearer" or cfg.allowed_jira_projects:
        return key in cfg.allowed_jira_projects
    return "allowed_jira_projects" not in cfg.model_fields_set or key == cfg.project


def scoped(cfg: Settings, project: Project):
    members = {u.account: u.name for u in project.members}
    if cfg.jira_home:
        allowed = eligible(cfg)
        if not cfg.uses_fms and project.key == cfg.project and not members.keys() <= allowed.keys():
            raise Problem(403, "只能选择服务端白名单中的 Jira 人员")
        members = {k: v for k, v in members.items() if k in allowed}
        primary = project.key == cfg.project
        authorized = board_allowed(cfg, project.key)
        # Local Jira projects have their own issue types. Never apply FEL2WD metadata to them.
        dynamic = bool(cfg._board_site) or (cfg._team and not primary)
        scope = cfg.board_config().model_copy(
            update={
                "mode": "jira",
                "project": project.key,
                "jira_people": members if authorized else {},
                "jira_kinds": {} if dynamic else cfg.jira_kinds,
                "allowed_jira_projects": (
                    cfg.allowed_jira_projects
                    if primary and not cfg._board_site and project.key in cfg.allowed_jira_projects
                    else [project.key]
                )
                if authorized
                else [],
            }
        )
        scope._any_jira_type = dynamic
        if not primary:
            scope._pilot_from = None
        if not primary or cfg._board_site or project.key not in cfg.allowed_jira_projects:
            scope.feishu_send_enabled = False
        return scope
    if not members:
        raise Problem(422, "模拟项目请至少保留一名成员。")
    demo = cfg.model_copy(update={"mode": "fixture", "project": project.key})
    if project.key != cfg.project or cfg.mode != "fixture" or members != cfg.people:
        demo._fixture_people = members
    return demo


def validate(cfg: Settings, data: Catalog):
    data.project(cfg.project)
    unique(data.paused_connections, "暂停的连接")
    keys = [p.key for p in data.projects]
    unique(keys, "项目键")
    unique([p.name for p in data.projects], "项目名称")
    for p in data.projects:
        for path in [p.docs_repo, *p.code_repos]:
            if path and (
                len(path) > 200
                or not re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+", path)
                or any(part in (".", "..") for part in path.split("/"))
            ):
                raise Problem(422, "仓库请使用 group/project 路径，不能包含链接或凭据")
        if "" in p.code_repos:
            raise Problem(422, "代码仓路径不能为空")
        unique([r.casefold() for r in p.code_repos], "代码仓路径")
        if p.docs_repo and p.docs_repo.casefold() in {r.casefold() for r in p.code_repos}:
            raise Problem(422, "文档仓库和代码仓库需分开登记。")
        if p.key == "FEL2WD" and "project-code/pof/jira-workitems" in {
            r.casefold() for r in [*p.code_repos, p.docs_repo]
        }:
            raise Problem(422, "已停用独立工作项仓库，请直接选择代码仓库。")
        unique([m.gitlab_username.lower() for m in p.members if m.gitlab_username], "GitLab 用户名")
        unique([m.feishu_open_id for m in p.members if m.feishu_open_id], "飞书身份")
        unique([m.account for m in p.members], "人员标识")
        unique([m.name for m in p.members], "同一项目内的显示名")
        scoped(cfg, p)
    ids = ["local", "kimi_pro", "auto", "lexicon", *[m.id for m in data.profiles]]
    unique(ids, "模型标识")
    unique(
        ["本地分析", "扩展词表", "kimi_pro", "自动路由", *[m.name for m in data.profiles]],
        "模型名称",
    )
    unique([(r.project, r.task) for r in data.rules], "项目和任务组合")
    for rule in data.rules:
        if rule.task not in TASKS or rule.project not in ["*", *keys]:
            raise Problem(422, "仅可设置已登记项目和允许调整的任务")
        unique(rule.order, "同一路由中的模型")
        if not set(rule.order) <= set(ids) - {"auto", "kimi_pro", "lexicon"}:
            raise Problem(422, "路由包含未登记或专用模型")


class Directory:
    def __init__(self, cfg: Settings, db: Database):
        self.cfg, self.db = cfg, db

    def read(self, session=None):
        if session is None:
            with self.db.session() as s:
                return self.read(s)
        last = session.scalar(
            select(Preferences)
            .where(Preferences.owner == self.cfg.namespace)
            .order_by(Preferences.revision.desc())
            .limit(1)
        )
        if not last:
            return defaults(self.cfg)
        # Upgrade only stored revisions. Never accept an independent work item target from a client.
        doc = {**last.document, "projects": [dict(p) for p in last.document["projects"]]}
        # Preserve old restrictions on upgrade. A formerly paused service stays paused globally.
        paused = set(doc.get("paused_connections", []))
        for p in doc["projects"]:
            paused.update(p.pop("paused_connections", []))
            legacy = p.pop("work_item_repo", None)
            if legacy == "project-code/pof/jira-workitems" and p["key"] == "FEL2WD":
                p["code_repos"] = list(
                    dict.fromkeys([CODE_REPO, *[r for r in p.get("code_repos", []) if r != legacy]])
                )
        doc["paused_connections"] = sorted(paused)
        data = Catalog.model_validate(doc)
        if self.cfg.jira_home:
            # Upgrade only untouched seed records. Never overwrite a curated member list.
            for project in data.projects:
                accounts = {m.account: m.name for m in project.members}
                placeholder = project.key != self.cfg.project and accounts == {
                    "owner": self.cfg.operator
                }
                sample = (
                    self.cfg._board_site and project.key == self.cfg.project and accounts == PEOPLE
                )
                if (placeholder or sample) and not any(
                    m.gitlab_username or m.feishu_open_id for m in project.members
                ):
                    project.members = initial_members(self.cfg)
        # A saved catalog may predate setup. Replace only built-in placeholders, never custom IDs.
        builtins = {p.id: p for p in defaults(self.cfg).profiles}
        # Once the upgraded catalog is saved, a deliberate deletion stays deleted.
        added = builtins["gemini"]
        if (
            "schema_version" not in doc
            and len(data.profiles) < 32
            and not any(
                m.id == added.id or m.name == added.name or m.provider == added.provider
                for m in data.profiles
            )
        ):
            data.profiles.append(added)
        for profile in data.profiles:
            initial = builtins.get(profile.id)
            placeholder = {
                "DSH": "deepseek-v4-flash",
                "kimi_plan": "kimi-k3.1-pro",
                "openai_gpt": "",
                "gemini": "",
            }
            if (
                initial
                and initial.provider == profile.provider
                and (
                    not profile.model
                    or (
                        profile.model == placeholder[profile.id]
                        and profile.model not in providers(self.cfg)[profile.provider]
                    )
                )
            ):
                profile.model = initial.model
        return data

    def view(self):
        cfg = self.cfg
        data = self.read()
        paused = "jira" in data.paused_connections
        roster = cfg._roster if cfg.jira_home else sample_roster()
        return DirectoryView(
            catalog=data,
            team=cfg.uses_fms,
            jira_home=cfg.jira_home,
            roster=None if paused else roster,
            roster_notice="Jira 已暂停，请在连接管理中恢复。" if paused else cfg._roster_notice,
            tasks=TASKS,
            fixed=LOCKED,
            live=sorted(LIVE),
            allowed=providers(cfg),
            remote_enabled=cfg.model_enabled,
            connected=connected(cfg),
            default_members=initial_members(cfg) if cfg.jira_home and not paused else [],
            jira_members=cfg.jira_people if cfg.jira_home else {},
            jira_auth_mode=cfg.board_config().jira_auth_mode,
        )

    def refresh_roster(self, revision, transport=None):
        def check(s):
            data = self.read(s)
            if revision != data.revision or "jira" in data.paused_connections:
                raise Problem(409, "配置已更改或 Jira 已暂停，请重新打开配置中心。")

        with self.db.session() as s:
            check(s)
        fresh = load_roster(self.cfg, transport)
        with self.db.transaction() as s:
            self.lock(s)
            check(s)
            # Refresh can change the effective permission scope without a catalog edit.
            # Do not strand a queued query or switch the roster halfway through paging.
            future = self.cfg.model_copy()
            future._roster = fresh
            proposed = Directory(future, self.db).read(s)
            for p in self.read(s).projects:
                before = scoped(self.cfg, p).namespace
                if before != scoped(future, proposed.project(p.key)).namespace and s.scalar(
                    select(Run.id)
                    .where(Run.scope == before, Run.status.in_(["RUNNING", "QUEUED"]))
                    .limit(1)
                ):
                    raise Problem(409, p.name + " 仍有查询运行，请先完成或取消后再刷新成员")
            self.cfg._roster = fresh
            self.cfg._roster_notice = ""
        return fresh

    def lock(self, s):
        if not self.db.sqlite:
            s.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:owner))"),
                {"owner": self.cfg.namespace},
            )

    def matches(self, scope, revision, session=None):
        data = self.read(session)
        return (
            data.revision == revision
            and scoped(self.cfg, data.project(scope.project)).namespace == scope.namespace
        )

    def guard(self, s, scope):
        self.lock(s)
        p = self.read(s).project(scope.project)
        if scoped(self.cfg, p).namespace != scope.namespace:
            raise Problem(409, "人员范围已变更，请刷新后重新选择")

    def guard_query(self, s, scope):
        self.guard(s, scope)
        if scope.mode == "jira" and "jira" in self.read(s).paused_connections:
            raise Problem(403, "Jira 已暂停，请先在连接管理中心恢复")

    def save(self, data: Catalog):
        validate(self.cfg, data)
        conflict = Problem(409, "设置已在其他页面更新，请重新打开后再编辑")
        try:
            with self.db.transaction() as s:
                self.lock(s)
                old = self.read(s)
                if self.cfg.jira_home:
                    previous = {p.key: {m.account for m in p.members} for p in old.projects}
                    for p in data.projects:
                        added = {m.account for m in p.members} - previous.get(p.key, set())
                        if not added <= eligible(self.cfg).keys():
                            raise Problem(403, "新成员不在当前 Jira 名单，请刷新核对账号。")
                        if (
                            "jira" in {*old.paused_connections, *data.paused_connections}
                            and not added <= self.cfg.jira_people.keys()
                        ):
                            raise Problem(403, "Jira 已暂停，无法添加新组成员。")
                if data.revision != old.revision:
                    raise conflict
                scopes = {scoped(self.cfg, p).namespace for p in data.projects}
                if s.scalar(
                    select(ConnectionCheck.id)
                    .where(
                        ConnectionCheck.scope == self.cfg.namespace,
                        ConnectionCheck.status == "RUNNING",
                        ConnectionCheck.created > time.time() - 150,
                    )
                    .limit(1)
                ):
                    raise Problem(409, "仍有连接检测运行，请稍后保存")
                if s.scalar(
                    select(Experiment.id)
                    .where(
                        Experiment.owner == self.cfg.namespace,
                        Experiment.state.in_(["QUEUED", "RUNNING"]),
                    )
                    .limit(1)
                ):
                    raise Problem(409, "仍有评测运行，请先完成或取消")
                for project in old.projects:
                    ns = scoped(self.cfg, project).namespace
                    stopping_jira = self.cfg.jira_home and "jira" in data.paused_connections
                    if (ns not in scopes or stopping_jira) and s.scalar(
                        select(Run.id)
                        .where(Run.scope == ns, Run.status.in_(["RUNNING", "QUEUED"]))
                        .limit(1)
                    ):
                        raise Problem(409, project.name + " 仍有查询运行，请先完成或取消")
                updated = data.model_copy(update={"revision": old.revision + 1})
                s.add(
                    Preferences(
                        owner=self.cfg.namespace,
                        revision=updated.revision,
                        document=updated.model_dump(mode="json"),
                        updated=time.time(),
                    )
                )
                return updated
        except IntegrityError:
            raise conflict from None
