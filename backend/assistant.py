"""A bounded read-only capability. Model output selects a filter, never an action."""

import re
from datetime import datetime
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict

from . import gemini
from .contracts import Answer, Problem, Question
from .ledger import Ledger
from .settings import Settings

TASKS = ("jira.collect", "jira.ask")
Intent = Literal["overview", "urgent", "todo", "doing", "done", "today", "bug", "unsupported"]
WRITE_REQUEST = re.compile("修改|合并|删除|分派|分配给|发给|更改|创建工单|关单")
ISSUE_KEY = re.compile(r"(?<![A-Z0-9_])[A-Z][A-Z0-9_]{1,23}-[0-9]{1,24}(?![A-Z0-9_])")


def question_key(project: str, question: str):
    keys = set(ISSUE_KEY.findall(question.upper()))
    if any(not key.startswith(project + "-") for key in keys):
        raise Problem(422, f"本次仅分析 {project} 的台账，请切换到对应项目后提问。")
    if len(keys) > 1:
        raise Problem(422, "每次只支持核对一个 Jira 编号，请分开提问。")
    return next(iter(keys), None)


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Intent


class ModelGateway:
    def __init__(self, cfg: Settings, transport=None):
        self.cfg = cfg
        self.transport = transport
        self.usage: tuple[int, int] | None = None

    def available(self):
        result = ["local"]
        c = self.cfg
        if c.model_enabled:
            if c.openai_key and c.openai_model:
                result.append("openai_gpt")
            if c.gemini_key and c.gemini_model:
                result.append("gemini")
            if c.dsh_url and c.dsh_key and c.dsh_model:
                result.append("DSH")
            if c.kimi_url and c.kimi_key and c.kimi_model:
                result.append("kimi")
        return result

    def classify(self, request: Question):
        self.usage = None
        text = request.question.strip()
        if request.model not in self.available():
            raise Problem(403, "未授权的模型出口")
        if not text or WRITE_REQUEST.search(text):
            self.usage = (0, 0)
            return "unsupported"
        if request.model == "local":
            self.usage = (0, 0)
            for pattern, name in [
                ("高优|紧急|优先处理|最重要", "urgent"),
                ("今日|今天", "today"),
                ("待处理|未开始|待办", "todo"),
                ("进行中|处理中", "doing"),
                ("已完成|完成了", "done"),
                ("缺陷|bug", "bug"),
                ("概览|总览|总结|概况|汇总|多少|进展|情况|统计|看板|梳理", "overview"),
            ]:
                if re.search(pattern, text, re.IGNORECASE):
                    return name
            return "unsupported"
        # Opt-in remote classification sees only the submitted question, no tool responses.
        instruction = (
            '选择用户想查看的事项分类。只输出 JSON {"intent":"值"}。'
            "值可选 overview 总览，urgent 高优，todo 待处理，doing 进行中，"
            "done 已完成，today 今天创建，bug 缺陷，其他含写请求一律 unsupported。"
        )
        return self.structured(request.model, instruction, text, Choice).intent

    def structured(self, provider, instruction, text, schema, *, limit=256):
        """One authorized remote request. Only return the validated output contract."""
        self.usage = None
        if provider == "local" or provider not in self.available():
            raise Problem(403, "未授权的模型出口")
        c = self.cfg
        gpt = provider == "openai_gpt"
        if gpt:
            url = "https://api.openai.com/v1/responses"
            body = {
                "model": c.openai_model,
                "instructions": instruction,
                "input": text,
                "store": False,
                "max_output_tokens": limit,
            }
            key = c.openai_key
        elif provider == "gemini":
            url = f"{gemini.MODELS}/{gemini.model_id(c.gemini_model)}:generateContent"
            body = gemini.payload(instruction, text, schema, limit)
            key = c.gemini_key
        else:
            kimi = provider == "kimi"
            url = (c.kimi_url if kimi else c.dsh_url).rstrip("/")
            if url.endswith("/v1"):
                url += "/chat/completions"
            body = {
                "model": c.kimi_model if kimi else c.dsh_model,
                "messages": [
                    {"role": "system", "content": instruction},
                    {"role": "user", "content": text},
                ],
                "max_tokens": 128 if schema is Choice else limit,
            }
            key = c.kimi_key if kimi else c.dsh_key
        try:
            with httpx.Client(
                transport=self.transport,
                timeout=c.request_timeout_seconds,
                follow_redirects=False,
                trust_env=not url.startswith("http://"),
            ) as client:
                headers = (
                    gemini.headers(key)
                    if provider == "gemini"
                    else {"Authorization": "Bearer " + key.get_secret_value()}
                )
                r = client.post(url, json=body, headers=headers)
                r.raise_for_status()
                obj = r.json()
            if provider == "gemini":
                content, self.usage = gemini.parse(obj)
                return schema.model_validate_json(content)
            usage = obj.get("usage")
            if isinstance(usage, dict):
                counts = (
                    usage.get("input_tokens" if gpt else "prompt_tokens"),
                    usage.get("output_tokens" if gpt else "completion_tokens"),
                )
                if all(type(x) is int and 0 <= x < 10**10 for x in counts):
                    self.usage = counts
            if gpt:
                content = next(
                    p["text"]
                    for item in obj["output"]
                    if item["type"] == "message"
                    for p in item["content"]
                    if p["type"] == "output_text"
                )
            else:
                content = obj["choices"][0]["message"]["content"]
            return schema.model_validate_json(content)
        except httpx.HTTPStatusError as error:
            if error.response.status_code in (408, 429) or error.response.status_code >= 500:
                raise Problem(503, "模型限流或服务临时不可用") from None
            raise Problem(502, "模型接口拒绝请求，请核实凭据、模型与权限") from None
        except (httpx.TimeoutException, httpx.NetworkError):
            raise Problem(503, "模型连接超时或服务不可用") from None
        except (
            httpx.HTTPError,
            KeyError,
            StopIteration,
            RecursionError,
            IndexError,
            ValueError,
            TypeError,
            AttributeError,
        ):
            raise Problem(502, "模型暂不可用或输出无效，请选择本地分析重试") from None


def answer(ledger: Ledger, gateway: ModelGateway, rid: str, q: Question):
    run = ledger.snapshot(rid)
    if run.status in ("RUNNING", "QUEUED"):
        raise Problem(409, "请等本次查询结束后再提问")
    if not run.complete and not run.counts.distinct:
        raise Problem(409, "这次查询没有可核实的数据，请先重新查询或选择其他快照。")
    cfg = ledger.cfg
    terms = q.question.strip()
    person = next((p for p in cfg.people.values() if p in terms), None)
    key = question_key(cfg.project, terms)
    if key and run.input.issue_key and run.input.issue_key != key:
        raise Problem(422, f"当前仅核验了 {run.input.issue_key}，请更换查询范围。")
    intent = gateway.classify(q)
    limit = max(1, run.counts.distinct)
    data = ledger.items(rid, 0, limit)
    if ledger.snapshot(rid).last_event_seq != run.last_event_seq:
        raise Problem(409, "本次查询正在更新，请等刷新后再试")
    rows = sorted(data.items, key=lambda f: f.created_at, reverse=True)
    prefix = "" if run.complete else "查询尚不完整，以下仅基于已核实的数据。\n"
    if person:
        rows = [x for x in rows if x.assignee == person]
    if key:
        rows = [x for x in rows if x.key == key]
    label = (person + " · " if person else "") + (key + " · " if key else "")
    if intent == "unsupported" and (person or key) and not WRITE_REQUEST.search(terms):
        intent = "overview"
    categories = {"todo": "待处理", "doing": "进行中", "done": "已完成"}
    if intent == "unsupported":
        rows = []
        msg = "我可以只读分析这次查询。试试「高优先级事项」「进行中的事项」「今天新增」或输入完整的 Jira 编号。"
    elif intent == "overview":
        stats = "，".join(
            f"{name} {sum(x.category == k for x in rows)} 项" for k, name in categories.items()
        )
        msg = f"{label}本次查询共 {len(rows)} 项，{stats}。"
    else:
        if intent in categories:
            rows = [x for x in rows if x.category == intent]
            title = categories[intent]
        elif intent == "urgent":
            title = "高优先级"
            rows = [x for x in rows if x.rank == "high"]
        elif intent == "today":
            today = datetime.now(cfg.tz).date()
            cutoff = run.cutoff.astimezone(cfg.tz)
            if cutoff.date() != today or not run.input.start <= today <= run.input.through:
                raise Problem(422, "这份快照未覆盖今天，请新建包含今天的查询。")
            title = f"今天截至 {cutoff:%H:%M} 新增"
            rows = [x for x in rows if x.created_at.astimezone(cfg.tz).date() == today]
        else:
            title = "缺陷"
            rows = [x for x in rows if x.type.lower() in ("bug", "缺陷")]
        msg = f"{label}{title}事项共 {len(rows)} 项，其中 {sum(x.category != 'done' for x in rows)} 项尚未完成。"
    if len(rows) > 6:
        msg += " 以下列出最新 6 项。"
    return Answer(answer=prefix + msg, model=q.model, evidence=rows[:6], complete=run.complete)
