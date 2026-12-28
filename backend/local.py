"""Loopback-only application setup. The same .env is used at boot and on Apply."""

import io
import json
import os
import re
import secrets
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from dotenv.parser import parse_stream
from fastapi import BackgroundTasks, Request
from pydantic import Field, ValidationError
from pydantic_settings import SettingsError

from . import gemini
from .connections import model_url, request
from .contracts import Closed, Problem
from .pof import discover
from .preferences import Directory, Provider
from .roster import CHILD_REPO, CODE_REPO, DOCS_REPO, GITLAB_SITE, JIRA_SITE, PROJECT, load_roster
from .settings import Settings

REPOSITORIES = [CODE_REPO, CHILD_REPO, DOCS_REPO]
SECRET_FIELDS = {
    "access_key",
    "jira_token",
    "gitlab_token",
    "feishu_app_id",
    "feishu_app_secret",
    "openai_key",
    "gemini_key",
    "kimi_key",
    "dsh_key",
}
PROVIDER_FIELDS = {
    f"{provider}_{suffix}"
    for provider in ("openai", "kimi", "dsh", "gemini")
    for suffix in ("model", "models")
}
PUBLIC_FIELDS = PROVIDER_FIELDS | {
    "model_enabled",
    "kimi_url",
    "dsh_url",
    "dsh_allow_loopback",
    "jira_board",
    "jira_write_enabled",
    "pof_team",
    "pof_verify",
    "pof_types",
    "gitlab_url",
    "allowed_jira_projects",
    "allowed_gitlab_projects",
    "feishu_send_enabled",
    "feishu_chat_name",
    "feishu_chat_id",
    "allowed_feishu_chats",
}
LIST_FIELDS = {
    "pof_types",
    "allowed_jira_projects",
    "allowed_gitlab_projects",
    "allowed_feishu_chats",
    "openai_models",
    "gemini_models",
    "kimi_models",
    "dsh_models",
}
BOOL_FIELDS = {
    "jira_board",
    "jira_write_enabled",
    "pof_team",
    "pof_verify",
    "model_enabled",
    "dsh_allow_loopback",
    "feishu_send_enabled",
}
MODEL_ID = re.compile(r"[A-Za-z0-9_./:-]{1,150}")


class LocalSettings(Settings):
    port: int = Field(3000, ge=1, le=65535)
    jira_board: bool = False
    pof_team: bool = False
    pof_verify: bool = False
    pof_types: list[str] = Field(default_factory=list)

    def model_post_init(self, context):
        # An explicitly empty list must remain a denial, including after a restart.
        if self.pof_team and "gitlab_url" not in self.model_fields_set:
            self.gitlab_url = GITLAB_SITE
        if (
            self.pof_team
            and self.gitlab_url == GITLAB_SITE
            and "allowed_gitlab_projects" not in self.model_fields_set
        ):
            self.allowed_gitlab_projects = list(REPOSITORIES)


class LocalView(Closed):
    revision: str
    values: dict[str, str | list[str] | bool]
    saved: list[str]
    locked: list[str]
    jira_site: str
    jira_limited: bool
    managed_jira: bool
    notice: str


class LocalEdit(Closed):
    revision: str = Field(max_length=64)
    changes: dict[str, str | list[str] | bool] = Field(max_length=40)
    clear: list[str] = Field(default_factory=list, max_length=10)


def prepare(base: LocalSettings, transport=None):
    """Discover the real Jira identity before using its existing team ledger."""
    if not base.pof_team:
        if not base.jira_board or base.mode == "jira":
            return base
        if (
            not base.jira_token
            or len(base.access_key.get_secret_value()) < 16
            or base.jira_token == base.access_key
        ):
            raise Problem(422, "请先设置工作台口令和独立的 Jira PAT。")
        if base.jira_url and base.jira_url.rstrip("/") != JIRA_SITE:
            raise Problem(422, "自定义 Jira 实例请使用 .env 的 SEAL_MODE=jira 配置。")
        cfg = base.model_copy()
        cfg._board_site = JIRA_SITE
        cfg._dashboard_keys = (
            base.allowed_jira_projects if "allowed_jira_projects" in base.model_fields_set else None
        )
        return cfg
    if base.jira_url and base.jira_url.rstrip("/") != JIRA_SITE:
        raise Problem(422, "团队接入仅支持英国 POF 的 Jira 地址，请检查 SEAL_JIRA_URL。")
    database_url = (
        base.database_url
        if "database_url" in base.model_fields_set
        else "sqlite:///./.data/uk-pof.db"
    )
    pilot = discover(base.jira_token, base.access_key, database_url, base.pof_types, transport)
    # Use the discovered identity, but preserve all the configured integrations and runtime limits.
    fields = (
        "mode",
        "seed",
        "operator",
        "database_url",
        "jira_account",
        "jira_url",
        "jira_auth_mode",
        "jira_people",
        "jira_kinds",
        "timezone",
    )
    cfg = base.model_copy(update={field: getattr(pilot, field) for field in fields})
    cfg._pilot_from = pilot._pilot_from
    cfg._jira_zone = pilot._jira_zone
    cfg._team = True
    cfg.allowed_jira_projects = [PROJECT, "FMS"]
    # Keep the legacy catalog owner stable. Each project gets a separate read scope.
    cfg._dashboard_keys = (
        base.allowed_jira_projects if "allowed_jira_projects" in base.model_fields_set else None
    )
    return cfg


def preload(cfg, db, transport=None):
    if (
        not cfg.uses_fms
        or cfg._dashboard_keys == []
        or "jira" in Directory(cfg, db).read().paused_connections
    ):
        return
    try:
        cfg._roster = load_roster(cfg, transport)
    except Problem as exc:
        cfg._roster_notice = exc.message


def display_url(value):
    try:
        parsed = urlsplit(value)
        if (
            parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            return ""
        return value
    except ValueError:
        return ""


def env_name(field):
    return "SEAL_" + field.upper()


def merged_text(original, changes):
    """Keep unrelated entries, comments and multiline strings intact."""
    names = {env_name(k) for k in changes}
    kept = []
    for binding in parse_stream(io.StringIO(original)):
        if binding.error:
            raise Problem(422, f".env 第 {binding.original.line} 行格式异常，请先修正。")
        if not binding.key or binding.key.upper() not in names:
            kept.append(binding.original.string)
    prefix = "".join(kept)
    lines = []
    for key, value in changes.items():
        raw = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        if (raw and not raw.isprintable()) or "${" in raw or len(raw) > 16384:
            raise Problem(422, f"{env_name(key)} 需要单行文本，请检查特殊字符和长度。")
        escaped = raw.replace("\\", "\\\\").replace("'", "\\'")
        lines.append(f"{env_name(key)}='{escaped}'\n")
    return prefix + ("\n" if prefix and not prefix.endswith("\n") else "") + "".join(lines)


def validate_edit(old, current, changes):
    password = current.access_key.get_secret_value()
    if len(password) < 16 or not password.isascii() or not password.isprintable():
        raise Problem(422, "请设置至少 16 位可打印英文、数字或符号组成的工作台口令。")
    if any(current.access_key == getattr(current, k) for k in SECRET_FIELDS - {"access_key"}):
        raise Problem(422, "工作台口令需与服务凭据分开设置。")
    for name in ("gitlab", "dsh", "kimi"):
        url = getattr(current, name + "_url").rstrip("/")
        key = "gitlab_token" if name == "gitlab" else name + "_key"
        if (
            url != getattr(old, name + "_url").rstrip("/")
            and getattr(old, key)
            and getattr(current, key) == getattr(old, key)
        ):
            raise Problem(422, "修改服务地址时，请同时更换或移除原有凭据。")
    if "allowed_jira_projects" in changes and any(
        not re.fullmatch("[A-Z][A-Z0-9_]{1,23}", k) for k in current.allowed_jira_projects
    ):
        raise Problem(422, "请逐行填写 Jira 项目键，使用大写字母、数字和下划线。")
    for field in PROVIDER_FIELDS & changes.keys():
        ids = changes[field]
        if isinstance(ids, str):
            ids = [ids] if ids else []
        if any(not MODEL_ID.fullmatch(value) for value in ids):
            raise Problem(422, "模型 ID 仅支持英文、数字及 _ . / : -，最长 150 位。")
    for service in ("DSH", "kimi"):
        if (
            service.lower() + "_url" in changes
            and getattr(current, service.lower() + "_url")
            and not model_url(current, service)
        ):
            raise Problem(422, f"{service} 地址应以 /v1 或 /v1/chat/completions 结尾。")
    if "pof_types" in changes and any(not re.fullmatch(r"[0-9]+", k) for k in current.pof_types):
        raise Problem(422, "Jira 类型 ID 需要填写数字。")
    if (
        any("feishu" in k for k in changes)
        and current.feishu_send_enabled
        and not (
            current.feishu_app_id
            and current.feishu_app_secret
            and current.feishu_chat_name.strip()
            and current.feishu_chat_id
            and current.feishu_chat_id in current.allowed_feishu_chats
        )
    ):
        raise Problem(422, "启用飞书发送前请填写应用凭据、目标群和对应的群白名单。")


class LocalConfig:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self.revision = secrets.token_hex(16)
        self.source = self.read_file()
        self.base = LocalSettings(_env_file=path, _env_file_encoding="utf-8-sig")
        self.notice = ""
        self.pending = None
        self.restart = None
        self.current = None
        self.reconnect = True

    def boot(self, transport=None):
        try:
            self.current = prepare(self.base, transport)
        except Problem as exc:
            self.notice = "Jira 暂时不可用。" + exc.message
            # Keep credentials and the global model switch available even without Jira.
            self.current = self.base.model_copy(
                update={
                    "mode": "fixture",
                    "seed": False,
                    "embedded_worker": False,
                    "feishu_send_enabled": False,
                }
            )
            # A failed real connection must never fall back to simulated work or sample users.
            self.current._board_site = JIRA_SITE
            self.current._dashboard_keys = []
        return self.current

    def read_file(self):
        return self.path.read_text(encoding="utf-8-sig") if self.path.exists() else ""

    def locked(self):
        env = {k.upper() for k in os.environ}
        fields = {f for f in SECRET_FIELDS | PUBLIC_FIELDS if env_name(f) in env}
        if self.base.mode == "jira" and not self.base.pof_team:
            fields.update(("pof_team", "pof_types", "pof_verify", "jira_board"))
        return fields

    def view(self):
        cfg = self.base
        public = {k: getattr(cfg, k) for k in PUBLIC_FIELDS}
        for field in ("kimi_url", "dsh_url"):
            public[field] = display_url(public[field])
        return LocalView(
            revision=self.revision,
            values=public,
            saved=sorted(k for k in SECRET_FIELDS if getattr(cfg, k)),
            locked=sorted(self.locked()),
            jira_site=display_url(cfg.jira_url) or JIRA_SITE,
            jira_limited="allowed_jira_projects" in cfg.model_fields_set,
            managed_jira=cfg.mode == "jira" and not cfg.pof_team,
            notice=self.notice,
        )

    def check_revision(self, revision):
        if self.pending or revision != self.revision or self.read_file() != self.source:
            raise Problem(409, "本机配置已变更，请刷新后重新打开。手动修改 .env 后请重启 Seal。")

    def patch(self, edit):
        changes = dict(edit.changes)
        for key in edit.clear:
            if key not in SECRET_FIELDS - {"access_key"} or key in changes:
                raise Problem(422, "请选择要清除的服务凭据。")
            changes[key] = ""
        for field, value in changes.items():
            if field not in PUBLIC_FIELDS | SECRET_FIELDS or field in self.locked():
                raise Problem(403, "该字段由启动环境管理。")
            expected = list if field in LIST_FIELDS else bool if field in BOOL_FIELDS else str
            if not isinstance(value, expected):
                raise Problem(422, "配置值格式错误。")
            if field in SECRET_FIELDS and field not in edit.clear and not value.strip():
                raise Problem(422, "保留已有凭据请留空，删除请使用清除按钮。")
        return changes

    def apply(self, edit, transport=None):
        with self.lock:
            self.check_revision(edit.revision)
            changes = self.patch(edit)
            if not changes and not self.notice:
                raise Problem(422, "请修改配置后保存。")
            content = merged_text(self.source, changes)
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=self.path.parent, prefix=".env.", delete=False
            ) as file:
                staged = Path(file.name)
                try:
                    file.write(content)
                    file.flush()
                    os.fsync(file.fileno())
                except OSError:
                    file.close()
                    staged.unlink(missing_ok=True)
                    raise
            try:
                try:
                    base = LocalSettings(_env_file=staged)
                    validate_edit(self.base, base, changes)
                    jira_changed = changes.keys() & {
                        "jira_token",
                        "allowed_jira_projects",
                        "jira_board",
                        "pof_team",
                        "pof_types",
                        "pof_verify",
                    }
                    # Only Jira edits or an explicit retry should depend on the corporate network.
                    reconnect = bool(jira_changed or not changes or self.current is None)
                    if (base.pof_team or base.jira_board) and not reconnect:
                        cfg = self.current.model_copy(update={k: getattr(base, k) for k in changes})
                        if base.pof_team and not cfg._team:
                            cfg.feishu_send_enabled = False
                    else:
                        cfg = prepare(base, transport)
                    if cfg.model_enabled != base.model_enabled or (
                        "model_enabled" in changes
                        and changes["model_enabled"] != base.model_enabled
                    ):
                        raise Problem(409, "SEAL_MODEL_ENABLED 与请求不一致，请检查启动环境。")
                except ValidationError as exc:
                    errors = exc.errors(include_input=False, include_url=False)
                    for err in errors:
                        if err["msg"].startswith("Value error, Gemini"):
                            raise Problem(
                                422,
                                "请填写以 gemini- 开头的模型 ID，或从保存后的 Google 服务获取模型。",
                            ) from None
                        if err["msg"].startswith("Value error, 模型地址"):
                            raise Problem(
                                422,
                                "模型地址需要 HTTPS。使用本机 DSH 请在 DSH 页勾选「允许本机 HTTP 服务」，并填写 127.0.0.1 或 [::1] 和端口。",
                            ) from None
                    field = errors[0]["loc"]
                    name = env_name(str(field[0])) if field else "连接地址或授权范围"
                    raise Problem(422, f"请核对 {name} 的配置。") from None
                except (ValueError, SettingsError):
                    raise Problem(
                        422, "配置不符合要求，请核对服务地址、授权范围和回环开关。"
                    ) from None
                self.check_revision(edit.revision)
                os.replace(staged, self.path)
                self.pending = (base, cfg, reconnect)
            finally:
                staged.unlink(missing_ok=True)

    def activate(self):
        self.base, cfg, self.reconnect = self.pending
        self.current = cfg
        self.source = self.read_file()
        self.revision = secrets.token_hex(16)
        if self.reconnect:
            self.notice = ""
        self.pending = None
        return cfg


def check_local(req: Request):
    if (
        not req.client
        or req.client.host not in {"127.0.0.1", "::1"}
        or req.url.hostname not in {"127.0.0.1", "localhost", "::1"}
        or req.method == "POST"
        and req.headers.get("origin") != f"{req.url.scheme}://{req.headers['host']}"
    ):
        raise Problem(403, "请在运行 Seal 的电脑上打开本机地址。")


def register_local(app, local, directory):
    @app.get("/api/v1/local")
    def read_local(req: Request) -> LocalView:
        check_local(req)
        if not local:
            raise Problem(404, "此部署由服务端配置。")
        return local.view()

    @app.post("/api/v1/local")
    def save_local(req: Request, body: LocalEdit, tasks: BackgroundTasks) -> dict[str, bool]:
        check_local(req)
        if not local or not local.restart:
            raise Problem(403, "本机配置未启用。")
        try:
            local.apply(body)
        except OSError:
            raise Problem(503, "无法写入本机 .env，请检查文件访问权限。") from None
        tasks.add_task(local.restart)
        return {"saved": True}

    @app.post("/api/v1/local/models/{service}")
    def list_models(req: Request, service: Provider) -> list[str]:
        check_local(req)
        cfg = directory.cfg
        if not local or not cfg.access_key or not cfg.model_enabled:
            raise Problem(403, "请先保存工作台口令并启用模型服务。")
        if service in directory.read().paused_connections:
            raise Problem(403, "请在连接管理中心恢复该供应商。")
        key = "openai" if service == "openai_gpt" else service.lower()
        url = model_url(cfg, service)
        if not url or not getattr(cfg, key + "_key"):
            raise Problem(422, "请先保存供应商地址和凭据。")
        try:
            with httpx.Client(
                timeout=cfg.request_timeout_seconds,
                follow_redirects=False,
                trust_env=not url.startswith("http://"),
            ) as client:
                if service == "gemini":
                    return gemini.list_models(client, cfg.gemini_key)
                response = request(cfg, client, service, "")
                response.raise_for_status()
                rows = response.json()["data"]
                ids = {row["id"] for row in rows if MODEL_ID.fullmatch(row["id"])}
                if not ids:
                    raise ValueError
                return sorted(ids)[:1000]
        except (httpx.HTTPError, httpx.InvalidURL, TypeError, ValueError, KeyError, RecursionError):
            raise Problem(
                502, "无法获取模型目录，请核对凭据和服务地址，或手动填写模型 ID。"
            ) from None
