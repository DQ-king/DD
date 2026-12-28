import json
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.api import create_app
from backend.contracts import Problem, Query, Question, RunRequest
from backend.preferences import Directory, Member, Project, Rule, scoped
from backend.routing import decide, routed_answer, task_for
from backend.settings import Settings
from backend.worker import Worker


def request(cfg):
    day = datetime.now(cfg.tz).date()
    return RunRequest(
        task="jira.collect",
        mode="read_only",
        scope="uk_pof",
        input=Query(start=day - timedelta(days=6), through=day),
    )


@pytest.fixture
def directory(ledger):
    return Directory(ledger.cfg, ledger.db)


def test_catalog_persistence_and_conflict(directory):
    old = directory.read()
    data = old.model_copy(deep=True)
    data.projects[0].name = "UK"
    assert directory.save(data).revision == 1
    with pytest.raises(Problem) as err:
        directory.save(old)
    assert err.value.status == 409
    assert Directory(directory.cfg, directory.db).read().projects[0].name == "UK"


def test_task_override_and_dry_run(directory):
    data = directory.read()
    data.rules = [
        Rule(project="*", task="jira.urgent", order=["DSH", "local"]),
        Rule(project="FEL2WD", task="jira.urgent", order=["openai_gpt", "DSH", "local"]),
    ]
    task = task_for("高优先级缺陷")
    assert task == "jira.urgent"

    def resolve(**kwargs):
        return decide(directory.cfg, data, "FEL2WD", task, **kwargs)

    assert resolve(assume_connected=True).selected == "local"
    data.projects[0].allow_remote = True
    assert resolve().selected == "local"
    assert resolve(assume_connected=True).selected == "openai_gpt"
    assert resolve(assume_connected=True, down=["openai_gpt"]).selected == "DSH"
    data.rules.pop()
    assert resolve(assume_connected=True).selected == "DSH"
    assert resolve(manual="local").selected == "local"
    assert directory.read().rules == []


@pytest.mark.parametrize("task", ["jira.collect", "mr.review", "code.edit"])
def test_locked_policies(directory, task):
    data = directory.read()
    plan = decide(directory.cfg, data, "FEL2WD", task, "DSH", assume_connected=True)
    assert plan.selected == ("local" if task == "jira.collect" else None)
    assert not plan.external
    data.rules = [Rule(project="*", task=task, order=["DSH"])]
    with pytest.raises(Problem):
        directory.save(data)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("请 Review 一下这个 MR", "mr.review"),
        ("请帮我修改这些代码", "code.edit"),
        ("MR 评审进展", "mr.review"),
    ],
)
def test_code_requests_never_go_to_general_models(directory, question, expected):
    data = directory.read()
    data.projects[0].allow_remote = True
    assert task_for(question) == expected
    choice = decide(
        directory.cfg, data, "FEL2WD", task_for(question), "openai_gpt", assume_connected=True
    )
    assert choice.selected is None and choice.external == []


def test_unsupported_or_ambiguous_policy(directory):
    for order in [["kimi_pro"], ["local", "local"], ["arbitrary"]]:
        data = directory.read()
        data.rules = [Rule(project="*", task="daily", order=order)]
        with pytest.raises(Problem):
            directory.save(data)
    data = directory.read()
    data.projects[0].members.append(data.projects[0].members[0])
    with pytest.raises(Problem):
        directory.save(data)


def test_member_change_and_live_roles(ledger, directory):
    data = directory.read()
    ledger.command("start", "membership-1", request(ledger.cfg))
    data.projects[0].members.pop()
    with pytest.raises(Problem) as err:
        directory.save(data)
    assert err.value.status == 409
    cfg = Settings(
        _env_file=None,
        mode="jira",
        jira_people={"lin": "林夏"},
        jira_kinds={"1": "缺陷"},
        jira_account="test@example.org",
        jira_url="https://example.org",
        jira_token="fixture",
        access_key="fake-access-pass-1234",
    )
    with pytest.raises(Problem):
        scoped(cfg, data.projects[0])
    draft = Project(
        key="MEX",
        name="另一个项目",
        allow_remote=False,
        members=[Member(account="x", name="甲", role="测试")],
    )
    assert scoped(cfg, draft).mode == "jira"
    assert not scoped(cfg, draft).people


def test_project_scope_and_worker(ledger, directory):
    app = create_app(ledger.cfg, ledger.db)
    headers = {"x-seal-client": "workspace", "Idempotency-Key": "demo-primary"}
    with TestClient(app, base_url="http://localhost/api/v1/", headers=headers) as client:
        catalog = client.get("settings").json()["catalog"]
        catalog["projects"].append(
            {
                "name": "项目乙",
                "key": "MX",
                "allow_remote": False,
                "members": [{"name": "甲", "role": "协调人", "account": "alice"}],
            }
        )
        assert client.post("settings", json=catalog).status_code == 200
        assert client.get("capabilities?project=MX").json()["people"] == {"alice": "甲"}
        body = request(ledger.cfg).model_dump(mode="json", by_alias=True)
        assert client.post("runs?project=MX", json=body).status_code == 403
        body["scope"] = "MX"
        rid = client.post("runs?project=MX", json=body).json()["run_id"]
        for _ in range(3):
            assert app.state.worker.dispatch()
        url = "runs/" + rid
        assert client.get(url).status_code == 404
        items = client.get(url + "/items?project=MX").json()["items"]
        assert len(items) == 24
        assert all(i["key"].startswith("MX-") and i["assignee"] == "甲" for i in items)
        ans = client.post(
            url + "/ask?project=MX", json={"question": items[0]["key"], "model": "auto"}
        ).json()
        assert ans["model"] == "local" and len(ans["evidence"]) == 1
        assert not ledger.history()
        assert client.get("runs?project=BAD").status_code == 403


@pytest.mark.parametrize(
    ("code", "expected"), [(429, "DSH"), (503, "DSH"), (403, None), (200, None)]
)
def test_runtime_failover_only_on_transient_errors(ledger, code, expected):
    cfg = Settings(
        _env_file=None,
        operator=ledger.cfg.operator,
        model_enabled=True,
        openai_key="fake-key",
        openai_model="model-a",
        dsh_key="fake-key",
        dsh_url="https://dsh.example.org/chat",
        dsh_model="model-b",
    )
    directory = Directory(cfg, ledger.db)
    draft = directory.read()
    draft.projects[0].allow_remote = True
    draft.rules = [Rule(project="*", task="jira.ask", order=["openai_gpt", "DSH", "local"])]
    data = directory.save(draft)
    rid = ledger.command("start", "run-fallback", request(cfg)).run_id
    worker = Worker(ledger)
    for _ in range(3):
        assert worker.tick()
    calls = []

    def handle(req):
        assert b"FEL2WD" not in req.content
        calls.append(json.loads(req.content)["model"])
        if len(calls) == 1:
            return httpx.Response(code, json={"bad": "invalid"})
        return httpx.Response(
            200, json={"choices": [{"message": {"content": '{"intent":"urgent"}'}}]}
        )

    def ask(rev):
        q = Question(question="高优事项", model="auto", confirmed_revision=rev)
        return routed_answer(directory, data, ledger, rid, q, httpx.MockTransport(handle))

    with pytest.raises(Problem):
        ask(0)
    assert not calls
    if expected:
        result = ask(data.revision)
        assert result.model == expected and len(result.evidence) == 4
        assert calls == ["model-a", "model-b"]
    else:
        with pytest.raises(Problem):
            ask(data.revision)
        assert calls == ["model-a"]
    assert "fake-key" not in directory.view().model_dump_json()


def test_ask_rejects_mismatched_issue_scope_before_classification(ledger, item, monkeypatch):
    from backend.assistant import ModelGateway

    with TestClient(create_app(ledger.cfg, ledger.db), base_url="http://localhost/api/v1/") as c:
        headers = {"X-Seal-Client": "workspace"}
        endpoint = f"runs/{item.run_id}/ask"
        key = item.key.lower()
        answer = c.post(endpoint, json={"question": f"请看{key}的情况"}, headers=headers).json()
        assert [f["key"] for f in answer["evidence"]] == [item.key]
        monkeypatch.setattr(ModelGateway, "classify", lambda *_: pytest.fail("wrong scope"))
        for question in ("查一下mex-123的进展", f"{key} 和 MEX-42", f"{key} 和 FEL2WD-44 的情况"):
            for path in ("routing/question", endpoint):
                response = c.post(path, json={"question": question}, headers=headers)
                assert response.status_code == 422
                assert "项目" in response.text or "分开提问" in response.text


def test_today_needs_a_snapshot_covering_today(ledger, directory):
    day = datetime.now(ledger.cfg.tz).date()
    for offset in (0, 1):
        start = day - timedelta(days=offset)
        body = request(ledger.cfg)
        body.input = Query(start=start, through=start)
        rid = ledger.command("start", "window-" + str(offset), body).run_id
        worker = Worker(ledger)
        while worker.tick():
            pass
        q = Question(question="今天新增了什么？")
        if not offset:
            result = routed_answer(directory, directory.read(), ledger, rid, q)
            assert "今天截至" in result.answer and len(result.evidence) == 5
        else:
            with pytest.raises(Problem, match="未覆盖今天"):
                routed_answer(directory, directory.read(), ledger, rid, q)


def test_empty_cancelled_query_cannot_be_reported_as_zero(ledger, directory):
    rid = ledger.command("start", "cancelled-run", request(ledger.cfg)).run_id
    ledger.command("cancel", "cancel-query", rid=rid)
    with pytest.raises(Problem, match="没有可核实的数据"):
        routed_answer(directory, directory.read(), ledger, rid, Question(question="汇总项目进展"))
