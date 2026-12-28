"""Capability checks. Neither destinations nor credentials are taken from the request."""

import hashlib
import json
import time
from datetime import datetime
from typing import Literal
from urllib.parse import quote, urlsplit

import httpx
from pydantic import Field
from sqlalchemy import select

from . import gemini
from .contracts import Closed, Problem
from .database import ConnectionCheck, uid
from .ledger import utc
from .preferences import Catalog, Directory, Service, board_allowed, providers, validate
from .roster import CHILD_REPO, CODE_REPO, DOCS_REPO, GITLAB_SITE, JIRA_SITE
from .routing import unavailable
from .settings import Settings

Status = Literal["RUNNING", "VERIFIED", "DENIED", "UNAVAILABLE", "UNCONFIRMED", "UNKNOWN"]
MODEL_SERVICES = {"openai_gpt": "OpenAI", "DSH": "DSH", "kimi": "Kimi", "gemini": "Gemini"}
APP_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"


class Reference(Closed):
    key: str
    hint: str
    ok: bool
    example: str = ""


class Target(Closed):
    name: str
    label: str = ""
    blocked: str = ""


class Connection(Closed):
    id: Service
    paused: bool = False
    name: str
    description: str
    host: str
    action: str
    fields: list[Reference]
    workflow_fields: list[Reference] = Field(default_factory=list)
    targets: list[Target]
    snapshot: str = ""


class CheckRequest(Closed):
    target: str = Field(min_length=1, max_length=200)
    snapshot: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirmed: bool = Field(strict=True)


class CheckResult(Closed):
    id: str
    service: Service
    target: str
    snapshot: str
    created: datetime
    status: Status
    message: str
    duration_ms: int | None


class ConnectionOverview(Closed):
    revision: int
    services: list[Connection]
    history: list[CheckResult]


def ref(name, value, hint, example=""):
    # Only static examples can leave the process. No value, prefix, length or hash.
    return Reference(key="SEAL_" + name, hint=hint, ok=bool(value), example=example)


def host(url):
    try:
        addr = urlsplit(url)
        name = addr.hostname or ""
        if ":" in name:
            name = "[" + name + "]"
        return f"{name}:{addr.port}" if addr.port else name
    except ValueError:
        return ""


def model_url(cfg, service):
    if service == "gemini":
        return gemini.MODELS
    if service == "openai_gpt":
        return "https://api.openai.com/v1/models"
    url = (cfg.dsh_url if service == "DSH" else cfg.kimi_url).rstrip("/")
    if url.endswith("/chat/completions"):
        return url.removesuffix("/chat/completions") + "/models"
    return url + "/models" if url.endswith("/v1") else ""


def model_entry(cfg: Settings, catalog: Catalog, service: Service):
    prefix = "OPENAI" if service == "openai_gpt" else service.upper()
    key = getattr(cfg, prefix.lower() + "_key")
    endpoint = model_url(cfg, service)
    allowed = providers(cfg)[service]
    fields = [
        ref("MODEL_ENABLED", cfg.model_enabled, "服务端允许外部模型", "true"),
        ref(prefix + "_KEY", key, "供应商 API Key"),
        ref(prefix + "_MODEL", allowed, "至少一个授权 ID，也可用对应的 _MODELS 列表"),
    ]
    if service in ("DSH", "kimi"):
        fields.append(
            ref(
                prefix + "_URL",
                endpoint,
                "使用 /v1 或 /v1/chat/completions 地址",
                "https://api.moonshot.cn/v1" if service == "kimi" else "",
            )
        )
    if service == "DSH" and endpoint.startswith("http://"):
        fields.append(
            ref("DSH_ALLOW_LOOPBACK", cfg.dsh_allow_loopback, "仅限后端所在主机的回环服务", "true")
        )
    targets = []
    for profile in catalog.profiles:
        if profile.provider != service:
            continue
        blocked = unavailable(cfg, catalog, None, profile)
        label = profile.name + " · " + (profile.model or "未填写模型 ID")
        targets.append(Target(name=profile.id, label=label, blocked=blocked))
    if not targets:
        targets = [Target(name="未添加模型", blocked="请先在模型管理中添加该供应商的模型")]
    return Connection(
        id=service,
        name=MODEL_SERVICES[service],
        description="模型目录 · "
        + str(sum(p.provider == service for p in catalog.profiles))
        + " 个模型",
        host=host(endpoint),
        action=(
            "读取所选模型的信息，核对是否支持 generateContent。不会发送提示词或 Jira 内容。"
            if service == "gemini"
            else "读取模型目录，核对所选 ID 是否可见。不提交提示词，不验证生成权限。"
        ),
        fields=fields,
        targets=targets,
    )


def entries(cfg: Settings, catalog: Catalog):
    validate(cfg, catalog)
    projects = catalog.projects
    cfg = cfg.board_config()
    dc = cfg.jira_auth_mode == "bearer"
    example = cfg.mode == "fixture" and not cfg.jira_url
    git_example = cfg.mode == "fixture" and not cfg.gitlab_url
    jira_fields = [
        ref("JIRA_BOARD", True, "按已配置的项目成员查询", "true")
        if cfg._board_site
        else ref("MODE", cfg.mode == "jira", "启用 Jira 工作台或手动 Jira 接入", "jira"),
        ref(
            "JIRA_URL", host(cfg.jira_url), "Jira 实例的 HTTPS 根地址", JIRA_SITE if example else ""
        ),
        ref(
            "JIRA_AUTH_MODE",
            True,
            "Data Center 使用 bearer，Cloud 使用 basic",
            "bearer" if example else cfg.jira_auth_mode,
        ),
        ref("JIRA_TOKEN", cfg.jira_token, "个人访问令牌" if dc else "Jira API Token"),
        ref("JIRA_PEOPLE", cfg.jira_people, "账号和显示名的 JSON 映射", "{}"),
        ref("JIRA_KINDS", cfg.jira_kinds, "类型 ID 和显示名的 JSON 映射", "{}"),
    ]
    if cfg._board_site:
        jira_fields = [
            f for f in jira_fields if f.key not in {"SEAL_JIRA_PEOPLE", "SEAL_JIRA_KINDS"}
        ]
    if not dc:
        jira_fields.append(ref("JIRA_ACCOUNT", cfg.jira_account, "Jira Cloud 登录邮箱"))
    if not cfg.personal and (dc or cfg.allowed_jira_projects or example):
        jira_fields.append(
            ref(
                "ALLOWED_JIRA_PROJECTS",
                any(board_allowed(cfg, p.key) for p in projects),
                "允许访问的项目键",
                '["FEL2WD"]',
            )
        )
    jira = Connection(
        id="jira",
        name="Jira",
        host=host(cfg.jira_url),
        description=(("Data Center" if dc else "Cloud") if cfg.jira_url else "Cloud / Data Center")
        + " · 读写权限由 Jira 决定",
        action="使用当前 Jira 账号核对项目浏览权限，不读取事项正文。",
        fields=jira_fields,
        targets=[
            Target(
                name=p.key,
                label=f"{p.name} · {p.key}",
                blocked="" if board_allowed(cfg, p.key) else "项目未获 Jira 只读授权",
            )
            for p in projects
        ],
    )
    repos = list(dict.fromkeys(r for p in projects for r in [*p.code_repos, p.docs_repo] if r))
    gitlab = Connection(
        id="gitlab",
        name="GitLab",
        host=host(cfg.gitlab_url),
        description=f"{len(repos)} 个仓库 · 读写权限由 GitLab 决定",
        action="只读取所选仓库的项目信息，核对仓库路径。不读取代码，不验证写权限。",
        fields=[
            ref(
                "GITLAB_URL",
                cfg.gitlab_url,
                "GitLab 实例的 HTTPS 根地址",
                GITLAB_SITE if git_example else "",
            ),
            ref("GITLAB_TOKEN", cfg.gitlab_token, "读取使用 read_api，创建工作项通常需要 api 范围"),
            *(
                []
                if cfg.personal
                else [
                    ref(
                        "ALLOWED_GITLAB_PROJECTS",
                        cfg.allowed_gitlab_projects,
                        "允许访问的仓库路径 JSON 数组",
                        json.dumps([CODE_REPO, CHILD_REPO, DOCS_REPO], separators=(",", ":"))
                        if git_example
                        else "[]",
                    ),
                ]
            ),
        ],
        targets=[
            Target(
                name=path,
                blocked=(
                    ""
                    if cfg.personal or path in cfg.allowed_gitlab_projects
                    else "仓库未列入服务端白名单"
                ),
            )
            for path in repos
        ]
        or [Target(name="未关联仓库", blocked="请先在项目管理中添加仓库")],
    )
    feishu = Connection(
        id="feishu",
        name="飞书",
        host=host(APP_URL),
        description="自建应用 · 身份验证",
        action="向飞书申请一次租户访问令牌，验证后丢弃。不读取聊天记录，不发送消息。",
        fields=[
            ref("FEISHU_APP_ID", cfg.feishu_app_id, "自建应用 App ID"),
            ref("FEISHU_APP_SECRET", cfg.feishu_app_secret, "自建应用 App Secret"),
        ],
        workflow_fields=[
            ref("FEISHU_SEND_ENABLED", cfg.feishu_send_enabled, "真实通知开关，默认关闭", "false"),
            ref("FEISHU_CHAT_NAME", cfg.feishu_chat_name.strip(), "接收群显示名称"),
            ref("FEISHU_CHAT_ID", cfg.feishu_chat_id, "唯一目标群的 chat_id"),
            ref(
                "ALLOWED_FEISHU_CHATS",
                cfg.feishu_chat_id and cfg.feishu_chat_id in cfg.allowed_feishu_chats,
                "允许发送的群 ID 列表，需包含目标群",
                "[]",
            ),
            ref(
                "ALLOWED_JIRA_PROJECTS",
                cfg.project in cfg.allowed_jira_projects,
                "发送前核对 Jira 所需的现场项目白名单",
                '["FEL2WD"]',
            ),
        ],
        targets=[Target(name="租户应用")],
    )
    result = [jira, gitlab, feishu, *[model_entry(cfg, catalog, s) for s in MODEL_SERVICES]]
    for service in result:
        service.paused = service.id in catalog.paused_connections
        service.fields.append(
            ref(
                "ACCESS_KEY",
                len(cfg.access_key.get_secret_value()) >= 16,
                "工作台独立访问口令，至少 16 位",
            )
        )
    return result


def request(cfg, client, svc, target):
    if svc == "jira":
        dc = cfg.jira_auth_mode == "bearer"
        token = cfg.jira_token.get_secret_value()
        return client.get(
            cfg.jira_url.rstrip("/") + ("/rest/api/2" if dc else "/rest/api/3") + "/mypermissions",
            params={"projectKey": target, "permissions": "BROWSE_PROJECTS"},
            headers={"Authorization": "Bearer " + token} if dc else {},
            auth=None if dc else (cfg.jira_account, token),
        )
    if svc == "gitlab":
        return client.get(
            cfg.gitlab_url.rstrip("/") + "/api/v4/projects/" + quote(target, safe=""),
            headers={"PRIVATE-TOKEN": cfg.gitlab_token.get_secret_value()},
        )
    if svc == "feishu":
        return client.post(
            APP_URL,
            json={
                "app_id": cfg.feishu_app_id.get_secret_value(),
                "app_secret": cfg.feishu_app_secret.get_secret_value(),
            },
        )
    if svc == "gemini":
        return client.get(
            f"{gemini.MODELS}/{gemini.model_id(target)}", headers=gemini.headers(cfg.gemini_key)
        )
    key = {"DSH": cfg.dsh_key, "kimi": cfg.kimi_key, "openai_gpt": cfg.openai_key}[svc]
    return client.get(
        model_url(cfg, svc), headers={"Authorization": "Bearer " + key.get_secret_value()}
    )


def interpret(response, svc, target, catalog):
    status = response.status_code
    if status in (401, 403) or (svc == "gemini" and status == 400):
        return "DENIED", "访问被拒绝，请核对凭据与读取权限"
    if status == 404 and svc == "gitlab":
        return (
            "UNCONFIRMED",
            "未找到可读项目。请核对权限与路径，确认所选的是具体代码或文档项目，群组路径不能作为仓库。",
        )
    if status == 404:
        return "UNCONFIRMED", "资源不可见或接口不支持，请核对地址与范围"
    if status == 429:
        return "UNAVAILABLE", "服务限流，请稍后手动检测"
    if 300 <= status < 400:
        return "UNCONFIRMED", "服务返回重定向，已停止。请配置最终地址"
    if status != 200:
        return "UNAVAILABLE", "服务未正常响应，请检查地址和服务状态"
    data = response.json()
    if not isinstance(data, dict):
        return "UNCONFIRMED", "响应格式无法核验"
    if svc == "jira":
        permitted = data["permissions"]["BROWSE_PROJECTS"]["havePermission"]
        if permitted is True:
            return "VERIFIED", "可浏览所选 Jira 项目"
        if permitted is False:
            return "DENIED", "当前账号没有项目浏览权限"
    elif svc == "gitlab":
        if (
            data.get("path_with_namespace") == target
            and type(data.get("id")) is int
            and data["id"] > 0
        ):
            return "VERIFIED", "仓库路径一致，可读取项目信息"
    elif svc == "feishu":
        code = data.get("code")
        if type(code) is int and code != 0:
            return "DENIED", "飞书未签发令牌，请核对自建应用和凭据"
        token = data.get("tenant_access_token")
        if (
            type(code) is int
            and code == 0
            and isinstance(token, str)
            and token.strip()
            and type(data.get("expire")) is int
            and data["expire"] > 0
        ):
            return "VERIFIED", "应用身份已通过验证，未测试消息权限"
    else:
        profile = next(p for p in catalog.profiles if p.id == target and p.provider == svc)
        if svc == "gemini":
            if gemini.supported_id(data) == profile.model:
                return "VERIFIED", "指定 Gemini 模型支持 generateContent，未进行推理"
            return "UNCONFIRMED", "请核对模型 ID 及文本生成能力"
        if isinstance(data.get("data"), list):
            if any(
                isinstance(row, dict) and row.get("id") == profile.model for row in data["data"]
            ):
                return "VERIFIED", "指定模型在目录中可见，未进行推理"
            return "UNCONFIRMED", "当前目录未列出该 ID，无法确认模型可用性"
    return "UNCONFIRMED", "响应内容与预期不符，请核对接口版本和目标"


def probe(cfg, svc, target, catalog, transport):
    try:
        with httpx.Client(
            timeout=cfg.request_timeout_seconds,
            transport=transport,
            follow_redirects=False,
            trust_env=not model_url(cfg, svc).startswith("http://")
            if svc in MODEL_SERVICES
            else True,
            headers={"Accept": "application/json"},
        ) as client:
            remote = target
            if svc == "gemini":
                remote = next(
                    p.model for p in catalog.profiles if p.id == target and p.provider == svc
                )
            return interpret(request(cfg, client, svc, remote), svc, target, catalog)
    except httpx.TimeoutException:
        return "UNKNOWN", "连接超时，结果未知，未自动重试"
    except (httpx.HTTPError, httpx.InvalidURL):
        return "UNAVAILABLE", "连接失败，请检查网络、证书与服务地址"
    except (ValueError, KeyError, TypeError, IndexError, RecursionError):
        return "UNCONFIRMED", "无法确认服务响应，请检查凭据格式和接口版本"


def record(row):
    status, message = row.status, row.message
    if status == "RUNNING" and time.time() - row.created > 150:
        status, message = "UNKNOWN", "检测中断，结果未知，未自动重试"
    return CheckResult(
        id=row.id,
        service=row.service,
        target=row.target,
        snapshot=row.snapshot,
        created=utc(row.created),
        status=status,
        message=message,
        duration_ms=row.duration_ms,
    )


class Connections:
    def __init__(self, directory: Directory, transport=None):
        self.directory = directory
        self.cfg = directory.cfg
        self.transport = transport
        # Never promote a success to a live status after a restart or credential change.
        self.instance = uid()

    def services(self, catalog):
        items = entries(self.cfg, catalog)
        for service in items:
            text = f"{self.instance}/{self.cfg.namespace}/{catalog.revision}/{service.id}"
            service.snapshot = hashlib.sha256(text.encode()).hexdigest()
        return items

    def overview(self):
        with self.directory.db.session() as s:
            catalog = self.directory.read(s)
            rows = s.scalars(
                select(ConnectionCheck)
                .where(ConnectionCheck.scope == self.cfg.namespace)
                .order_by(ConnectionCheck.created.desc())
                .limit(60)
            )
            return ConnectionOverview(
                revision=catalog.revision,
                services=self.services(catalog),
                history=[record(r) for r in rows],
            )

    def check(self, service: Service, body: CheckRequest, key: str):
        with self.directory.db.transaction() as s:
            self.directory.lock(s)
            catalog = self.directory.read(s)
            item = next(c for c in self.services(catalog) if c.id == service)
            if not body.confirmed or item.snapshot != body.snapshot:
                raise Problem(409, "请刷新配置并重新确认检测范围")
            target = next((t for t in item.targets if t.name == body.target), None)
            if item.paused or not target or target.blocked or not all(f.ok for f in item.fields):
                raise Problem(403, "检测目标未授权或配置尚未完成")
            previous = s.scalar(
                select(ConnectionCheck).where(
                    ConnectionCheck.scope == self.cfg.namespace, ConnectionCheck.key == key
                )
            )
            if previous:
                if (previous.snapshot, previous.target) != (item.snapshot, body.target):
                    raise Problem(409, "提交键已用于其他检测")
                return record(previous)
            active = s.scalar(
                select(ConnectionCheck.id).where(
                    ConnectionCheck.scope == self.cfg.namespace,
                    ConnectionCheck.service == service,
                    ConnectionCheck.status == "RUNNING",
                    ConnectionCheck.created > time.time() - 150,
                )
            )
            if active:
                raise Problem(409, "该服务正在检测，请稍后刷新")
            row = ConnectionCheck(
                scope=self.cfg.namespace,
                key=key,
                service=service,
                target=target.name,
                snapshot=item.snapshot,
                created=time.time(),
                status="RUNNING",
                message="正在检测",
            )
            s.add(row)
            s.flush()
            rid = row.id
        start = time.perf_counter()
        status, message = probe(
            self.cfg.board_config() if service == "jira" else self.cfg,
            service,
            target.name,
            catalog,
            self.transport,
        )
        elapsed = round(1000 * (time.perf_counter() - start))
        with self.directory.db.transaction() as s:
            row = s.get(ConnectionCheck, rid)
            row.status = status
            row.message = message
            row.duration_ms = elapsed
            return record(row)
