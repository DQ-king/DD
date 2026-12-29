"""Step-scoped access to the same live forms and verified writes as the Jira desk."""

from typing import Literal

from pydantic import Field
from sqlalchemy import select

from .contracts import Closed, Problem
from .database import Case, JiraChange
from .graph import DESK, Walk, progress
from .jira_changes import JiraApproval, JiraEdit, JiraPreview, verify
from .jira_desk import JiraChoices, JiraDetail, digest, is_fix, numeric
from .studio import Instance, Revision, persist

ACTIONS = {
    "comment": "follow",
    "assign": "follow",
    "fix": "create",
    "version": "version",
    "transition": "transition",
    "workitem": "gitlab",
}


class DeskCommand(Revision):
    operation: Literal["load", "preview", "confirm", "ack", "reconcile"]
    fix: str = Field("", pattern=r"^(FMS-[0-9]{1,24})?$")
    snapshot: str = Field("", max_length=64)
    edit: JiraEdit | None = None
    approval: JiraApproval | None = None


class DeskResponse(Closed):
    run: Instance | None = None
    item: JiraDetail | None = None
    choices: JiraChoices | None = None
    fixes: list[str] = Field(default_factory=list)
    preview: JiraPreview | None = None


def resolve_target(desk, source, node, step, selected):
    """Only bind the origin or an actual Fix linked to this exact Jira."""
    candidates = sorted(k for k in source.related if k.startswith("FMS-"))
    if node.kind == "fix" and source.fix:
        if not is_fix(source.kind):
            raise Problem(409, "当前 FMS 事项不是 Task 或历史 Bugfix")
        return source, [], True
    if node.uses_fix or (node.kind == "fix" and selected):
        if step.fix_key and selected and step.fix_key != selected:
            raise Problem(409, "本次工作流已确定 Fix，不可切换")
        key = step.fix_key or selected
        if not key:
            if not candidates:
                raise Problem(409, "未找到关联 Fix，请先创建 Fix 或在原单补充 Issue Links。")
            return None, candidates, False
        if source.fix and key == source.key:
            item = source
        else:
            if key not in candidates:
                raise Problem(409, "所选 Fix 与原单没有可核实的关联。")
            item = desk.detail(desk.load(key))
            if source.key not in item.related:
                raise Problem(409, "请核对 Fix 上指向原单的 Issue Links。")
        if not is_fix(item.kind):
            raise Problem(409, "只能选择 FMS Task 或历史 Bugfix。")
        return item, [] if step.fix_key else candidates, node.kind == "fix"
    if selected:
        raise Problem(422, "当前操作仅针对原单。")
    return source, candidates if node.kind == "fix" else [], False


def check_edit(kind, edit):
    if not edit or ACTIONS.get(kind) != edit.action:
        raise Problem(422, "操作与工作流节点不符")
    if kind == "comment" and (edit.owner or not edit.comment.strip()):
        raise Problem(422, "评论节点只允许提交评论")
    if kind == "assign" and (not edit.owner or edit.comment):
        raise Problem(422, "转派节点只允许修改负责人")


def run_desk(studio, scope, approvals, desk, rid, nid, body):
    reconciling = body.operation == "reconcile"
    expected = "UNKNOWN" if reconciling else "WAITING"

    def current(s):
        studio.directory.guard_query(s, scope)
        row = studio.find(s, scope, rid)
        run = studio.view(s, scope, row)
        if row.revision != body.revision or run.state != expected:
            raise Problem(409, "进度已变化，请刷新运行记录。")
        if not reconciling and row.config != desk.data.revision:
            raise Problem(409, "配置已变更，请重新发起流程。")
        step = run.steps.get(nid)
        if not step or step.status != expected or step.simulated:
            raise Problem(409, "该步骤未就绪或已经处理")
        return row, run, step

    with studio.db.session() as s:
        _, run, step = current(s)
        node = next(n for n in run.release.graph.nodes if n.id == nid)
        kind = node.kind
        if kind not in DESK:
            raise Problem(422, "请选择工作台操作节点")
        external = s.get(Case, run.item.case_id).external_id

    def complete(row, active, stage, message, link="", owner=""):
        if kind == "fix" or node.uses_fix:
            stage.fix_key = stage.ticket
        stage.work_item = link
        stage.verified_owner = owner
        stage.finish(message)
        persist(row, progress(active.release.graph, active.item, active.mode, active.steps))

    def sync(receipt):
        # Commit the verified result separately. Even if the response is lost,
        # the reserved step can recover by ID without reconstructing a write.
        with studio.db.transaction() as s:
            studio.directory.guard(s, scope)
            row = studio.find(s, scope, rid)
            active = studio.view(s, scope, row)
            stage = active.steps[nid]
            change = s.get(JiraChange, receipt)
            if not change or stage.receipt != receipt or stage.status != "UNKNOWN":
                raise Problem(409, "此操作已处理或未找到对应记录，请刷新")
            proof = change.proof
            if change.state == "VERIFIED":
                link = ""
                if kind == "fix":
                    stage.ticket = proof["target"]
                if kind == "workitem":
                    from .gitlab_items import item_url

                    if digest(desk.cfg.gitlab_url.rstrip("/")) != proof["site"]:
                        raise Problem(409, "GitLab 地址已变更，请核对原记录。")
                    link = item_url(desk, proof)
                suffix = {
                    "comment": "评论 #" + proof.get("comment_id", ""),
                    "assign": "新负责人 " + proof.get("owner", ""),
                    "fix": "已关联 " + active.item.key,
                    "version": proof.get("version_name") or "版本 ID " + proof.get("version", ""),
                    "transition": proof.get("status", ""),
                    "workitem": link,
                }
                complete(
                    row,
                    active,
                    stage,
                    f"{stage.ticket} · {DESK[kind]}已核验 · {suffix[kind]}",
                    link,
                    proof.get("owner", "") if kind == "assign" else "",
                )
            elif change.state == "REJECTED":
                stage.status = "WAITING"
                stage.output = "远端拒绝请求，请核对权限和必填字段后重新预览。"
                stage.receipt = ""
                persist(row, Walk(state="WAITING", steps=active.steps))
            return DeskResponse(run=studio.view(s, scope, row))

    if reconciling:
        if not step.receipt:
            raise Problem(409, "没有本次操作的凭证")
        with studio.db.session() as s:
            record = s.get(JiraChange, step.receipt)
            if not record or record.issue != step.ticket or record.owner != digest(desk.actor()):
                raise Problem(403, "请使用发起操作时的 Jira 账号核验")
            pending = record.state in ("UNKNOWN", "SENDING")
        if pending:
            result = approvals.reconcile(desk, step.ticket, expected=step.receipt)
            if result.state != "VERIFIED":
                raise Problem(409, result.message)
        return sync(step.receipt)

    raw = desk.load(run.item.key)
    if numeric(raw["id"]) != external:
        raise Problem(409, "Jira 内部 ID 已变化，请核对原单。")
    origin = desk.detail(raw)
    item, fixes, reuse = resolve_target(desk, origin, node, step, body.fix)
    if body.operation == "load":
        choices = None
        if (
            item
            and not reuse
            and kind not in ("detail", "workitem")
            and not (kind == "fix" and item.create_block)
        ):
            choices = desk.choices(item, ACTIONS[kind])
        return DeskResponse(item=item, fixes=fixes, choices=choices)
    if not item:
        raise Problem(422, "请先选定关联 Fix")
    if body.operation == "ack":
        if item.snapshot != body.snapshot:
            raise Problem(409, "事项已变化，请重新打开节点核对。")
        link = ""
        if kind == "detail":
            message = f"{item.key} · 已核对详情 · {item.status} · {len(item.related)} 条关联"
        elif reuse:
            message = f"{item.key} · 已选用现有 Fix"
        elif kind == "workitem" and item.work_item:
            ticket = desk.load(item.key)
            with studio.db.session() as s:
                record = s.scalar(
                    select(JiraChange).where(
                        JiraChange.fingerprint == desk.work_fingerprint(ticket),
                        JiraChange.state == "VERIFIED",
                    )
                )
                if not record or not verify(desk, item.key, dict(record.proof)):
                    raise Problem(409, "未能核验已有工作项")
            link = item.work_item
            message = f"{item.key} · 已核验已有工作项 · {link}"
        else:
            raise Problem(409, "该节点需要预览并确认写入")
        with studio.db.transaction() as s:
            row, active, stage = current(s)
            desk.guard(s)
            stage.ticket = item.key
            complete(row, active, stage, message, link)
            return DeskResponse(run=studio.view(s, scope, row))

    if reuse or kind == "detail":
        raise Problem(422, "此步骤只能读取并确认")
    context = digest(scope.namespace, rid, nid, body.revision, item.key)
    if body.operation == "preview":
        check_edit(kind, body.edit)
        return DeskResponse(preview=approvals.preview(desk, item.key, body.edit, context=context))
    if not body.approval:
        raise Problem(422, "请先预览并确认本次变更。")
    check_edit(kind, body.approval.edit)

    def reserve(s, identity):
        # Same transaction as JiraChange. Neither another tab nor a process
        # restart can slip between claiming a workflow step and posting a write.
        row, active, stage = current(s)
        stage.ticket = item.key
        stage.receipt = identity
        stage.status = "UNKNOWN"
        stage.output = "写入已登记，结果待核验。请先只读核验，勿重发。"
        persist(row, Walk(state="UNKNOWN", steps=active.steps))

    approvals.confirm(desk, item.key, body.approval, context=context, reserve=reserve)
    return sync(digest(context, body.approval.preview.signature))
