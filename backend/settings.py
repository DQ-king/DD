import hashlib
import json
import re
from datetime import date
from typing import ClassVar, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from . import gemini
from .roster import Roster

PEOPLE = {"lin": "林夏", "chen": "陈远", "shen": "沈悦", "li": "李明哲", "su": "苏晓"}
KINDS = {"1": "缺陷", "2": "需求", "3": "任务"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SEAL_", env_file=".env", extra="ignore", hide_input_in_errors=True
    )

    database_url: str = "sqlite:///./.data/seal.db"
    mode: Literal["fixture", "jira"] = "fixture"
    timezone: str = "Europe/London"
    embedded_worker: bool = True
    seed: bool = True
    page_size: int = Field(50, ge=1, le=100)
    max_pages: int = Field(100, ge=1, le=500)
    project: Literal["FEL2WD"] = "FEL2WD"
    jira_url: str = ""
    jira_account: str = ""
    jira_auth_mode: Literal["basic", "bearer"] = "basic"
    allowed_jira_projects: list[str] = []
    request_timeout_seconds: int = Field(20, ge=2, le=30)
    jira_token: SecretStr = SecretStr("")
    personal: ClassVar[bool] = False
    jira_write_enabled: bool = False  # Managed ASGI deployments only.
    access_key: SecretStr = SecretStr("")
    jira_people: dict[str, str] = {}
    jira_kinds: dict[str, str] = {}
    gitlab_url: str = ""
    gitlab_token: SecretStr = SecretStr("")
    allowed_gitlab_projects: list[str] = []
    feishu_app_id: SecretStr = SecretStr("")
    feishu_app_secret: SecretStr = SecretStr("")
    feishu_send_enabled: bool = False
    feishu_chat_id: str = Field("", pattern=r"^(oc_[a-zA-Z0-9_-]{1,120})?$")
    feishu_chat_name: str = Field("", max_length=60)
    allowed_feishu_chats: list[str] = []
    operator: str = Field("林夏", min_length=1, max_length=60)
    allowed_hosts: list[str] = ["127.0.0.1", "localhost", "[::1]"]

    # These optional adapters only classify the user's question. Jira evidence
    # stays in the local rules engine. No credentials = no model traffic.
    model_enabled: bool = False
    gemini_key: SecretStr = SecretStr("")
    gemini_model: str = ""
    gemini_models: list[str] = Field(default_factory=list)
    openai_key: SecretStr = SecretStr("")
    openai_model: str = ""
    dsh_url: str = ""
    dsh_key: SecretStr = SecretStr("")
    dsh_model: str = ""
    openai_models: list[str] = []
    dsh_models: list[str] = []
    dsh_allow_loopback: bool = False
    kimi_url: str = "https://api.moonshot.cn/v1/chat/completions"
    kimi_key: SecretStr = SecretStr("")
    kimi_model: str = ""
    kimi_models: list[str] = []
    _any_jira_type: bool = False
    _board_site: str = ""
    _dashboard_keys: list[str] | None = None
    _team: bool = False
    _roster: Roster | None = None
    _roster_notice: str = ""
    _pilot_from: date | None = None
    _jira_zone: ZoneInfo | None = None
    _fixture_people: dict[str, str] | None = None

    @model_validator(mode="after")
    def validate_setup(self):
        ZoneInfo(self.timezone)
        if self.gemini_model:
            self.gemini_model = gemini.model_id(self.gemini_model)
        self.gemini_models = [gemini.model_id(name) for name in self.gemini_models]
        if self.gitlab_url:
            url = urlsplit(self.gitlab_url)
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username is not None
                or url.password is not None
                or url.query
                or url.fragment
                or url.path not in ("", "/")
                or "\\" in self.gitlab_url
            ):
                raise ValueError("GitLab 需指定 HTTPS 实例根地址")
        if self.mode == "jira":
            url = urlsplit(self.jira_url)
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username is not None
                or url.password is not None
                or "\\" in self.jira_url
                or url.query
                or url.fragment
                or url.path not in ("", "/")
            ):
                raise ValueError("Jira 需指定 HTTPS 实例根地址")
            if (
                (self.jira_auth_mode == "bearer" or self.allowed_jira_projects)
                and not self.personal
                and self.project not in self.allowed_jira_projects
            ):
                raise ValueError("现场项目不在 Jira 查询白名单")
            if (
                (self.jira_auth_mode == "basic" and not self.jira_account)
                or not self.jira_token
                or len(self.access_key.get_secret_value()) < 16
            ):
                raise ValueError("实时读取需要独立访问口令与 Jira 凭据")
            if not self.jira_people or not self.jira_kinds:
                raise ValueError("缺少用户或类型白名单")
            for labels in (self.jira_people.values(), self.jira_kinds.values()):
                if any(not name.strip() for name in labels) or len(set(labels)) != len(labels):
                    raise ValueError("请给白名单中的人员和类型配置非空、可区分的名称")
            if any(not re.fullmatch(r"[a-zA-Z0-9:@._-]{1,150}", key) for key in self.jira_people):
                raise ValueError("负责人必须使用稳定账号标识")
            if any(not re.fullmatch(r"[0-9]+", key) for key in self.jira_kinds):
                raise ValueError("类型必须使用 Jira ID")
        for provider, url in [("DSH", self.dsh_url), ("Kimi", self.kimi_url)]:
            if not self.model_enabled or not url:
                continue
            target = urlsplit(url)
            loopback = (
                provider == "DSH"
                and self.dsh_allow_loopback
                and target.scheme == "http"
                and target.hostname in ("127.0.0.1", "::1")
                and target.port is not None
            )
            if (
                (target.scheme != "https" and not loopback)
                or not target.hostname
                or target.username is not None
                or target.password is not None
                or target.query
                or target.fragment
                or "\\" in url
            ):
                raise ValueError("模型地址需使用 HTTPS。本机 DSH 需单独启用回环访问")
        return self

    @property
    def jira_home(self):
        return self.mode == "jira" or bool(self._board_site)

    @property
    def uses_fms(self):
        return self._team or bool(self._board_site)

    def board_config(self):
        # Keep the existing catalog owner separate from project-specific Jira ledgers.
        if self._board_site:
            return self.model_copy(
                update={"jira_url": self._board_site, "jira_auth_mode": "bearer"}
            )
        return self

    @property
    def people(self):
        return (
            (self._fixture_people if self._fixture_people is not None else PEOPLE)
            if self.mode == "fixture"
            else self.jira_people
        )

    @property
    def kinds(self):
        return KINDS if self.mode == "fixture" else self.jira_kinds

    @property
    def tz(self):
        return ZoneInfo(self.timezone)

    @property
    def namespace(self):
        # Deliberately isolate the entire history after a permission change.
        policy = [
            self.mode,
            self.jira_url,
            self.jira_account,
            self.operator,
            self.project,
            self.people,
            self.kinds,
            self.timezone,
        ]
        if self.mode == "jira" and self.jira_auth_mode == "bearer":
            policy.extend(["data-center", sorted(self.allowed_jira_projects)])
        if self._board_site and self.mode == "jira":
            # Local PAT mode has no discovered Jira account. Changing the token isolates snapshots.
            policy.append(hashlib.sha256(self.jira_token.get_secret_value().encode()).hexdigest())
        if self._team:
            policy.append("uk-pof-team")
        return hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()
