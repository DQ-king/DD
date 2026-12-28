"""A preview grants no write. Bind an explicit confirmation to exact live facts and one edit."""

import hashlib
import hmac
import re
import secrets
import time
from typing import Literal

import httpx
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .contracts import Closed, Problem
from .database import JiraChange
from .jira_desk import BAD_RESPONSE, FIX, PROJECT, Desk, digest, linked, numeric

Action = Literal["follow", "create", "version", "transition"]
TTL = 1800


class JiraEdit(Closed):
    snapshot: str = Field(pattern="[0-9a-f]{64}", max_length=64)
    action: Action
    comment: str = Field("", max_length=4000)
    owner: str = Field("", max_length=150)
    title: str = Field("", max_length=255)
    description: str = Field("", max_length=16000)
    link: str = Field("", max_length=40)
    version: str = Field("", max_length=24)
    transition: str = Field("", max_length=24)
    gate_confirmed: bool = False


class JiraPreview(Closed):
    actor: str
    lines: list[str]
    expires: float
    signature: str = Field(max_length=64, pattern="^[a-f0-9]{64}$")


class JiraApproval(Closed):
    edit: JiraEdit
    preview: JiraPreview
    confirmed: Literal[True]


class JiraResult(Closed):
    state: Literal["VERIFIED", "UNKNOWN", "REJECTED"]
    message: str
    target: str = ""


def normalized(text):
    # Data Center installations can convert browser LF endings to CRLF.
    return text.replace("\r\n", "\n")


def comment_evidence(desk, key):
    comments = desk.get("issue/" + key + "/comment", orderBy="-created", maxResults=100)
    rows = comments["comments"]
    if comments["startAt"] != 0 or not isinstance(rows, list) or (not rows and comments["total"]):
        raise ValueError
    return {
        numeric(c["id"]): (c.get("author", {}).get("name"), digest(normalized(c["body"])))
        for c in rows
    }


def prepare(desk: Desk, key: str, edit: JiraEdit):
    issue = desk.load(key)
    item = desk.detail(issue)
    if not item.writable or item.snapshot != edit.snapshot or not issue["fields"].get("updated"):
        raise Problem(409, "事项或配置已变更，或写入未启用。请刷新后重新确认。")
    if item.pending:
        raise Problem(409, "该事项有正在执行或待核验的操作，请先对账。")
    actor = desk.actor()
    options = desk.choices(item, edit.action, actor)
    proof = {"actor": digest(actor), "issue": numeric(issue["id"])}
    path = "issue/" + key
    payload = {}
    method = "PUT"
    lines = [key + " · " + item.title]
    if edit.action == "follow":
        comment = edit.comment.strip()
        if edit.owner and edit.owner != item.owner:
            if edit.owner not in options.members:
                raise Problem(403, "负责人不在项目成员范围内。")
            payload["fields"] = {"assignee": {"name": edit.owner}}
            proof["owner"] = edit.owner
            lines.append(f"负责人　{item.owner} → {edit.owner}（{item.members[edit.owner]}）")
        if comment:
            before = comment_evidence(desk, key)
            proof.update(comment=digest(normalized(comment)), before=sorted(before))
            payload["update"] = {"comment": [{"add": {"body": comment}}]}
            lines.append("发表评论\n" + comment)
        if not payload:
            raise Problem(422, "请填写评论或更改负责人。")
    elif edit.action == "create":
        if actor != item.owner or edit.owner not in options.members:
            raise Problem(403, "请核对当前 Jira 账号及 Fix 负责人。")
        if not edit.title.strip() or not edit.description.strip() or edit.link not in options.links:
            raise Problem(422, "请填写标题、描述并选择 Issue Links 的方向。")
        link_id, side = edit.link.split("-")
        method, path = "POST", "issue"
        fields = {
            "project": {"key": FIX},
            "issuetype": {"id": options.kind},
            "assignee": {"name": edit.owner},
            "summary": edit.title.strip(),
            "description": edit.description.strip(),
        }
        # Submit the Issue Link in the same create request. Never re-create on a partial result.
        add = {
            "type": {"id": link_id, "name": desk.link_names[link_id]},
            side + "Issue": {"key": key},
        }
        payload = {"fields": fields, "update": {"issuelinks": [{"add": add}]}}
        lines.extend(
            [
                "创建 FMS · Bugfix",
                fields["summary"],
                fields["description"],
                "负责人　" + edit.owner,
                "新 Fix → " + options.links[edit.link] + " → " + key,
            ]
        )
        proof.update(
            link=link_id,
            side=side,
            owner=edit.owner,
            kind=options.kind,
            content=digest(fields["summary"], normalized(fields["description"])),
        )
    elif edit.action == "version":
        if edit.version not in options.versions:
            raise Problem(422, "请选择 FMS 中已有且未归档的版本。")
        name = options.versions[edit.version]
        if item.versions == [name] or list(options.versions.values()).count(name) != 1:
            raise Problem(409, "版本未变更或名称不唯一，请核对。")
        payload = {"fields": {"fixVersions": [{"id": edit.version}]}}
        proof.update(version=edit.version)
        lines.append("替换 Fix Version/s　" + ("、".join(item.versions) or "未设置") + " → " + name)
    else:
        if not edit.gate_confirmed or edit.transition not in options.transitions:
            raise Problem(
                403, "请人工核实流转条件。只能选择 Jira 返回的唯一可用目标，禁止设置 DONE。"
            )
        method, path = "POST", path + "/transitions"
        target = options.transitions[edit.transition]
        payload = {"transition": {"id": edit.transition}}
        proof.update(status=target)
        lines.extend(
            ["状态　" + item.status + " → " + target, "人工确认　" + options.gates[edit.transition]]
        )
    return issue, actor, lines, method, path, payload, proof


def verify(desk, key, proof):
    # All verification paths, including restart recovery, are GET only.
    issue = desk.load(key)
    f = issue["fields"]
    if numeric(issue["id"]) != proof["issue"]:
        return False
    if "link" in proof:
        reverse = "inward" if proof["side"] == "outward" else "outward"
        matches = [
            other["key"]
            for other, side, link in linked(f, FIX)
            if numeric(link["id"]) == proof["link"] and side == reverse
        ]
        target = proof.get("target")
        if not target:
            # A timeout can lose the create response. Only reconcile a single, fully matching link.
            if len(matches) != 1:
                return False
            target = matches[0]
        if target not in matches:
            return False
        fix = desk.load(target)
        f = fix["fields"]
        if (
            (proof.get("remote") and numeric(fix["id"]) != proof["remote"])
            or numeric(f["issuetype"]["id"]) != proof["kind"]
            or digest(f["summary"], normalized(f["description"])) != proof["content"]
            or not any(
                other["key"] == key
                and side == proof["side"]
                and numeric(link["id"]) == proof["link"]
                for other, side, link in linked(f, PROJECT)
            )
        ):
            return False
        proof.update(target=target, remote=numeric(fix["id"]))
    if "owner" in proof and f["assignee"]["name"] != proof["owner"]:
        return False
    if "version" in proof and [numeric(v["id"]) for v in f["fixVersions"]] != [proof["version"]]:
        return False
    if "status" in proof and f["status"]["name"].strip().upper() != proof["status"]:
        return False
    if "comment" in proof:
        matches = [
            i
            for i, (a, c) in comment_evidence(desk, key).items()
            if i not in proof["before"] and digest(a) == proof["actor"] and c == proof["comment"]
        ]
        if len(matches) != 1:
            return False
        proof["comment_id"] = matches[0]
    return True


class JiraApprovals:
    def __init__(self):
        # Regenerated on restart. No reusable approval or business text is stored locally.
        self.secret = secrets.token_bytes(32)

    def sign(self, key, edit, actor, lines, proof, expires):
        value = digest(key, edit.model_dump(), actor, lines, proof, expires)
        return hmac.new(self.secret, value.encode(), hashlib.sha256).hexdigest()

    def preview(self, desk, key, edit):
        _, actor, lines, _, _, _, proof = prepare(desk, key, edit)
        expires = time.time() + TTL
        return JiraPreview(
            actor=actor,
            lines=lines,
            expires=expires,
            signature=self.sign(key, edit, actor, lines, proof, expires),
        )

    def confirm(self, desk, key, approval):
        p, edit = approval.preview, approval.edit
        if p.expires <= time.time():
            raise Problem(409, "确认已过期，请重新预览。")
        issue, actor, lines, method, path, payload, proof = prepare(desk, key, edit)
        token = self.sign(key, edit, actor, lines, proof, p.expires)
        if actor != p.actor or lines != p.lines or not secrets.compare_digest(token, p.signature):
            raise Problem(409, "预览与最新内容不一致或服务已重启，请重新预览。")
        # Checking dynamic choices can take several API calls. Read the original again last.
        if desk.detail(desk.load(key)).snapshot != edit.snapshot:
            raise Problem(409, "准备提交时 Jira 已有变化，请刷新并重新确认。")
        slot = desk.slot(issue)
        # One Fix per origin, even after edits, membership changes or switching a PAT.
        identity = p.signature
        fingerprint = (
            digest(slot, "create")
            if edit.action == "create"
            else digest(slot, issue["fields"]["updated"], payload)
        )
        now = time.time()
        try:
            with desk.directory.db.transaction() as s:
                desk.directory.guard_query(s, desk.cfg)
                desk.guard(s)
                if time.time() >= p.expires:
                    raise Problem(409, "确认已过期，请重新预览。")
                existing = s.get(JiraChange, identity)
                if existing:
                    raise Problem(409, "这次操作已提交，请刷新核验，不能重复执行。")
                s.add(
                    JiraChange(
                        id=identity,
                        fingerprint=fingerprint,
                        slot=slot,
                        owner=digest(actor),
                        issue=key,
                        action=edit.action,
                        state="SENDING",
                        proof=proof,
                        created=now,
                        updated=now,
                    )
                )
        except IntegrityError:
            raise Problem(409, "事项已有操作正在执行或待核验。") from None
        state = "UNKNOWN"
        try:
            resp = desk.client.request(method, path, json=payload)
            if resp.status_code in (400, 401, 403, 404, 405, 422):
                state = "REJECTED"
            elif resp.status_code in (200, 201, 204):
                if edit.action == "create":
                    result = resp.json()
                    if not re.fullmatch(r"FMS-\d{1,24}", result["key"]):
                        raise ValueError
                    proof.update(target=result["key"], remote=numeric(result["id"]))
                    with desk.directory.db.transaction() as s:
                        s.get(JiraChange, identity).proof = dict(proof)
                if verify(desk, key, proof):
                    state = "VERIFIED"
        except (Problem, httpx.HTTPError, *BAD_RESPONSE):
            pass  # Never turn a timeout or failed readback into permission to repeat the write.
        return self.finish(desk, identity, state, proof)

    def reconcile(self, desk, key):
        issue = desk.load(key)
        with desk.directory.db.session() as s:
            record = s.scalar(select(JiraChange).where(JiraChange.slot == desk.slot(issue)))
            if not record or record.issue != key or record.owner != digest(desk.actor()):
                raise Problem(403, "没有当前 Jira 账号可核验的待处理操作。")
            proof = dict(record.proof)
        if not verify(desk, key, proof):
            return JiraResult(
                state="UNKNOWN",
                message="尚未读到完整结果，请核对 Jira，勿重发。",
                target=proof.get("target", ""),
            )
        return self.finish(desk, record.id, "VERIFIED", proof)

    def finish(self, desk, identity, state, proof):
        with desk.directory.db.transaction() as s:
            row = s.get(JiraChange, identity, with_for_update=True)
            if row.state != "VERIFIED":
                row.proof = dict(proof)
                row.state = state
                row.updated = time.time()
                if state != "UNKNOWN":
                    row.slot = None
                if state == "REJECTED":
                    # Keep evidence of an explicit rejection without blocking a fresh corrected plan.
                    row.fingerprint = None
            else:
                state = row.state
                proof = row.proof
        return JiraResult(
            state=state,
            target=proof.get("target", ""),
            message={
                "VERIFIED": "已在 Jira 读回并核验。",
                "UNKNOWN": "结果未确认。请先只读核验或前往 Jira 检查，切勿重复提交。",
                "REJECTED": "Jira 拒绝了请求，请检查权限、必填字段、工作流和 Issue Links 配置。",
            }[state],
        )
