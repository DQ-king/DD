"""Exercise the complete published flow against in-process, synthetic upstream APIs."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from backend.contracts import Problem
from backend.database import StudioRun
from backend.domain import Page
from backend.graph import Graph, Rehearsal, compile_graph, rehearse
from backend.ledger import Ledger
from backend.preferences import Directory
from backend.settings import Settings
from backend.sources import JiraCloudSource
from backend.studio import StartGraph, StepCommand, Studio
from backend.worker import Worker
from tests.test_configuration import request
from tests.test_studio import publish, submit

REPO = "project-code/pof/fms/task_executor"
CHAT = "oc_demo"


@pytest.fixture
def delivery():
    return Graph(
        nodes=[
            {"id": k, "kind": k, "name": k, **extra}
            for k, extra in [
                ("source", {}),
                ("facts", {}),
                ("gaps", {}),
                ("draft", {"format": "follow", "model": "local"}),
                ("review", {}),
                ("jira", {}),
                ("gitlab", {}),
                ("condition", {"rule": "high"}),
                ("plan", {"model": "local", "focus": "progress"}),
                ("approval", {}),
                ("feishu", {}),
            ]
        ],
        edges=[
            ("source", "jira"),
            ("jira", "facts"),
            ("source", "gaps"),
            ("source", "gitlab"),
            ("gitlab", "condition"),
            ("condition", "plan"),
            ("plan", "draft"),
            ("facts", "draft"),
            ("gaps", "draft"),
            ("draft", "review"),
            ("review", "approval"),
            ("approval", "feishu"),
        ],
    )


class Remote:
    def __init__(self):
        self.issue = {
            "id": "101",
            "key": "FEL2WD-1",
            "fields": {
                "summary": "不能导出",
                "project": {"key": "FEL2WD"},
                "assignee": {"name": "abc", "accountId": "abc"},
                "issuetype": {"id": "1"},
                "priority": {"name": "High"},
                "created": (datetime.now(UTC) - timedelta(hours=2)).isoformat(),
                "status": {"name": "处理中", "statusCategory": {"key": "indeterminate"}},
            },
        }
        self.mr = {
            "iid": 42,
            "sha": "a" * 40,
            "web_url": f"https://git.invalid/{REPO}/-/merge_requests/42",
            "title": "[FEL2WD-1] 导出",
            "state": "opened",
            "description": "hidden raw response",
        }
        self.calls = []
        self.messages = []
        self.error = ""
        self.reply_chat = ""

    def fetch(self, query, cursor, cutoff):
        return Page([JiraCloudSource(self.cfg).parse(self.issue)], None)

    def handle(self, req):
        self.calls.append((req.method, req.url.path))
        if req.url.host == "jira.invalid":
            assert req.method == "GET" and req.url.path.endswith("/issue/FEL2WD-1")
            if self.error == "redirect":
                return httpx.Response(302, headers={"location": "https://else.invalid/"})
            return httpx.Response(200, json=self.issue)
        if req.url.host == "git.invalid":
            assert req.method == "GET" and req.url.path.endswith(REPO + "/merge_requests/42")
            return httpx.Response(200, json=self.mr)
        assert req.url.host == "open.feishu.cn"
        if "tenant_access_token" in req.url.path:
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "private-response"})
        assert req.headers["authorization"] == "Bearer private-response"
        if req.method == "POST":
            body = json.loads(req.content)
            assert body["receive_id"] == self.cfg.feishu_chat_id and body["msg_type"] == "text"
            self.messages.append(body)
            if self.error == "timeout":
                raise httpx.ReadTimeout("private-response")
            return httpx.Response(200, json={"code": 0, "data": {"message_id": "om_example"}})
        assert req.url.path.endswith("/om_example")
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "items": [
                        {
                            "chat_id": self.reply_chat,
                            "message_id": "om_example",
                            "msg_type": "text",
                            "body": {"content": self.messages[-1]["content"]},
                        }
                    ]
                },
            },
        )


@pytest.fixture
def live(ledger, delivery):
    upstream = Remote()
    cfg = Settings(
        _env_file=None,
        operator=ledger.cfg.operator,
        database_url=ledger.cfg.database_url,
        mode="jira",
        access_key="synthetic-demo-only",
        jira_url="https://jira.invalid",
        jira_auth_mode="bearer",
        jira_token="synthetic",
        allowed_jira_projects=["FEL2WD"],
        jira_people={"abc": "甲"},
        jira_kinds={"1": "缺陷"},
        gitlab_url="https://git.invalid",
        gitlab_token="synthetic",
        allowed_gitlab_projects=[REPO],
        feishu_app_id="demo",
        feishu_app_secret="synthetic",
        feishu_send_enabled=True,
        feishu_chat_name="测试群",
        feishu_chat_id=CHAT + ledger.cfg.operator,
        allowed_feishu_chats=[CHAT + ledger.cfg.operator],
    )
    upstream.cfg = cfg
    upstream.reply_chat = cfg.feishu_chat_id
    book = Ledger(ledger.db, cfg)
    job = book.command("start", "initial-query", request(cfg))
    Worker(book, upstream).tick()
    item = book.items(job.run_id).items[0]
    st = Studio(Directory(cfg, ledger.db), httpx.MockTransport(upstream.handle))
    template = publish(st, delivery)
    body = StartGraph(
        release=template.release_id, evidence=item.evidence_ref, mode="assist", repo=REPO, iid=42
    )
    return st, upstream, body


def command(st, run, node, action, **extra):
    step = run.steps[node]
    args = {
        "action": action,
        "node": node,
        "revision": run.revision,
        "recipient": step.recipient,
        "fields": step.fields,
    }
    return st.advance(st.cfg, run.id, StepCommand(**{**args, **extra}))


def execute(st, run, node, action="confirm_read"):
    pending = command(st, run, node, action)
    assert pending.state == "RUNNING"
    for _ in range(2):
        st.generate(st.cfg, run.id, node, pending.revision)
    return st.read(st.cfg, run.id)


def ready(st, body, key="sample"):
    run = st.start(st.cfg, body, key)
    run = execute(st, run, "jira")
    run = execute(st, run, "gitlab")
    assert "a" * 40 in run.steps["review"].output
    assert "MR 状态为 opened" in run.steps["plan"].output
    assert "hidden raw" not in run.model_dump_json()
    return submit(st, run, "review", "核对计划")


def test_read_approve_send_and_deduplicate(live):
    st, remote, body = live
    run = ready(st, body)
    assert len(remote.calls) == 2
    assert run.steps["approval"].status == "WAITING"
    with pytest.raises(Problem):
        submit(st, run, "approval", "批准")
    with pytest.raises(Problem):
        command(st, run, "approval", "approve", fields={"正文": "已改写"})
    with pytest.raises(Problem):
        command(st, run, "feishu", "send")
    run = command(st, run, "approval", "approve")
    assert len(remote.calls) == 2
    with pytest.raises(Problem):
        command(st, run, "feishu", "send", recipient="other")
    with pytest.raises(Problem):
        command(st, run, "feishu", "confirm_model")
    run = execute(st, run, "feishu", "send")
    assert run.state == "SAVED" and run.steps["feishu"].message_id == "om_example"
    assert "private-response" not in run.model_dump_json()
    assert [m for m, p in remote.calls] == ["GET", "GET", "GET", "GET", "POST", "POST", "GET"]
    assert json.loads(remote.messages[0]["content"]) == {"text": "FEL2WD-1\n核对计划"}
    again = command(st, ready(st, body, "another"), "approval", "approve")
    with pytest.raises(Problem):
        command(st, again, "feishu", "send")
    assert len(remote.messages) == 1


@pytest.mark.parametrize("error", ["timeout", "different_chat", "stale"])
def test_readback_can_only_reconcile(live, error):
    st, remote, body = live
    before = command(st, ready(st, body), "approval", "approve")
    remote.error = error
    if error == "different_chat":
        remote.reply_chat = "oc_other"
    if error == "stale":
        remote.issue["fields"]["summary"] = "已修改"
    run = execute(st, before, "feishu", "send")
    assert run.state == ("FAILED" if error == "stale" else "UNKNOWN")
    assert "private-response" not in run.model_dump_json()
    with pytest.raises(Problem):
        command(st, run, "feishu", "send")
    if error == "different_chat":
        remote.reply_chat = st.cfg.feishu_chat_id
        run = execute(st, run, "feishu", "reconcile")
        assert run.state == "SAVED"
    else:
        with pytest.raises(Problem):
            command(st, run, "feishu", "reconcile")
    assert len(remote.messages) == (0 if error == "stale" else 1)


def test_approval_expires_is_owner_bound_and_restart_requires_new_approval(live):
    from backend.inbox import read_inbox

    st, remote, body = live
    run = ready(st, body)
    with pytest.raises(Problem):
        st.read(st.cfg.model_copy(update={"operator": "另一个人"}), run.id)
    with st.db.transaction() as s:
        row = s.get(StudioRun, run.id)
        row.steps = {
            **row.steps,
            "approval": {**row.steps["approval"], "expires": "2022-01-01T00:00:00Z"},
        }
    assert read_inbox(st).entries[0].reason == "需重新审批"
    with pytest.raises(Problem):
        command(st, run, "approval", "approve")
    run = command(st, run, "approval", "renew")
    run = command(st, run, "approval", "approve")
    resumed = Studio(st.directory, st.transport)
    assert resumed.read(st.cfg, run.id).needs_approval
    with pytest.raises(Problem):
        command(resumed, run, "feishu", "send")
    run = command(resumed, run, "feishu", "renew")
    assert command(resumed, run, "approval", "reject").state == "CANCELLED"
    assert not remote.messages


@pytest.mark.parametrize(
    "case", ["iid", "url", "sha", "key", "redirect", "identity", "owner", "paused"]
)
def test_reject_mismatches(live, case):
    st, remote, body = live
    run = st.start(st.cfg, body, "key")
    assert not remote.calls
    if case == "iid":
        remote.mr["iid"] = 41
    if case == "url":
        remote.mr["web_url"] = "https://git.invalid/another/repo/-/merge_requests/42"
    if case == "sha":
        remote.mr["sha"] = "wrong"
    if case == "key":
        remote.mr["title"] = "FEL2WD-12"
    if case == "redirect":
        remote.error = "redirect"
    if case == "identity":
        remote.issue["id"] = "999"
    if case == "owner":
        remote.issue["fields"]["assignee"]["name"] = "nobody"
    if case == "paused":
        data = st.directory.read()
        data.paused_connections = ["gitlab"]
        st.directory.save(data)
        with pytest.raises(Problem):
            command(st, run, "gitlab", "confirm_read")
        assert not remote.calls
        return
    node = "jira" if case in ("owner", "identity", "redirect") else "gitlab"
    assert execute(st, run, node).state == "FAILED" and len(remote.calls) == 1


def test_closed_targets_and_idempotent_start(live):
    st, remote, body = live
    with pytest.raises(Problem):
        st.start(st.cfg, body.model_copy(update={"repo": "x/y"}), "x")
    st.start(st.cfg, body, "x")
    with pytest.raises(Problem):
        st.start(st.cfg, body.model_copy(update={"iid": 43}), "x")
    for key, value in [
        ("allowed_gitlab_projects", []),
        ("allowed_feishu_chats", []),
        ("feishu_send_enabled", False),
    ]:
        with pytest.raises(Problem):
            st.start(st.cfg.model_copy(update={key: value}), body, "y")
    assert not remote.calls


@pytest.mark.parametrize("case", ["missing_gate", "before_review", "join", "duplicate"])
def test_compiler_enforces_boundary(delivery, case):
    if case == "missing_gate":
        delivery.edges.remove(("review", "approval"))
        delivery.edges.append(("review", "feishu"))
    if case == "before_review":
        delivery.edges.append(("draft", "approval"))
    if case == "join":
        delivery.edges.append(("source", "plan"))
    if case == "duplicate":
        delivery.nodes.append(delivery.nodes[5].model_copy(update={"id": "second"}))
    with pytest.raises(Problem):
        compile_graph(delivery)


def test_simulate_conditions_and_refusal(delivery):
    walk = rehearse(
        Rehearsal(graph=delivery, sample="normal", answers={"review": "demo", "approval": "reject"})
    )
    assert walk.state == "CANCELLED" and walk.steps["plan"].status == "SKIPPED"
    assert walk.steps["feishu"].status == "CANCELLED"
    assert rehearse(Rehearsal(graph=delivery, sample="unknown")).state == "FAILED"


def test_new_head_after_approval_prevents_send(live):
    st, remote, body = live
    before = command(st, ready(st, body), "approval", "approve")
    remote.mr["sha"] = "c" * 40
    run = execute(st, before, "feishu", "send")
    assert (
        run.state == "FAILED" and "head SHA" in run.steps["feishu"].output and not remote.messages
    )
    # A failed preflight must not consume the idempotency key.
    remote.mr["sha"] = "a" * 40
    again = command(st, ready(st, body, "fresh"), "approval", "approve")
    assert execute(st, again, "feishu", "send").state == "SAVED"


def test_confirmed_model_sees_only_allowed_context(delivery, ledger, item):
    from tests.test_flows import external, reply

    sent = []

    def handle(req):
        sent.append(json.loads(json.loads(req.content)["messages"][-1]["content"]))
        return reply()

    f, _ = external(ledger, item, handle)
    st = Studio(f.directory, httpx.MockTransport(handle))
    next(n for n in delivery.nodes if n.kind == "plan").model = "auto"
    next(n for n in delivery.nodes if n.kind == "condition").rule = (
        "done" if item.category == "done" else "open"
    )
    t = publish(st, delivery)
    body = StartGraph(
        release=t.release_id, evidence=item.evidence_ref, mode="assist", repo=REPO, iid=42
    )
    r = st.start(st.cfg, body, "test")
    assert r.steps["plan"].status == "CONSENT" and not sent
    run = execute(st, r, "plan", "confirm_model")
    assert run.steps["review"].status == "WAITING"
    assert sent == [r.steps["plan"].fields]
    assert set(sent[0]) == {"类型", "状态分类", "优先级", "目标", "分析重点", "MR 状态"}
    assert sent[0]["MR 状态"] == "opened" and sent[0]["分析重点"] == "梳理进度"


def test_unknown_readback_after_catalog_edit_rechecks_policy_and_never_resends(live):
    st, remote, body = live
    before = command(st, ready(st, body), "approval", "approve")
    remote.reply_chat = "oc_other"
    run = execute(st, before, "feishu", "send")
    assert run.state == "UNKNOWN" and run.steps["feishu"].message_id
    data = st.directory.read()
    data.paused_connections = ["feishu"]
    data = st.directory.save(data)
    remote.reply_chat = st.cfg.feishu_chat_id
    with pytest.raises(Problem, match="暂停"):
        command(st, run, "feishu", "reconcile")
    data.paused_connections = []
    st.directory.save(data)
    with pytest.raises(Problem):
        command(st, run, "feishu", "send")
    assert execute(st, run, "feishu", "reconcile").state == "SAVED"
    assert len(remote.messages) == 1


@pytest.mark.parametrize("has_id", [True, False])
def test_inbox_approval_and_unknown_delivery_are_read_only(live, has_id):
    from backend.inbox import read_inbox

    st, remote, body = live
    run = ready(st, body)
    pending = read_inbox(st)
    assert pending.attention == 1 and pending.entries[0].reason == "待审批"
    assert pending.entries[0].expires
    approved = command(st, run, "approval", "approve")
    assert read_inbox(st).entries[0].action == "核对通知"
    assert read_inbox(Studio(st.directory, st.transport)).entries[0].reason == "需重新审批"
    assert not remote.messages
    if has_id:
        remote.reply_chat = "oc_other"
    else:
        remote.error = "timeout"
    unknown = execute(st, approved, "feishu", "send")
    assert unknown.state == "UNKNOWN"
    previous = list(remote.calls)
    for _ in range(2):
        result = read_inbox(st)
        assert result.entries[0].action == ("查看对账" if has_id else "人工核实")
        assert "om_example" not in result.model_dump_json()
    assert previous == remote.calls and len(remote.messages) == 1
    if has_id:
        remote.reply_chat = st.cfg.feishu_chat_id
        assert execute(st, unknown, "feishu", "reconcile").state == "SAVED"
        assert not read_inbox(st).total


def test_display_differences_do_not_break_feishu(live):
    st, remote, body = live
    run = command(st, ready(st, body), "approval", "approve")
    remote.issue["fields"]["created"] = (
        remote.issue["fields"]["created"].split(".")[0][:19] + "+0000"
    )
    remote.issue["fields"]["summary"] += " "
    remote.issue["id"] = 101
    assert execute(st, run, "feishu", "send").state == "SAVED"
    assert len(remote.messages) == 1


def test_stale_status_detail_refresh_and_restart(live):
    st, remote, body = live
    run = command(st, ready(st, body), "approval", "approve")
    remote.issue["fields"]["status"]["name"] = "已解决"
    failure = execute(st, run, "feishu", "send")
    failed = failure.steps["feishu"]
    assert failure.state == "FAILED" and failed.refreshable and "状态" in failed.output
    assert not remote.messages
    new = st.refresh_jira(st.cfg, body.evidence)
    assert new.case_id == run.item.case_id and new.evidence_ref != body.evidence
    assert new.status == "已解决" and st.read(st.cfg, run.id).item.status == "处理中"
    retry = st.start(st.cfg, body.model_copy(update={"evidence": new.evidence_ref}), "restart")
    assert retry.steps["approval"].status == "PENDING"
    assert execute(st, retry, "jira").steps["jira"].status == "DONE"
    assert not remote.messages


def test_refresh_revalidates_identity_and_pauses(live):
    st, remote, body = live
    remote.issue["id"] = "999"
    with pytest.raises(Problem):
        st.refresh_jira(st.cfg, body.evidence)
    config = st.directory.read()
    config.paused_connections = ["jira"]
    st.directory.save(config)
    with pytest.raises(Problem):
        st.refresh_jira(st.cfg, body.evidence)
    assert len(remote.calls) == 1


@pytest.mark.parametrize("changed", [False, True])
def test_manual_mr_no_text_reference_keeps_head_checks(live, changed):
    from backend.local import LocalSettings

    st, remote, body = live
    st.cfg = st.directory.cfg = LocalSettings(_env_file=None, **st.cfg.model_dump())
    remote.mr.update(title="修复页面", description=None)
    run = ready(st, body)
    assert run.steps["gitlab"].manual_mr and "手动指定" in run.steps["gitlab"].output
    run = command(st, run, "approval", "approve")
    if changed:
        remote.mr["sha"] = "d" * 40
    final = execute(st, run, "feishu", "send")
    assert final.state == ("FAILED" if changed else "SAVED")
    assert len(remote.messages) == (0 if changed else 1)


def test_batch_preserves_each_manual_mr_and_waits_for_consent(live):
    from backend.local import LocalSettings
    from backend.studio import BatchStart

    st, remote, body = live
    st.cfg = st.directory.cfg = LocalSettings(_env_file=None, **st.cfg.model_dump())
    remote.issue.update(id="102", key="FEL2WD-2")
    book = Ledger(st.db, st.cfg)
    query = book.command("start", "another-query", request(st.cfg))
    Worker(book, remote).tick()
    other = book.items(query.run_id).items[0]
    batch = BatchStart(
        release=body.release,
        mode=body.mode,
        items=[
            {"repo": REPO, "iid": 42, "evidence": body.evidence},
            {"repo": REPO, "iid": 77, "evidence": other.evidence_ref},
        ],
    )
    runs = st.batch_start(st.cfg, batch, "review-two")
    assert not remote.calls and not remote.messages
    for head, iid, key in zip(runs, [42, 77], ["FEL2WD-1", "FEL2WD-2"], strict=True):
        steps = st.read(st.cfg, head.id).steps
        assert steps["gitlab"].iid == iid and steps["gitlab"].fields["手动关联"] == key
        assert steps["jira"].status == steps["gitlab"].status == "CONSENT"
        assert steps["approval"].status == steps["feishu"].status == "PENDING"
