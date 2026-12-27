import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.api import create_app
from backend.contracts import Problem, Query
from backend.database import Experiment
from backend.domain import ReadFailure
from backend.evaluation import DEFAULTS, Evaluations, Sample, TrialRequest
from backend.preferences import Directory, validate
from backend.settings import Settings
from backend.sources import JiraCloudSource


def test_independent_local_results_replay_and_isolation(ledger):
    d = Directory(ledger.cfg, ledger.db)
    e = Evaluations(d)
    req = TrialRequest(models=["local", "lexicon"], samples=DEFAULTS, revision=0)
    row = e.submit(ledger.cfg, req, "trial-001")
    assert e.submit(ledger.cfg, req, "trial-001").id == row.id
    for body, key in [
        (req, "trial-002"),
        (req.model_copy(update={"models": ["local"]}), "trial-001"),
    ]:
        with pytest.raises(Problem) as exc:
            e.submit(ledger.cfg, body, key)
        assert exc.value.status == 409
    with pytest.raises(Problem):
        d.save(d.read())
    other = ledger.cfg.model_copy(update={"project": "DEMO"})
    assert not e.history(other)
    with pytest.raises(Problem) as exc:
        e.read(other, row.id, cancel=True)
    assert exc.value.status == 404
    assert e.tick()
    assert e.read(ledger.cfg, row.id).scores[0].accuracy is None
    for _ in range(23):
        assert e.tick()
    assert not e.tick()
    done = e.read(ledger.cfg, row.id)
    assert done.status == "SUCCEEDED"
    assert [(s.correct, s.accuracy, s.cost) for s in done.scores] == [(8, 66.7, 0), (11, 91.7, 0)]
    assert done.finished == done.total == 24
    assert len(e.history(ledger.cfg)) == 1
    assert e.submit(ledger.cfg, req, "trial-001").status == "SUCCEEDED"
    d.save(d.read())
    with pytest.raises(Problem) as outdated:
        e.submit(ledger.cfg, req, "trial-002")
    assert outdated.value.status == 409


def test_cancel_and_interrupted_call_never_replays(ledger):
    e = Evaluations(Directory(ledger.cfg, ledger.db))
    req = TrialRequest(models=["local"], samples=DEFAULTS, revision=0)
    row = e.submit(ledger.cfg, req, "trial-002")
    assert e.tick()
    cancelled = e.read(ledger.cfg, row.id, cancel=True)
    assert cancelled.finished == 1 and cancelled.status == "CANCELLED" and not e.tick()
    row = e.submit(ledger.cfg, req, "trial-003")
    with ledger.db.transaction() as s:
        run = s.get(Experiment, row.id)
        run.claim = "lost-worker"
        run.state = "RUNNING"
        run.updated = 0
    assert e.tick()
    assert e.read(ledger.cfg, row.id).status == "UNKNOWN"
    assert not e.tick()


@pytest.mark.parametrize(
    "question",
    ["  ", "请评审 MR", "修改代码", "看这个 https://example.org", "password=test", "a" * 26],
)
def test_sensitive_or_unsupported_samples_rejected(question):
    with pytest.raises(ValidationError):
        Sample(question=question, expected="unsupported")


def test_api_denies_unavailable_and_hides_input(ledger):
    url = "/api/v1/evaluations"
    with TestClient(create_app(ledger.cfg, ledger.db), base_url="http://localhost") as client:
        opt = client.get(url + "/options").json()
        assert [m["id"] for m in opt["candidates"] if not m["reason"]] == ["local", "lexicon"]
        body = {"models": ["kimi_plan"], "samples": opt["samples"], "revision": 0}
        assert client.post(url, json=body).status_code == 403
        headers = {"X-Seal-Client": "workspace", "Idempotency-Key": "trial-001"}
        assert client.post(url, json=body, headers=headers).status_code == 403
        body["samples"][0]["question"] = "token=synthetic"
        response = client.post(url, json=body, headers=headers)
        assert response.status_code == 422 and "synthetic" not in response.text
        assert client.get(url).json() == []


@pytest.mark.parametrize(
    "profile,provider,model",
    [
        ("DSH", "DSH", "flash-test"),
        ("kimi_plan", "kimi", "pro-test"),
        ("openai_gpt", "openai_gpt", "gpt-test"),
        ("gemini", "gemini", "gemini-demo"),
    ],
)
def test_remote_consent_blind_scoring_and_cost(ledger, profile, provider, model):
    cfg = Settings(
        _env_file=None,
        operator=ledger.cfg.operator,
        model_enabled=True,
        dsh_url="http://127.0.0.1:8822/v1",
        dsh_allow_loopback=True,
        dsh_model="flash-test",
        dsh_key="dummy",
        kimi_key="dummy",
        kimi_model="pro-test",
        gemini_model="gemini-demo",
        gemini_key="dummy",
        openai_model="gpt-test",
        openai_key="dummy",
    )
    d = Directory(cfg, ledger.db)
    cat = d.read()
    cat.projects[0].allow_remote = True
    m = next(m for m in cat.profiles if m.id == profile)
    m.input_price = 2
    m.output_price = 10
    cat = d.save(cat)
    calls = []

    def transport(request):
        obj = json.loads(request.content)
        if provider != "gemini":
            assert obj["model"] == model
        assert "expected" not in obj and "FEL2WD" not in request.content.decode()
        calls.append(obj)
        reply = '{"intent":"urgent"}'
        if provider == "gemini":
            assert request.url.path == "/v1beta/models/gemini-demo:generateContent"
            assert obj["contents"][0]["parts"] == [{"text": DEFAULTS[0].question}]
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {"finishReason": "STOP", "content": {"parts": [{"text": reply}]}}
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 100,
                        "candidatesTokenCount": 9,
                        "thoughtsTokenCount": 11,
                    },
                },
            )
        if provider == "openai_gpt":
            assert obj["input"] == DEFAULTS[0].question and not obj["store"]
            return httpx.Response(
                200,
                json={
                    "output": [
                        {"type": "message", "content": [{"type": "output_text", "text": reply}]}
                    ],
                    "usage": {"input_tokens": 100, "output_tokens": 20},
                },
            )
        assert request.url.path == "/v1/chat/completions"
        assert request.url.host == ("127.0.0.1" if provider == "DSH" else "api.moonshot.cn")
        assert obj["messages"][-1] == {"role": "user", "content": DEFAULTS[0].question}
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": reply}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            },
        )

    e = Evaluations(d, httpx.MockTransport(transport))
    req = TrialRequest(revision=cat.revision, models=[profile], samples=DEFAULTS[:1])
    for wrong in [{}, {profile: "wrong/model"}]:
        req.confirmed = wrong
        with pytest.raises(Problem) as exc:
            e.submit(cfg, req, "trial-001")
        assert exc.value.status == 409
    assert not calls
    req.confirmed = {profile: provider + "/" + model}
    row = e.submit(cfg, req, "trial-001")
    assert e.tick() and not e.tick()
    score = e.read(cfg, row.id).scores[0]
    assert score.correct == 1 and score.cost == 0.0004 and score.input_tokens == 100
    assert score.p95 == score.p50 and len(calls) == 1
    assert "dummy" not in e.read(cfg, row.id).model_dump_json()


def test_no_fallback_or_invented_usage(ledger):
    cfg = Settings(
        _env_file=None,
        operator=ledger.cfg.operator,
        model_enabled=True,
        kimi_key="dummy",
        kimi_model="mock",
    )
    d = Directory(cfg, ledger.db)
    data = d.read()
    data.projects[0].allow_remote = True
    d.save(data)
    calls = []

    def transport(req):
        calls.append(req)
        return httpx.Response(503, text="private diagnostic")

    e = Evaluations(d, httpx.MockTransport(transport))
    req = TrialRequest(
        revision=1,
        models=["kimi_plan", "local"],
        samples=DEFAULTS[:2],
        confirmed={"kimi_plan": "kimi/mock"},
    )
    row = e.submit(cfg, req, "trial-001")
    for _ in range(4):
        assert e.tick()
    row = e.read(cfg, row.id)
    assert row.status == "PARTIAL" and len(calls) == 1
    assert row.scores[0].failed == 2 and row.scores[1].failed == 0
    assert row.scores[0].cost is None and row.scores[0].input_tokens is None
    assert "private diagnostic" not in row.model_dump_json()


def test_repository_and_person_identity_validation(ledger):
    d = Directory(ledger.cfg, ledger.db)
    data = d.read()
    project = data.projects[0]
    assert project.bugfix_key == "FMS" and project.docs_repo == "project-hub/pof"
    project.members[0].feishu_open_id = "ou_example"
    project.members[0].gitlab_username = "test-user"
    d.save(data)
    assert d.read().projects[0].members[0].feishu_open_id == "ou_example"
    project.members[1].gitlab_username = "Test-User"
    with pytest.raises(Problem):
        validate(ledger.cfg, data)
    project.members[1].gitlab_username = ""
    project.code_repos = ["group/../other"]
    with pytest.raises(Problem):
        validate(ledger.cfg, data)


def test_only_opted_in_local_dsh_supports_http():
    for kw in [
        {"dsh_url": "http://127.0.0.1:8822/v1"},
        {"dsh_allow_loopback": True, "dsh_url": "http://127.0.0.1.evil.test:8822"},
        {"dsh_allow_loopback": True, "kimi_url": "http://127.0.0.1:9999"},
    ]:
        with pytest.raises(ValidationError):
            Settings(_env_file=None, model_enabled=True, **kw)


def test_dc_bearer_allowlist_page_drift():
    kw = {
        "mode": "jira",
        "jira_url": "https://jira.example.org",
        "jira_auth_mode": "bearer",
        "jira_people": {"sample": "示例"},
        "jira_kinds": {"1": "缺陷"},
        "jira_token": "dummy",
        "access_key": "local-fixture-only",
    }
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **kw)
    cfg = Settings(_env_file=None, allowed_jira_projects=["FEL2WD"], **kw)
    total = 2

    def transport(request):
        assert request.method == "GET" and request.url.path == "/rest/api/2/search"
        assert request.headers["authorization"] == "Bearer dummy"
        assert "nextPageToken" not in request.url.params
        start = int(request.url.params["startAt"])
        fields = {
            "assignee": {"name": "sample"},
            "summary": "示例事项",
            "project": {"key": "FEL2WD"},
            "issuetype": {"id": "1"},
            "created": "2026-12-15T10:00:00Z",
            "status": {"name": "Open", "statusCategory": {"key": "new"}},
        }
        return httpx.Response(
            200,
            json={
                "startAt": start,
                "total": total,
                "issues": [{"id": str(start + 1), "key": f"FEL2WD-{start + 1}", "fields": fields}],
            },
        )

    source = JiraCloudSource(cfg, httpx.MockTransport(transport))
    win = Query(start="2026-12-12", through="2026-12-15")
    page = source.fetch(win, None, 0)
    assert page.rows[0].fact.assignee == "示例" and page.cursor
    last = source.fetch(win, page.cursor, 0)
    assert last.cursor is None and last.rows[0].remote_id == "2"
    total = 3
    with pytest.raises(ReadFailure):
        source.fetch(win, page.cursor, 0)
