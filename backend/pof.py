"""Single-owner, read-only British POF acceptance run. No environment fallbacks."""

import hashlib
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import SecretStr
from sqlalchemy import select

from .business import verify_jira
from .connections import interpret
from .contracts import Fact, PilotReport, Problem, Query, RunRequest
from .database import Case, IssueFlow, uid
from .flows import FlowStart, Workflows
from .ledger import Ledger
from .preferences import Directory, scoped
from .roster import CHILD_REPO, CODE_REPO, DOCS_REPO, GITLAB_SITE, JIRA_SITE, PROJECT, load_roster
from .settings import Settings
from .sources import JiraCloudSource
from .worker import Worker

SITE = JIRA_SITE
FIRST_DAY = date(2026, 12, 10)
ISSUE_TYPES = {"bug", "defect", "缺陷", "需求", "task", "任务", "requirement", "requirement import"}


class PilotSettings(Settings):
    """Keep the acceptance process isolated from other deployments and integrations."""

    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, **kwargs):
        return (init_settings,)


def _metadata(client, path):
    response = client.get(SITE + "/rest/api/2/" + path)
    if response.status_code in (401, 403):
        raise Problem(403, "Jira 拒绝访问，请核对令牌和项目权限。")
    if response.status_code != 200:
        raise Problem(502, "Jira 元数据请求未成功，请检查企业网络与 Jira 地址。")
    data = response.json()
    if not isinstance(data, dict) or data.get("errorMessages"):
        raise Problem(502, "无法核对 Jira 返回的元数据。")
    return data


def discover(token: SecretStr, access: SecretStr, database_url: str, types=(), transport=None):
    if (
        not token
        or len(access.get_secret_value()) < 16
        or token == access
        or not access.get_secret_value().isascii()
        or not access.get_secret_value().isprintable()
    ):
        raise Problem(422, "请使用 Jira 令牌及另一组至少 16 位可打印 ASCII 字符的工作台口令。")
    try:
        with httpx.Client(
            transport=transport,
            follow_redirects=False,
            timeout=20,
            headers={
                "Authorization": "Bearer " + token.get_secret_value(),
                "Accept": "application/json",
            },
        ) as client:
            me = _metadata(client, "myself")
            if me.get("active") is not True or not me.get("name"):
                raise Problem(403, "无法确认当前 Jira Data Center 账号。")
            access_response = client.get(
                SITE + "/rest/api/2/mypermissions",
                params={"projectKey": PROJECT, "permissions": "BROWSE_PROJECTS"},
            )
            status, message = interpret(access_response, "jira", PROJECT, None)
            if status != "VERIFIED":
                raise Problem(403, message)
            project = _metadata(client, "project/" + PROJECT)
        if project.get("key") != PROJECT:
            raise Problem(403, "项目与 FEL2WD 不一致，已停止。")
        kinds = {}
        for kind in project["issueTypes"]:
            if kind.get("subtask") is not False:
                continue
            ident, name = str(kind["id"]), kind["name"].strip()
            if ident in types if types else name.casefold() in ISSUE_TYPES:
                kinds[ident] = name
        if not kinds or (types and set(kinds) != set(types)):
            raise Problem(
                422, "没有匹配到全部指定类型，请核对 FEL2WD 的非子任务类型 ID 后用 --types 指定。"
            )
        user = me["name"]
        display = me.get("displayName") or user
        cfg = PilotSettings(
            mode="jira",
            seed=False,
            operator=display,
            project=PROJECT,
            database_url=database_url,
            jira_account=user,
            jira_url=SITE,
            jira_auth_mode="bearer",
            jira_token=token,
            access_key=access,
            allowed_jira_projects=[PROJECT],
            jira_people={user: display},
            jira_kinds=kinds,
            timezone="Europe/London",
        )
        cfg._pilot_from = FIRST_DAY
        if me.get("timeZone"):
            try:
                cfg._jira_zone = ZoneInfo(me["timeZone"])
            except ZoneInfoNotFoundError:
                pass  # Retain the regular enlarged JQL window plus exact local filtering.
        return cfg
    except httpx.HTTPError:
        raise Problem(503, "未连接到 Jira，请检查域名访问权限、企业网络、代理和证书。") from None
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
        raise Problem(502, "无法核验 Jira 账号、项目或类型，已停止。") from None


def collect(book, worker, query):
    job = book.command(
        "start",
        uid(),
        RunRequest(task="jira.collect", scope="uk_pof", mode="read_only", input=query),
    )
    for _ in range(book.cfg.max_pages):
        if not worker.tick(job.run_id):
            break
        job = book.snapshot(job.run_id)
        if job.complete:
            break
    if not job.complete:
        raise Problem(409, "采集未完成，无法验收。" + " ".join(job.missing))
    offset = 0
    rows = {}
    while True:
        page = book.items(job.run_id, offset)
        for item in page.items:
            rows[item.case_id] = item
        if page.next_cursor is None:
            break
        offset = page.next_cursor
    if job.counts.distinct != len(rows) or len({v.key for v in rows.values()}) != len(rows):
        raise Problem(409, "事项标识或台账计数不一致，未生成草稿。")
    return job, rows


def fact(item):
    return Fact.model_validate(item.model_dump())


def prepare_draft(directory, scope, item):
    # Changes to the selected facts warrant a new draft, not a new draft per application start.
    fingerprint = hashlib.sha256(
        json.dumps([item.case_id, fact(item).model_dump(mode="json")], sort_keys=True).encode()
    ).hexdigest()
    token = "pof-" + fingerprint
    with directory.db.session() as s:
        existing = s.scalar(
            select(IssueFlow).where(IssueFlow.scope == scope.namespace, IssueFlow.token == token)
        )
        if existing:
            return existing.id
    flow, remote = Workflows(directory).start(
        scope,
        FlowStart(
            evidence=item.evidence_ref,
            mode="assist",
            goal="follow",
            model="local",
            revision=directory.read().revision,
        ),
        token,
    )
    if remote or flow.state != "REVIEW":
        raise Problem(409, "本地草稿状态异常。")
    return flow.id


def accept(cfg: PilotSettings, db, transport=None):
    directory = Directory(cfg, db)
    project = directory.read().project(PROJECT)
    scope = scoped(cfg, project)
    if (
        not scope._pilot_from
        or scope.mode != "jira"
        or scope.jira_url != SITE
        or scope.project != PROJECT
    ):
        raise Problem(403, "试点仅允许英国 POF 真实只读模式。")
    today = datetime.now(scope.tz).date()
    if today < FIRST_DAY:
        raise Problem(422, "未到英国 POF 采集起始日。")
    query = Query(start=max(FIRST_DAY, today - timedelta(days=365)), through=today)
    book = Ledger(db, scope, directory.guard_query)
    worker = Worker(book, JiraCloudSource(scope, transport))
    first, one = collect(book, worker, query)
    second, two = collect(book, worker, query)
    if (
        second.counts.first_seen
        or one.keys() != two.keys()
        or any(fact(one[k]) != fact(two[k]) for k in one)
    ):
        raise Problem(409, "两次查询期间事项有变化，请稍后重新核对。未生成草稿。")
    report = PilotReport(
        run=second.run_id,
        initial=first.run_id,
        count=len(two),
        start=query.start,
        through=query.through,
    )
    if not two:
        return report
    # Prefer an open high-priority issue, then the newest open issue.
    chosen = max(
        two.values(), key=lambda i: (i.category != "done", i.rank == "high", i.created_at, i.key)
    )
    with db.session() as s:
        directory.guard_query(s, scope)
        external_id = s.get(Case, chosen.case_id).external_id
    try:
        with httpx.Client(transport=transport, follow_redirects=False, timeout=20) as client:
            verify_jira(client, scope, chosen, external_id)
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise Problem(502, "单条事项回读失败，未生成草稿。") from None
    report.sample = chosen.key
    if chosen.category != "done":
        report.flow = prepare_draft(directory, scope, chosen)
    return report


def configure_team(cfg, db, *, gitlab=None, app_id=None, app_secret=None, transport=None):
    """Explicit opt-in, same Jira owner. Preload the group without replacing any saved selection."""
    if bool(app_id) != bool(app_secret):
        raise Problem(422, "请同时设置飞书应用 ID 和密钥，或同时留空。")
    cfg._team = True
    cfg.allowed_jira_projects = [PROJECT, "FMS"]
    cfg.gitlab_url = GITLAB_SITE
    cfg.allowed_gitlab_projects = [CODE_REPO, CHILD_REPO, DOCS_REPO]
    cfg.gitlab_token = gitlab or SecretStr("")
    cfg.feishu_app_id = app_id or SecretStr("")
    cfg.feishu_app_secret = app_secret or SecretStr("")
    cfg.feishu_send_enabled = False
    catalog = Directory(cfg, db).read()
    if "jira" in catalog.paused_connections:
        cfg._roster_notice = "Jira 已暂停，请先恢复连接。"
        return
    try:
        cfg._roster = load_roster(cfg, transport)
    except Problem as exc:
        cfg._roster_notice = exc.message
