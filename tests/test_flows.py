import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.api import create_app
from backend.contracts import Problem
from backend.database import IssueFlow
from backend.flows import FlowStart, FlowTransition, Workflows
from backend.preferences import Directory, Rule
from backend.settings import Settings
from backend.worker import Worker
from tests.test_configuration import request


def move(f, current, action, text=""):
    return f.advance(
        f.cfg, current.id, FlowTransition(version=current.version, action=action, text=text)
    )


def test_manual_join_and_saved_text_are_guarded(ledger, item):
    f = Workflows(Directory(ledger.cfg, ledger.db))
    body = FlowStart(evidence=item.evidence_ref, mode="manual", goal="diagnose", revision=0)
    first, send = f.start(f.cfg, body, "begin-manual")
    assert not send and first.state == "CHECKING" and list(first.times) == ["source"]
    with pytest.raises(Problem):
        move(f, first, "draft", "跳过核对")
    half = move(f, first, "gaps", "待核实环境")
    assert half.state == "CHECKING" and half.gaps == "待核实环境"
    assert f.start(f.cfg, body, "begin-manual") == (half, False)
    with pytest.raises(Problem):
        move(f, first, "facts", "旧版本")
    with pytest.raises(Problem):
        move(f, half, "gaps", "覆盖")
    both = move(f, half, "facts", "复现步骤已记录")
    assert both.state == "DRAFT" and not both.draft
    with pytest.raises(Problem):
        move(f, both, "save", "跳过草稿")
    review = move(f, both, "draft", "初稿")
    with pytest.raises(Problem):
        move(f, review, "save", "  ")
    saved = move(f, review, "save", "修改稿")
    assert saved.state == "SAVED" and saved.draft == "初稿" and saved.final == "修改稿"
    assert len(saved.times) == 5 and saved.item == item
    assert ledger.items(item.run_id).items[0] == item
    assert f.read(f.cfg, first.id) == saved
    with pytest.raises(Problem):
        move(f, saved, "cancel")
    with pytest.raises(Problem):
        f.start(f.cfg, body.model_copy(update={"goal": "follow"}), "begin-manual")
    other = f.cfg.model_copy(update={"project": "OTHER"})
    assert not f.history(other)
    for read, key in [(f.read, first.id), (f.options, item.evidence_ref)]:
        with pytest.raises(Problem) as err:
            read(other, key)
        assert err.value.status == 404


def test_incomplete_source_cannot_be_processed(ledger):
    rid = ledger.command("start", "sample-fetch", request(ledger.cfg)).run_id
    assert Worker(ledger).tick()
    evidence = ledger.items(rid).items[0].evidence_ref
    f = Workflows(Directory(ledger.cfg, ledger.db))
    assert not f.options(f.cfg, evidence).complete
    with pytest.raises(Problem) as err:
        f.start(
            f.cfg,
            FlowStart(evidence=evidence, mode="assist", goal="accept", revision=0),
            "incomplete",
        )
    assert err.value.status == 409 and not f.history(f.cfg)


def test_local_api_guards_and_recovery(ledger, item):
    with TestClient(create_app(ledger.cfg, ledger.db), base_url="http://localhost/api/v1/") as c:
        opts = c.get("flows/options", params={"evidence": item.evidence_ref}).json()
        headers = {"X-Seal-Client": "workspace", "Idempotency-Key": "start-local"}
        args = {
            "evidence": item.evidence_ref,
            "mode": "assist",
            "goal": "accept",
            "revision": opts["revision"],
            "model": "auto",
        }
        assert c.post("flows", json=args).status_code == 403
        bad = c.post("flows", json={**args, "brief": "token=example-private"}, headers=headers)
        assert bad.status_code == 422 and "example-private" not in bad.text
        assert c.post("flows", json={**args, "revision": 34}, headers=headers).status_code == 409
        assert c.post("flows", json={**args, "model": "DSH"}, headers=headers).status_code == 403
        created = c.post("flows", json=args, headers=headers)
        assert created.status_code == 201
        row = created.json()
        assert (
            row["engine"] == "本地规则" and row["state"] == "REVIEW" and "验证环境" in row["draft"]
        )
        assert c.post("flows", json=args, headers=headers).json() == row
        assert len(c.get("flows").json()) == 1
        url = "flows/" + row["id"]
        assert c.get(url).json() == row
        update = c.post(
            url + "/advance", json={"action": "cancel", "version": row["version"]}, headers=headers
        )
        assert update.json()["state"] == "CANCELLED"
        assert (
            c.post(
                url + "/advance", json={"action": "merge", "version": 2}, headers=headers
            ).status_code
            == 422
        )


def external(ledger, item, handler, model="DSH"):
    cfg = Settings(
        _env_file=None,
        operator=ledger.cfg.operator,
        model_enabled=True,
        dsh_model="demo-flash",
        dsh_key="synthetic",
        dsh_url="https://dsh.example.org/v1",
        openai_key="synthetic",
        openai_model="demo-gpt",
        gemini_key="synthetic",
        gemini_model="gemini-demo",
        kimi_model="demo-kimi",
        kimi_url="https://kimi.example.org/v1",
        kimi_key="synthetic",
    )
    directory = Directory(cfg, ledger.db)
    data = directory.read()
    data.projects[0].allow_remote = True
    data.rules = [Rule(task="issue.plan", project="*", order=[model, "local"])]
    directory.save(data)
    f = Workflows(directory, httpx.MockTransport(handler))
    opts = f.options(cfg, item.evidence_ref)
    assert opts.choices[0].id == "auto" and opts.choices[0].recipient
    body = FlowStart(
        evidence=item.evidence_ref,
        mode="assist",
        goal="diagnose",
        model="auto",
        brief="优先核实影响",
        revision=opts.revision,
        recipient=opts.choices[0].recipient,
    )
    return f, body


def reply(gpt=False, *, gemini=False):
    content = json.dumps({"steps": ["核对影响", "询问后续安排"], "questions": ["何时反馈？"]})
    if gemini:
        return httpx.Response(
            200,
            json={
                "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": content}]}}]
            },
        )
    return httpx.Response(
        200,
        json={
            "output": [{"type": "message", "content": [{"type": "output_text", "text": content}]}]
        }
        if gpt
        else {"choices": [{"message": {"content": content}}]},
    )


@pytest.mark.parametrize("model", ["DSH", "kimi_plan", "openai_gpt", "gemini"])
def test_remote_requires_consent_and_only_sends_confirmed_fields(ledger, item, model):
    calls = []

    def handle(req):
        data = json.loads(req.content)
        if model == "gemini":
            raw = data["contents"][0]["parts"][0]["text"]
            assert set(data["generationConfig"]["responseJsonSchema"]["required"]) == {
                "steps",
                "questions",
            }
        else:
            raw = data["input"] if model == "openai_gpt" else data["messages"][-1]["content"]
        calls.append(json.loads(raw))
        for value in (item.title, item.assignee, item.key, item.evidence_ref):
            assert value not in raw
        return reply(model == "openai_gpt", gemini=model == "gemini")

    f, body = external(ledger, item, handle, model)
    with pytest.raises(Problem):
        f.start(f.cfg, body.model_copy(update={"recipient": ""}), "test-consent")
    with pytest.raises(ValidationError):
        FlowStart.model_validate({**body.model_dump(), "mode": "manual"})
    row, dispatch = f.start(f.cfg, body, "test-consent")
    assert dispatch and row.state == "QUEUED"
    assert f.start(f.cfg, body, "test-consent") == (row, False)
    with pytest.raises(Problem):
        f.start(f.cfg, body, "another-attempt")
    f.generate(f.cfg, row.id)
    f.generate(f.cfg, row.id)
    assert calls == [
        {**f.options(f.cfg, item.evidence_ref).context, "目标": "梳理问题", "补充说明": body.brief}
    ]
    out = f.read(f.cfg, row.id)
    assert out.recipient == body.recipient and out.approved_context == calls[0]
    assert out.state == "REVIEW" and "何时反馈" in out.draft and not out.final


@pytest.mark.parametrize(
    "case,expected,n",
    [
        ("pause", "FAILED", 0),
        ("changed", "FAILED", 1),
        ("timeout", "UNKNOWN", 1),
        ("invalid", "FAILED", 1),
        ("cancel", "CANCELLED", 1),
        ("abandoned", "UNKNOWN", 0),
    ],
)
def test_no_replay_or_late_result(ledger, item, case, expected, n):
    calls = []

    def change_config():
        config = f.directory.read()
        config.projects[0].allow_remote = False
        f.directory.save(config)

    def handle(req):
        calls.append(req.url)
        if case == "timeout":
            raise httpx.ReadTimeout("no result")
        if case == "invalid":
            return httpx.Response(
                200, json={"choices": [{"message": {"content": '{"action":"merge"}'}}]}
            )
        if case == "changed":
            change_config()
        if case == "cancel":
            move(f, row, "cancel")
        return reply()

    f, body = external(ledger, item, handle)
    row, _ = f.start(f.cfg, body, "test-recovery")
    if case == "pause":
        change_config()
    if case == "abandoned":
        with ledger.db.transaction() as s:
            s.get(IssueFlow, row.id).updated -= 180
    f.generate(f.cfg, row.id)
    f.generate(f.cfg, row.id)
    check = f.read(f.cfg, row.id)
    assert not check.draft and check.state == expected and check.error
    assert len(calls) == n and f.history(f.cfg)[0].state == expected


def repeat_snapshot(ledger, item, *, changed=False):
    from backend.sources import FixtureSource

    class Requery(FixtureSource):
        def fetch(self, query, cursor, cutoff):
            page = super().fetch(query, cursor, cutoff)
            for row in page.rows:
                if changed and row.fact.key == item.key:
                    row.fact.title += "（补充信息）"
            return page

    rid = ledger.command("start", "new-query-" + str(changed), request(ledger.cfg)).run_id
    worker = Worker(ledger, Requery(ledger.cfg))
    while worker.tick():
        pass
    return next(i for i in ledger.items(rid).items if i.case_id == item.case_id)


def test_work_in_progress_follows_case_without_overwriting_evidence(ledger, item):
    f = Workflows(Directory(ledger.cfg, ledger.db))
    body = FlowStart(evidence=item.evidence_ref, mode="manual", goal="follow", revision=0)
    first, _ = f.start(f.cfg, body, "local-draft")
    second = repeat_snapshot(ledger, item)
    assert item.evidence_ref != second.evidence_ref
    resume = f.options(f.cfg, second.evidence_ref).pending
    assert resume and resume.id == first.id and resume.same_facts
    other = next(i for i in ledger.items(second.run_id).items if i.case_id != item.case_id)
    assert not f.options(f.cfg, other.evidence_ref).pending
    changed = repeat_snapshot(ledger, item, changed=True)
    old = f.options(f.cfg, changed.evidence_ref).pending
    assert old and old.id == first.id and not old.same_facts
    assert f.read(f.cfg, first.id).item == item
    move(f, first, "cancel")
    assert not f.options(f.cfg, second.evidence_ref).pending


def test_inflight_remote_draft_blocks_new_snapshot_of_same_case(ledger, item):
    f, body = external(ledger, item, lambda _: pytest.fail("no remote calls"))
    first, queued = f.start(f.cfg, body, "first-attempt")
    second = repeat_snapshot(ledger, item)
    assert queued and f.options(f.cfg, second.evidence_ref).pending.id == first.id
    with pytest.raises(Problem, match="正在生成建议"):
        f.start(f.cfg, body.model_copy(update={"evidence": second.evidence_ref}), "second-attempt")
    assert len(f.history(f.cfg)) == 1
