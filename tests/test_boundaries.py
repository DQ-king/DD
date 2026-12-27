import json
from datetime import datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.api import create_app
from backend.assistant import ModelGateway
from backend.contracts import Problem, Query, Question
from backend.domain import ReadFailure
from backend.settings import Settings
from backend.sources import JiraCloudSource

CLOUD = {
    "mode": "jira",
    "jira_url": "https://jira.example.org",
    "jira_account": "test@example.org",
    "jira_token": "synthetic-token",
    "access_key": "synthetic-access-pass",
    "jira_people": {"123:alpha-beta": "陈远"},
    "jira_kinds": {"1": "缺陷"},
}
WINDOW = Query(start="2026-12-10", through="2026-12-11")
CUTOFF = datetime.fromisoformat("2026-12-15T00:00:00Z").timestamp()


@pytest.mark.parametrize(
    "override",
    [
        {"jira_people": {}},
        {"jira_kinds": {}},
        {"access_key": ""},
        {"jira_url": "http://example.org"},
        {"jira_url": "https://user@foo.example.org"},
        {"jira_people": {'x" OR 1': "a"}},
        {"jira_kinds": {"1) OR": "x"}},
    ],
)
def test_never_empty_or_freeform(override):
    with pytest.raises(ValidationError) as context:
        Settings(_env_file=None, **{**CLOUD, **override})
    assert CLOUD["jira_token"] not in str(context.value)


def test_auth_headers(ledger):
    cfg = Settings(_env_file=None, **CLOUD, embedded_worker=False)
    with TestClient(create_app(cfg, ledger.db), base_url="http://localhost") as c:
        assert c.get("/api/v1/capabilities").status_code == 401
        auth = ("seal", CLOUD["access_key"])
        data = c.get("/api/v1/capabilities", auth=auth)
        assert data.status_code == 200 and data.json()["source"] == "jira"
        assert "synthetic" not in data.text and data.headers["cache-control"] == "no-store"
        assert c.post("/api/v1/runs", auth=auth, json={}).status_code == 403
        for origin in ["http://elsewhere", "https://localhost", "null"]:
            headers = {"Origin": origin, "X-Seal-Client": "workspace"}
            assert c.post("/api/v1/runs", headers=headers, auth=auth, json={}).status_code == 403
        assert c.get("/api/v1/runs", headers={"Host": "elsewhere"}, auth=auth).status_code == 400


def test_get_only_and_explicit_paging():
    def transport(req):
        assert req.method == "GET" and req.url.path == "/rest/api/3/search/jql"
        assert req.url.host == "jira.example.org" and "authorization" in req.headers
        jql = req.url.params["jql"]
        assert 'project = "FEL2WD"' in jql and 'assignee in ("123:alpha-beta")' in jql
        if "nextPageToken" not in req.url.params:
            return httpx.Response(200, json={"issues": [], "nextPageToken": "next"})
        assert req.url.params["nextPageToken"] == "next"
        fields = {
            "summary": "示例",
            "assignee": {"accountId": "123:alpha-beta"},
            "issuetype": {"id": "1"},
            "status": {"name": "Open", "statusCategory": {"key": "new"}},
            "project": {"key": "FEL2WD"},
            "created": "2026-12-11T10:00:00.000+0000",
            "priority": {"name": "High"},
        }
        return httpx.Response(
            200,
            json={"isLast": True, "issues": [{"id": "99", "key": "FEL2WD-11", "fields": fields}]},
        )

    source = JiraCloudSource(Settings(_env_file=None, **CLOUD), httpx.MockTransport(transport))
    token = source.fetch(WINDOW, None, CUTOFF).cursor
    last = source.fetch(WINDOW, token, CUTOFF)
    item = last.rows[0]
    assert item.remote_id == "99" and not last.cursor
    assert item.fact.rank == "high" and item.fact.url == "https://jira.example.org/browse/FEL2WD-11"


@pytest.mark.parametrize(
    ("status", "data", "retry"),
    [
        (302, {}, False),
        (403, {}, False),
        (429, {}, True),
        (503, {}, True),
        (200, {"issues": []}, False),
        (200, {"issues": [], "isLast": True, "nextPageToken": "next"}, False),
        (200, {"issues": [], "isLast": True, "warningMessages": ["hidden"]}, False),
    ],
)
def test_cloud_fails_closed(status, data, retry):
    calls = []

    def transport(req):
        calls.append(req)
        return httpx.Response(
            status,
            json={**data, "info": "synthetic-token"},
            headers={"Location": "https://redirect.invalid"},
        )

    source = JiraCloudSource(Settings(_env_file=None, **CLOUD), httpx.MockTransport(transport))
    with pytest.raises(ReadFailure) as exc:
        source.fetch(WINDOW, None, CUTOFF)
    assert (
        len(calls) == 1
        and "synthetic-token" not in exc.value.reason
        and exc.value.retryable is retry
    )


@pytest.mark.parametrize("model", ["openai_gpt", "DSH"])
def test_model_is_an_intent_classifier_only(model):
    cfg = Settings(
        _env_file=None,
        model_enabled=True,
        openai_key="provider-key",
        openai_model="testGPT",
        dsh_model="testDSH",
        dsh_url="https://dsh.example.org/chat/completions",
        dsh_key="provider-key",
    )
    result = {"intent": "urgent"}
    calls = []

    def transport(req):
        calls.append(req)
        data = json.loads(req.content)
        assert req.method == "POST" and "tool" not in data and "FEL2WD" not in str(data)
        text = json.dumps(result)
        if model == "openai_gpt":
            assert data["input"] == "哪些最紧急" and data["store"] is False
            return httpx.Response(
                200,
                json={
                    "output": [
                        {"type": "message", "content": [{"type": "output_text", "text": text}]}
                    ]
                },
            )
        assert data["messages"][1]["content"] == "哪些最紧急"
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})

    gateway = ModelGateway(cfg, httpx.MockTransport(transport))
    q = Question(question="哪些最紧急", model=model)
    assert gateway.classify(q) == "urgent"
    result.update({"tool": "merge"})
    with pytest.raises(Problem) as exc:
        gateway.classify(q)
    assert exc.value.status == 502
    with pytest.raises(Problem) as forbidden:
        ModelGateway(Settings(_env_file=None), httpx.MockTransport(transport)).classify(q)
    assert forbidden.value.status == 403 and len(calls) == 2
