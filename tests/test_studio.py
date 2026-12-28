import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.api import create_app
from backend.contracts import Problem
from backend.database import StudioRun
from backend.graph import Graph, GraphNode, Rehearsal, compile_graph, rehearse
from backend.preferences import Directory
from backend.studio import SaveDraft, StartGraph, StepCommand, Studio
from tests.test_flows import external, reply


@pytest.fixture
def graph():
    example = json.loads(
        (Path(__file__).parents[1] / "docs/workflow-studio/Seal-risk-example.json").read_text()
    )
    return Graph(
        nodes=example["definition"]["nodes"],
        edges=example["definition"]["edges"],
        layout=example["layout"],
    )


@pytest.fixture
def studio(ledger):
    return Studio(Directory(ledger.cfg, ledger.db))


def publish(studio, g):
    draft = studio.save(studio.cfg, SaveDraft(name="现场跟进", graph=g, revision=0))
    return studio.publish(studio.cfg, draft.id, draft.revision)


def start(studio, t, item, mode="assist", key="studio-key"):
    return studio.start(
        studio.cfg, StartGraph(release=t.release_id, evidence=item.evidence_ref, mode=mode), key
    )


def submit(studio, run, node, text):
    return studio.advance(
        studio.cfg,
        run.id,
        StepCommand(action="submit", revision=run.revision, node=node, text=text),
    )


def insert(g, kind):
    g.nodes.append(
        GraphNode(
            id="extra", kind=kind, question="请补充日期" if kind == "ask" else None, name="额外步骤"
        )
    )
    a, b = ("facts", "firstRisk") if kind == "ask" else ("draft", "review")
    g.edges.remove((a, b))
    g.edges.extend([(a, "extra"), ("extra", b)])


def test_published_version_frozen_layout_only_and_revert(studio, graph, item):
    t = publish(studio, graph)
    first = start(studio, t, item)
    assert first.release.number == 1 and first.state == "WAITING"
    assert start(studio, t, item) == first
    with pytest.raises(Problem):
        start(studio, t, item, "manual")

    def save(rev):
        return studio.save(studio.cfg, SaveDraft(id=t.id, name=t.name, graph=graph, revision=rev))

    graph.layout["source"].x += 22
    d = save(t.revision)
    assert not d.changed and studio.publish(studio.cfg, d.id, d.revision).latest == 1
    with pytest.raises(Problem):
        save(t.revision)
    insert(graph, "edit")
    d = save(d.revision)
    newer = studio.publish(studio.cfg, d.id, d.revision)
    assert newer.latest == 2
    assert [v.number for v in studio.versions(studio.cfg, t.id)] == [2, 1]
    assert studio.read(studio.cfg, first.id) == first
    assert "额外步骤" in [
        n.name for n in start(studio, newer, item, key="second").release.graph.nodes
    ]
    final = submit(studio, first, "review", "本地终稿")
    assert final.state == "SAVED" and final.steps["draft"].output != final.steps["review"].output
    assert final.release.number == 1
    with pytest.raises(Problem):
        submit(studio, first, "review", "重复")
    assert len(studio.home(studio.cfg).history) == 2


def test_manual_checkpoint_and_resume(studio, graph, item):
    insert(graph, "ask")
    t = publish(studio, graph)
    r = start(studio, t, item, "manual")
    assert r.steps["facts"].status == r.steps["gaps"].status == "WAITING"
    with pytest.raises(Problem):
        submit(studio, r, "review", "跳过")
    half = submit(studio, r, "facts", "现状")
    assert half.steps["extra"].status == "WAITING"
    with pytest.raises(Problem):
        submit(studio, r, "extra", "过期")
    half = submit(studio, half, "extra", "日期待核对")
    studio = Studio(studio.directory)
    assert studio.read(studio.cfg, r.id) == half
    r = submit(studio, half, "gaps", "未知")
    assert "日期待核对" in r.steps["draft"].output
    r = submit(studio, r, "draft", "定稿前")
    assert r.steps["review"].output == "定稿前"
    assert submit(studio, r, "review", "保存").state == "SAVED"


def test_scoped_drafts_runs_and_releases(studio, graph, item):
    t = publish(studio, graph)
    r = start(studio, t, item)
    other = studio.cfg.model_copy(update={"operator": "someone-else"})
    for read, key in [(studio.versions, t.id), (studio.read, r.id)]:
        with pytest.raises(Problem) as e:
            read(other, key)
        assert e.value.status == 404
    with pytest.raises(Problem):
        studio.publish(other, t.id, t.revision)
    with pytest.raises(Problem):
        start(studio, t, item.model_copy(update={"evidence_ref": "f" * 32}))


@pytest.mark.parametrize("case", ["cycle", "bypass", "duplicate", "dangling", "multiple", "self"])
def test_invalid_can_save_but_not_publish(studio, graph, case):
    if case == "cycle":
        graph.edges.append(("firstRisk", "facts"))
    elif case == "bypass":
        graph.edges.append(("source", "review"))
    elif case == "multiple":
        graph.edges.append(("draft", "gaps"))
    elif case == "duplicate":
        graph.edges.append(graph.edges[0])
    elif case == "self":
        graph.edges.append(("firstRisk", "firstRisk"))
    else:
        graph.edges.pop()
    with pytest.raises(Problem):
        publish(studio, graph)
    assert studio.home(studio.cfg).templates[0].latest == 0
    with pytest.raises(Problem):
        compile_graph(graph)


def test_unknown_nodes_and_params_rejected(graph):
    for n in [
        {"id": "n", "kind": "shell", "name": "run"},
        {"id": "n", "name": "x", "kind": "check", "when": "all", "url": "remote"},
        {"id": "draft", "name": "x", "kind": "ask", "question": "x"},
    ]:
        with pytest.raises(ValidationError):
            GraphNode(**n)
    graph.nodes.pop()
    with pytest.raises(ValidationError):
        Graph.model_validate(graph.model_dump())


def test_rehearsal_and_condition(graph, studio):
    for sample, status in [("high", "DONE"), ("normal", "SKIPPED"), ("unknown", "FAILED")]:
        walk = rehearse(Rehearsal(graph=graph, sample=sample))
        assert walk.steps["firstRisk"].status == status
        assert ("优先核实交付阻塞" in walk.steps["draft"].output) == (sample == "high")
        assert walk.state == ("FAILED" if sample == "unknown" else "WAITING")
    assert studio.home(studio.cfg).history == []


@pytest.mark.parametrize("case", ["success", "timeout", "cancel", "changed", "lost"])
@pytest.mark.parametrize("model", ["DSH", "gemini"])
def test_remote_per_node_consent(studio, graph, item, ledger, case, model):
    calls = []

    def handle(req):
        data = json.loads(req.content)
        raw = (
            data["contents"][0]["parts"][0]["text"]
            if model == "gemini"
            else data["messages"][-1]["content"]
        )
        calls.append(json.loads(raw))
        if case == "timeout":
            raise httpx.ReadTimeout("timeout")
        if case == "cancel":
            studio.advance(studio.cfg, r.id, StepCommand(action="cancel", revision=r.revision))
        return reply(gemini=model == "gemini")

    f, _ = external(ledger, item, handle, model)
    studio = Studio(f.directory, httpx.MockTransport(handle))
    graph.nodes[3].model = "auto"
    t = publish(studio, graph)
    r = start(studio, t, item)
    step = r.steps["draft"]
    assert step.status == "CONSENT" and step.recipient and not calls
    cmd = StepCommand(
        action="confirm_model", node="draft", revision=r.revision, recipient=step.recipient
    )
    with pytest.raises(Problem):
        studio.advance(studio.cfg, r.id, cmd)
    cmd.fields = step.fields
    r = studio.advance(studio.cfg, r.id, cmd)
    with pytest.raises(Problem):
        studio.advance(studio.cfg, r.id, cmd)
    if case == "changed":
        d = studio.directory.read()
        d.projects[0].allow_remote = False
        studio.directory.save(d)
    if case == "lost":
        with ledger.db.transaction() as s:
            s.get(StudioRun, r.id).updated -= 160
    for _ in range(2):
        studio.generate(studio.cfg, r.id, "draft", r.revision)
    fresh = studio.read(studio.cfg, r.id)
    assert (
        fresh.state
        == {
            "success": "WAITING",
            "timeout": "UNKNOWN",
            "cancel": "CANCELLED",
            "changed": "FAILED",
            "lost": "UNKNOWN",
        }[case]
    )
    if case in ("changed", "lost"):
        assert not calls
    else:
        assert calls == [step.fields] and set(calls[0]) == {"类型", "优先级", "状态分类", "目标"}
    if case == "success":
        assert "何时反馈" in fresh.steps["review"].output


def test_api_lifecycle(ledger, graph, item):
    h = {"X-Seal-Client": "workspace", "Idempotency-Key": "test-studio-start"}
    with TestClient(
        create_app(ledger.cfg, ledger.db), base_url="http://localhost/api/v1/studio/"
    ) as c:
        assert c.post("drafts", json={}).status_code == 403
        v = c.post(
            "drafts", json={"name": "测试", "graph": graph.model_dump(), "revision": 0}, headers=h
        ).json()
        published = c.post(
            "templates/" + v["id"] + "/publish", json={"revision": v["revision"]}, headers=h
        ).json()
        z = c.post(
            "runs",
            json={
                "release": published["release_id"],
                "evidence": item.evidence_ref,
                "mode": "assist",
            },
            headers=h,
        )
        assert z.status_code == 201
        row = z.json()
        assert c.get("runs/" + row["id"]).json() == row
        assert (
            c.post(
                "runs/" + row["id"] + "/advance",
                json={"revision": row["revision"], "action": "cancel"},
                headers=h,
            ).json()["state"]
            == "CANCELLED"
        )


def test_concurrent_double_start_and_decision(studio, graph, item):
    from concurrent.futures import ThreadPoolExecutor

    t = publish(studio, graph)
    with ThreadPoolExecutor(2) as pool:
        runs = list(pool.map(lambda _: start(studio, t, item), range(2)))
        assert runs[0].id == runs[1].id

        def decide(text):
            try:
                return submit(studio, runs[0], "review", text).state
            except Problem as e:
                assert e.status == 409
                return "CONFLICT"

        assert sorted(pool.map(decide, ["第一个终稿", "第二个终稿"])) == ["CONFLICT", "SAVED"]
    assert len(studio.home(studio.cfg).history) == 1


def test_multiple_calls_require_separate_confirmation(ledger, item, graph):
    calls = []

    def handler(req):
        calls.append(json.loads(req.content))
        return reply()

    f, _ = external(ledger, item, handler)
    studio = Studio(f.directory, httpx.MockTransport(handler))
    graph.nodes[3].model = "auto"
    graph.nodes.append(GraphNode(id="planner", name="准备建议", kind="plan", model="DSH"))
    graph.edges.extend([("source", "planner"), ("planner", "draft")])
    t = publish(studio, graph)
    r = start(studio, t, item)
    for count, node_id in enumerate(("planner", "draft")):
        step = r.steps[node_id]
        assert step.status == "CONSENT" and len(calls) == count
        c = StepCommand(
            action="confirm_model",
            node=node_id,
            revision=r.revision,
            recipient=step.recipient,
            fields=step.fields,
        )
        running = studio.advance(studio.cfg, r.id, c)
        studio.generate(studio.cfg, r.id, node_id, running.revision)
        r = studio.read(studio.cfg, r.id)
    assert len(calls) == 2 and r.steps["review"].status == "WAITING"
    assert calls[0]["messages"][0] != calls[1]["messages"][0]
    assert "何时反馈" not in str(calls[1])
    assert item.key not in str(calls)


def test_deleted_template_retains_pending_and_immutable_history(studio, graph, item):
    t = publish(studio, graph)
    run = start(studio, t, item)
    with pytest.raises(Problem):
        studio.remove(studio.cfg, t.id, t.revision - 1)
    studio.remove(studio.cfg, t.id, t.revision)
    assert not studio.home(studio.cfg).templates
    assert studio.home(studio.cfg).history[0].id == run.id
    assert submit(studio, run, "review", "仍可定稿").state == "SAVED"
    with pytest.raises(Problem):
        start(studio, t, item, key="new-after-delete")
    with pytest.raises(Problem):
        studio.save(studio.cfg, SaveDraft(id=t.id, name="恢复", graph=graph, revision=t.revision))
    assert publish(studio, graph).id != t.id


def test_batch_atomic_receipt_and_independent_execution(studio, ledger, graph, item):
    from backend.studio import BatchStart

    t = publish(studio, graph)
    inputs = [{"evidence": i.evidence_ref} for i in ledger.items(item.run_id).items[:3]]

    def run(items, key="batch"):
        return studio.batch_start(
            studio.cfg, BatchStart(release=t.release_id, mode="assist", items=items), key
        )

    for bad in [inputs[:1] * 2, [inputs[0], {"evidence": "f" * 32}]]:
        with pytest.raises(Problem):
            run(bad)
        assert not studio.home(studio.cfg).history
    group = run(inputs)
    assert len(group) == 3 and len({r.batch for r in group}) == 1
    assert group == run(inputs)
    with pytest.raises(Problem):
        run(inputs[:2])
    assert len(studio.home(studio.cfg).history) == 3
    first = studio.read(studio.cfg, group[0].id)
    assert submit(studio, first, "review", "只确认第一项").state == "SAVED"
    assert studio.read(studio.cfg, group[1].id).state == "WAITING"


def test_source_and_review_only(studio, item):
    g = Graph(
        nodes=[{"kind": k, "id": k, "name": k} for k in ["source", "review"]],
        edges=[("source", "review")],
    )
    t = publish(studio, g)
    run = start(studio, t, item)
    assert run.steps["review"].status == "WAITING"
    assert submit(studio, run, "review", "手动记录").state == "SAVED"
