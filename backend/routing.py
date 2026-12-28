"""The simulator and the question handler use exactly the same ordered policy."""

import re

from pydantic import Field

from .assistant import ModelGateway, answer
from .contracts import Answer, Closed, Problem, Question
from .preferences import (
    LIVE,
    LOCKED,
    TASKS,
    Catalog,
    Directory,
    Profile,
    Project,
    connected,
    providers,
    validate,
)
from .settings import Settings


class Simulation(Closed):
    catalog: Catalog
    project: str
    task: str
    unavailable: list[str] = Field(default_factory=list)
    assume_connected: bool = False


class Candidate(Closed):
    id: str
    name: str
    reason: str
    ready: bool


class Decision(Closed):
    task: str
    label: str
    source: str
    revision: int
    candidates: list[Candidate]
    selected: str | None
    live: bool
    external: list[str]


def task_for(text):
    # Keep explicit code work out of general-purpose question providers.
    if re.search(
        r"代码(?:修改|变更)|(?:改写|修改|编写|重构|生成|帮我改).{0,6}代码|(?:edit|write|change) (?:the )?code",
        text,
        re.IGNORECASE,
    ):
        return "code.edit"
    if re.search(
        r"(?:MR|代码|合并请求).{0,8}(?:review|评审|审查|审核)|(?:review|评审|审查|审核).{0,8}(?:MR|代码|合并请求)|code review|```",
        text,
        re.IGNORECASE,
    ):
        return "mr.review"
    if re.search("高优|紧急|最重要|优先处理", text):
        return "jira.urgent"
    if re.search("缺陷|bug", text, re.IGNORECASE):
        return "jira.bug"
    if re.search("进展|进度|待办|待处理|进行中|已完成", text):
        return "jira.progress"
    return "jira.ask"


def unavailable(
    cfg: Settings, catalog: Catalog, project: Project | None, m: Profile, *, assume_connected=False
):
    if m.provider in catalog.paused_connections:
        return "服务已在连接管理中心暂停"
    if not m.enabled:
        return "已停用"
    if project and not project.allow_remote:
        return "该项目仅允许本地分析"
    if assume_connected:
        return ""
    if not cfg.model_enabled:
        return "服务端未开启外部模型"
    if not connected(cfg)[m.provider]:
        return "缺少服务端凭据或地址"
    if not m.model or m.model not in providers(cfg)[m.provider]:
        return "模型 ID 未获服务端授权"
    return ""


def decide(
    cfg: Settings,
    data: Catalog,
    key: str,
    task: str,
    manual="auto",
    down=(),
    *,
    assume_connected=False,
):
    validate(cfg, data)
    project = data.project(key)
    profiles = {m.id: m for m in data.profiles}
    if task not in TASKS and task not in LOCKED:
        raise Problem(422, "未登记的任务")
    if task in LOCKED:
        source = "固定规则"
        order = ["local"] if task == "jira.collect" else ["kimi_pro"]
    elif manual != "auto":
        if manual not in profiles and manual != "local":
            raise Problem(403, "禁止使用未登记的模型")
        source = "本次手动指定"
        order = [manual]
    else:
        rules = {(r.project, r.task): r.order for r in data.rules}
        source, order = "默认本地", ["local"]
        # Project overrides beat global rules, then prefer the more specific task.
        kinds = [task, "jira.ask"] if task.startswith("jira.") else [task]
        for scope in (key, "*"):
            found = next((k for k in kinds if (scope, k) in rules), None)
            if found:
                source = ("全局" if scope == "*" else project.name) + " · " + TASKS[found]
                order = rules[scope, found]
                break
    selected = None
    choices = []
    external = []
    terminal = False
    for index, mid in enumerate(order):
        if mid == "local":
            name = "确定性代码" if task == "jira.collect" else "本地分析"
            reason = ""
        elif mid == "kimi_pro":
            name = "kimi_pro"
            reason = "专用模型尚未接入，禁止替用"
        else:
            m = profiles[mid]
            name = m.name
            reason = unavailable(cfg, data, project, m, assume_connected=assume_connected)
            if not reason and mid in down:
                reason = "模拟服务故障"
        if terminal and not reason:
            reason = "本地分析已结束路由"
        ready = not reason
        if ready:
            if mid != "local":
                external.append(name + " (" + profiles[mid].model + ")")
            else:
                terminal = True
            reason = (
                ("选用首选模型" if not index else f"选用备用模型 {index}")
                if selected is None
                else ("发起前不可用时备用" if task == "issue.plan" else "临时故障时备用")
            )
            if task == "jira.collect":
                reason = "不调用模型"
            if selected is None:
                selected = mid
        choices.append(Candidate(id=mid, name=name, ready=ready, reason=reason))
    return Decision(
        task=task,
        label={**TASKS, **LOCKED}[task],
        source=source,
        revision=data.revision,
        candidates=choices,
        selected=selected,
        live=task in LIVE,
        external=external,
    )


def provider_config(cfg: Settings, m: Profile):
    field = {
        "openai_gpt": "openai_model",
        "DSH": "dsh_model",
        "kimi": "kimi_model",
        "gemini": "gemini_model",
    }[m.provider]
    return cfg.model_copy(update={field: m.model})


def routed_answer(
    directory: Directory, data: Catalog, ledger, rid: str, body: Question, transport=None
) -> Answer:
    cfg = directory.cfg
    plan = decide(cfg, data, ledger.cfg.project, task_for(body.question), body.model)
    if plan.task in {"code.edit", "mr.review"}:
        raise Problem(403, "代码评审与修改仅限 kimi_pro，当前尚未接入。问题未外发。")
    if not plan.selected:
        raise Problem(403, "没有可用的授权模型，请选择本地分析或检查路由设置")
    if plan.external and body.confirmed_revision != plan.revision:
        raise Problem(409, "请先确认本次会使用的外部模型，配置变更后需重新确认")
    profiles = {m.id: m for m in data.profiles}
    log = [plan.source]
    for item in plan.candidates:
        if not item.ready:
            log.append(item.name + " · " + item.reason)
            continue
        if not directory.matches(ledger.cfg, plan.revision):
            raise Problem(409, "配置已发生变化，请核对新的路由后重试")
        provider = "local"
        provider_cfg = cfg
        if item.id != "local":
            m = profiles[item.id]
            provider = m.provider
            provider_cfg = provider_config(cfg, m)
        try:
            result = answer(
                ledger,
                ModelGateway(provider_cfg, transport),
                rid,
                body.model_copy(update={"model": provider}),
            )
            if not directory.matches(ledger.cfg, plan.revision):
                raise Problem(409, "配置已发生变化，请刷新后重试")
            result.model = item.id
            result.revision = plan.revision
            result.route = [*log, item.name + " · 已选用"]
            return result
        except Problem as error:
            if error.status != 503:
                raise
            log.append(item.name + " · 服务临时不可用")
    raise Problem(503, "已用尽授权的备用模型，请稍后重试")
