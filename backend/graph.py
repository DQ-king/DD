"""Typed issue graph. One compiler and scheduler for preview and published runs."""

import time
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from .contracts import Closed, Item, Problem
from .flows import GOALS, PRIVATE, Mode, context, local_draft, outline
from .ledger import utc
from .preferences import ModelId

Kind = Literal[
    "source",
    "facts",
    "gaps",
    "draft",
    "review",
    "risk",
    "check",
    "ask",
    "plan",
    "edit",
    "jira",
    "gitlab",
    "condition",
    "approval",
    "feishu",
    "detail",
    "comment",
    "assign",
    "fix",
    "version",
    "transition",
    "workitem",
    "summary",
]
DESK = {
    "detail": "查看 Jira 详情",
    "comment": "发表评论",
    "assign": "转派负责人",
    "fix": "创建或选用 Fix",
    "version": "设置 Fix 版本",
    "transition": "流转 Fix 状态",
    "workitem": "创建 GitLab 工作项",
}
RESERVED = ("source", "facts", "gaps", "draft", "review")
REQUIRED = ("source", "review")
NodeKey = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,39}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]
FORMATS = {"follow": "follow", "questions": "diagnose", "accept": "accept"}


FOCUS = {"risk": "排查风险", "progress": "梳理进度", "accept": "核对验收"}
RULES = {
    "high": "高优先级",
    "normal": "中低优先级",
    "open": "尚未完成",
    "done": "已完成",
    "bug": "缺陷",
    "requirement": "需求",
}
READS = ("jira", "gitlab")
TAIL = ("review", "approval", "feishu")


class GraphNode(Closed):
    id: NodeKey
    kind: Kind
    name: Label
    when: Literal["all", "high", "normal"] | None = None
    rule: Literal["high", "normal", "open", "done", "bug", "requirement"] | None = None
    focus: Literal["risk", "progress", "accept"] | None = None
    question: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
        | None
    ) = None
    model: ModelId | None = None
    format: Literal["follow", "questions", "accept"] | None = None
    target: Literal["source", "fix"] | None = None
    prefill: Annotated[str, StringConstraints(max_length=500)] | None = None

    @property
    def uses_fix(self):
        return self.target == "fix" or self.kind in ("version", "transition")

    @model_validator(mode="after")
    def valid(self):
        if (
            self.id in {"constructor", "prototype", "toString", "valueOf", "hasOwnProperty"}
            or PRIVATE.search(self.name)
            or PRIVATE.search(self.question or "")
        ):
            raise ValueError("节点名称或描述无效")
        if (self.kind in RESERVED or self.id in RESERVED) and self.kind != self.id:
            raise ValueError("基础节点标识不可变")
        if self.focus and self.kind != "plan":
            raise ValueError("只有模型分析可以指定侧重点")
        if self.target is not None and self.kind not in ("detail", "assign", "comment", "workitem"):
            raise ValueError("此节点的处理对象固定")
        if self.prefill is not None and (
            self.kind not in DESK
            or self.kind == "detail"
            or PRIVATE.search(
                self.prefill.replace("/", " ")
                if self.kind == "workitem" and "://" not in self.prefill
                else " ".join(self.prefill.splitlines())
                if self.kind == "comment"
                else self.prefill
            )
        ):
            raise ValueError("节点默认值无效")
        expected = {
            "rule": self.kind == "condition",
            "when": self.kind in ("risk", "check"),
            "question": self.kind == "ask",
            "model": self.kind in ("draft", "plan"),
            "format": self.kind == "draft",
        }
        if any((getattr(self, k) is not None) != v for k, v in expected.items()):
            raise ValueError("节点参数不匹配")
        return self


class Position(Closed):
    x: float = Field(ge=-50000, le=50000)
    y: float = Field(ge=-50000, le=50000)


class Graph(Closed):
    nodes: list[GraphNode] = Field(min_length=2, max_length=15)
    edges: list[tuple[NodeKey, NodeKey]] = Field(max_length=110)
    layout: dict[NodeKey, Position] = Field(default_factory=dict, max_length=15)

    @model_validator(mode="after")
    def well_formed(self):
        keys = {n.id for n in self.nodes}
        if (
            len(keys) != len(self.nodes)
            or not set(REQUIRED) <= keys
            or not self.layout.keys() <= keys
        ):
            raise ValueError("缺少模板步骤或存在重复节点")
        if any(a not in keys or b not in keys for a, b in self.edges):
            raise ValueError("无效节点引用")
        return self

    def execution(self):
        return {
            "nodes": [n.model_dump(exclude_none=True) for n in self.nodes],
            "edges": sorted(self.edges),
        }

    @property
    def goal(self):
        return FORMATS[next((n.format for n in self.nodes if n.kind == "draft"), "follow")]


def compile_graph(graph: Graph):
    """One entry and sink. When present, the draft must follow every preparation path."""
    nodes = {n.id: n for n in graph.nodes}
    before = {i: [] for i in nodes}
    after = {i: [] for i in nodes}
    if len(set(graph.edges)) != len(graph.edges):
        raise Problem(422, "存在重复连线")
    for kind in (*READS, "approval", "feishu"):
        if sum(n.kind == kind for n in graph.nodes) > 1:
            raise Problem(422, "每种查询、审批或通知节点最多使用一次")
    kinds = {n.kind for n in graph.nodes}
    if "edit" in kinds and "draft" not in kinds:
        raise Problem(422, "请先添加草稿，或移除润色步骤")
    sink = "feishu" if "feishu" in kinds else "approval" if "approval" in kinds else "review"
    for a, b in graph.edges:
        left, right = nodes[a].kind, nodes[b].kind
        if a == b or left == "feishu" or b == "source":
            raise Problem(422, "请检查起点、终点及自连接")
        if left in TAIL or right in ("approval", "feishu"):
            if (left, right) not in (("review", "approval"), ("approval", "feishu")):
                raise Problem(422, "请按照人工确认、审批、飞书通知的顺序连接")
        elif "draft" in kinds and (left in ("draft", "edit")) != (right in ("review", "edit")):
            raise Problem(422, "连线类型不匹配。分析和补充应在起草前，润色应在起草后")
        before[b].append(a)
        after[a].append(b)
    for k, n in nodes.items():
        if (k != "source" and not before[k]) or (n.kind != sink and not after[k]):
            raise Problem(422, f"「{n.name}」尚未接入完整流程")
        if n.kind == "condition" and any(
            nodes[b].kind in RESERVED or len(before[b]) != 1 for b in after[k]
        ):
            raise Problem(422, "条件判断之后需先连接独立的查询、检查、模型或人工补充步骤，再汇合")
        if (n.kind in ("draft", "edit") and len(after[k]) != 1) or (
            "draft" in kinds and n.kind in ("edit", "review") and len(before[k]) != 1
        ):
            raise Problem(422, "起草、润色与确认必须依次连接，不能拆成多份草稿")
    order = []
    seen = set()
    while len(seen) < len(nodes):
        ready = [n for n in graph.nodes if n.id not in seen and seen.issuperset(before[n.id])]
        if not ready:
            raise Problem(422, "存在循环依赖，请断开回到上游的连线")
        order.extend(ready)
        seen.update(n.id for n in ready)
    # A single ordered path binds the selected Fix to the rest of the run.
    # Local analysis may branch independently.
    ancestors = {}
    previous = None
    bound = False
    for node in order:
        ancestors[node.id] = set(before[node.id])
        for parent in before[node.id]:
            ancestors[node.id].update(ancestors[parent])
        if node.kind not in DESK:
            continue
        if previous and previous not in ancestors[node.id]:
            raise Problem(422, "工作台操作请按先后顺序串联，避免并行修改或选错 Fix")
        if node.kind == "fix" and bound:
            raise Problem(422, "创建或选用 Fix 只能放一次，并排在其他 Fix 操作之前")
        bound = bound or node.kind == "fix" or node.uses_fix
        previous = node.id
    return order, before


StepState = Literal[
    "PENDING", "WAITING", "CONSENT", "RUNNING", "DONE", "SKIPPED", "FAILED", "UNKNOWN", "CANCELLED"
]
RunState = Literal["WAITING", "RUNNING", "SAVED", "FAILED", "CANCELLED", "UNKNOWN"]


class Stage(Closed):
    claimed: bool = False
    bypass: bool = False
    simulated: bool = False
    repo: str = ""
    iid: int | None = None
    head_sha: str = ""
    manual_mr: bool = False
    refreshable: bool = False
    ticket: str = ""
    fix_key: str = ""
    receipt: str = ""
    work_item: str = ""
    verified_owner: str = ""
    mr_state: Literal["opened", "merged", "closed", "locked"] | None = None
    expires: datetime | None = None
    approver: str = ""
    session: str = ""
    message_id: str = ""
    status: StepState = "PENDING"
    output: str = ""
    engine: str = ""
    recipient: str = ""
    fields: dict[str, str] = Field(default_factory=dict)
    started: datetime | None = None
    ended: datetime | None = None

    def finish(self, value, status="DONE"):
        self.status = status
        self.output = value
        self.ended = utc(time.time())
        self.started = self.started or self.ended


class Walk(Closed):
    state: RunState
    steps: dict[str, Stage]


def input_fields(graph, item, node=None, steps=None):
    fields = {**context(item), "目标": GOALS[graph.goal]}
    if node and node.focus:
        fields["分析重点"] = FOCUS[node.focus]
    if node and steps:
        _, before = compile_graph(graph)
        pending = list(before[node.id])
        seen = set()
        while pending:
            parent = pending.pop()
            if parent not in seen:
                seen.add(parent)
                upstream = steps[parent]
                if upstream.status == "DONE" and upstream.mr_state:
                    fields["MR 状态"] = upstream.mr_state
                pending.extend(before[parent])
    return fields


def matches(rule, item):
    if rule in ("high", "normal"):
        if item.rank == "other":
            return None
        return (item.rank == "high") == (rule == "high")
    if rule in ("open", "done"):
        return (item.category == "done") == (rule == "done")
    kind = context(item)["类型"]
    return None if kind == "其他事项" else kind == RULES[rule]


def assemble(graph, steps, base):
    # By construction all preparation nodes are ancestors of the one draft.
    order, _ = compile_graph(graph)
    notes = [
        f"· {n.name}　{steps[n.id].output}"
        for n in order
        if n.kind in ("facts", "gaps", "check", "risk", "plan", "ask", *READS, *DESK)
        and steps[n.id].status == "DONE"
    ]
    return base + "\n\n跟进依据\n" + "\n".join(notes) if notes else base


def action_summary(node, graph, steps, item, before):
    # Only upstream facts and completed actions belong in the record.
    # Exclude model proposals, comment text and private descriptions.
    order, _ = compile_graph(graph)
    upstream = set(before[node.id])
    for n in reversed(order):
        if n.id in upstream:
            upstream.update(before[n.id])
    entries = [
        steps[n.id].output
        for n in order
        if n.id in upstream and n.kind in (*DESK, *READS) and steps[n.id].status == "DONE"
    ]
    head = f"{item.key} · {item.title}"
    if not entries:
        return f"{head}\n采集时状态　{item.status} · {item.assignee} · {item.priority}优先级"
    return head + "\n\n" + "\n".join(f"{i}. {line}" for i, line in enumerate(entries, 1))


def run_local(n, graph, steps, item, before):
    if n.kind == "summary":
        return action_summary(n, graph, steps, item, before)
    if n.kind == "source":
        return f"{item.key} · {item.title}\n{item.assignee} · {item.status} · {item.priority}优先级"
    if n.kind in ("facts", "gaps"):
        return outline(item, graph.goal)[n.kind == "gaps"]
    if n.kind == "risk":
        return (
            "优先核实交付阻塞、影响范围及可替代方案。"
            if item.rank == "high"
            else "核实依赖事项和交付时间是否受影响。"
        )
    if n.kind == "check":
        return "逐项核对候选版本、验证环境、通过条件和测试证据。"
    if n.kind == "plan":
        if n.focus == "progress":
            state = input_fields(graph, item, n, steps).get("MR 状态")
            return (
                f"MR 状态为 {state}。" if state else ""
            ) + "核实当前进度、未完成环节与下一次反馈时间。"
        if n.focus == "accept":
            return "请核实可复现的验收条件、实际测试结果和证据位置。"
        return (
            "对照预期与实际表现，核对复现条件和交付影响。"
            if context(item)["类型"] == "缺陷"
            else "请明确需求边界、外部依赖及可以验收的结果。"
        )
    if n.kind == "draft":
        return assemble(graph, steps, local_draft(item, graph.goal, ""))
    if n.kind == "edit":
        text = steps[before[n.id][0]].output
        return "请协助核对以下事项，确认后请回复下一步安排。\n\n" + text.strip() + "\n\n谢谢。"
    if n.kind == "review":
        if "draft" not in steps:
            summaries = {v.id for v in graph.nodes if v.kind == "summary"}
            return "\n\n".join(
                steps[k].output
                for k in before[n.id]
                if k in summaries and steps[k].status == "DONE"
            )
        return steps[before[n.id][0]].output
    raise Problem(422, "未登记的步骤")


def simulate_action(node, step):
    if node.kind == "fix" or node.uses_fix:
        step.fix_key = step.fix_key or "FMS-7001"
        step.ticket = step.fix_key
    result = {
        "detail": "示例描述与关联已核对",
        "fix": "FMS Task 已关联原单",
        "version": node.prefill or "POF 3.2",
        "transition": node.prefill or "DESIGNING",
        "workitem": "GitLab Issue #71",
        "comment": "已模拟评论",
        "assign": node.prefill or "示例负责人",
    }
    step.finish(f"模拟 · {step.ticket} · {result[node.kind]}")


def progress(graph: Graph, item: Item, mode: Mode, steps: dict[str, Stage], answers=None):
    order, before = compile_graph(graph)
    for n in order:
        step = steps[n.id]
        if step.status != "PENDING" or not all(
            steps[a].status in ("DONE", "SKIPPED") for a in before[n.id]
        ):
            continue
        step.started = utc(time.time())
        step.engine = step.engine or "本地规则"
        if (
            n.kind not in RESERVED
            and any(steps[a].bypass for a in before[n.id])
            and len(before[n.id]) == 1
        ):
            step.bypass = True
            step.finish("上游条件未命中，跳过此分支。", "SKIPPED")
            continue
        rule = n.rule or n.when
        if rule and rule != "all":
            match = matches(rule, item)
            if match is None:
                step.finish(
                    "优先级未知，无法判断执行条件。请核实后重新查询。"
                    if rule in ("high", "normal")
                    else "事项类型未知，请先核实。",
                    "FAILED",
                )
                return Walk(state="FAILED", steps=steps)
            if n.kind == "condition":
                step.bypass = not match
                step.finish(
                    RULES[rule]
                    + (" · 命中，继续执行" if match else " · 未命中，跳过该分支至汇合点")
                )
                continue
            if not match:
                step.finish("当前优先级不符合条件，保留上游材料并跳过本步。", "SKIPPED")
                continue
        if n.kind in DESK:
            step.engine = "本地模拟" if step.simulated else "工作台 · 逐项确认"
            step.fix_key = next(
                (v.fix_key for v in steps.values() if v.status == "DONE" and v.fix_key), ""
            )
            if item.key.startswith("FMS-"):
                step.fix_key = item.key
            step.ticket = step.fix_key if n.uses_fix else item.key
            if step.simulated and answers is not None:
                simulate_action(n, step)
            else:
                step.status = "WAITING"
            continue
        if n.kind in READS:
            if not step.simulated:
                step.status = "CONSENT"
                continue
            step.engine = "本地模拟"
            if n.kind == "jira":
                step.finish(f"模拟核验 {item.key} · {item.status} · {item.priority}优先级")
            else:
                step.mr_state = "opened"
                step.finish(
                    f"模拟 MR · {step.repo or 'demo/pof'} !{step.iid or 42} · opened · 目标分支 main"
                )
            continue
        if n.kind in ("approval", "feishu"):
            step.fields = {"事项": item.key, "正文": steps["review"].output}
            approval = n.kind == "approval"
            step.engine = "原发起人审批" if approval else ("模拟通知" if step.simulated else "飞书")
            step.expires = utc(time.time() + 1800) if approval else steps[before[n.id][0]].expires
            answer = (answers or {}).get(n.id)
            if answers is not None and approval and answer == "reject":
                step.finish("已驳回，未发送。", "CANCELLED")
                for other in steps.values():
                    if other.status == "PENDING":
                        other.finish("已取消", "CANCELLED")
                return Walk(state="CANCELLED", steps=steps)
            if answers is not None and answer == ("approve" if approval else "send"):
                step.finish("模拟审批通过" if approval else "模拟通知完成，未发送真实消息。")
                continue
            step.status = "WAITING" if approval else "CONSENT"
            continue
        if step.recipient:
            step.status = "CONSENT"
            step.fields = input_fields(graph, item, n, steps)
            continue
        if n.kind != "ask":
            step.output = run_local(n, graph, steps, item, before)
        if n.kind in ("ask", "review") or (
            mode == "manual" and n.kind in ("facts", "gaps", "draft")
        ):
            step.engine = "人工确认" if n.kind != "ask" else "人工补充"
            if answers is None or not answers.get(n.id, "").strip():
                step.status = "WAITING"
                continue
            step.output = answers[n.id].strip()
        step.finish(step.output)
    return Walk(
        state="SAVED"
        if all(v.status in ("DONE", "SKIPPED") for v in steps.values())
        else "WAITING",
        steps=steps,
    )


class Rehearsal(Closed):
    graph: Graph
    sample: Literal["high", "normal", "unknown"]
    answers: dict[NodeKey, Annotated[str, StringConstraints(max_length=32000)]] = Field(
        default_factory=dict, max_length=15
    )


def rehearse(body: Rehearsal):
    high = body.sample == "high"
    now = utc(time.time())
    item = Item(
        key="DEMO-01",
        title="切换日期后筛选条件丢失" if high else "列表导出保留筛选条件",
        assignee="示例负责人",
        status="待处理",
        priority={"high": "高", "normal": "中", "unknown": "未知"}[body.sample],
        rank={"high": "high", "normal": "medium", "unknown": "other"}[body.sample],
        category="todo",
        type="缺陷" if high else "需求",
        created_at=now,
        url=None,
        run_id="demo",
        case_id="demo",
        evidence_ref="demo",
        observed_at=now,
        first_seen=False,
        page=1,
    )
    return progress(
        body.graph,
        item,
        "assist",
        {
            n.id: Stage(
                engine="本地模拟" if n.model else "",
                simulated=True,
                recipient="示例项目群"
                if n.kind in ("approval", "feishu")
                and any(x.kind == "feishu" for x in body.graph.nodes)
                else "",
            )
            for n in body.graph.nodes
        },
        body.answers,
    )
