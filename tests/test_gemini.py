"""No live keys or requests. Exercise Gemini via the same permission and transport boundaries."""

import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend import gemini
from backend.api import create_app
from backend.assistant import ModelGateway
from backend.contracts import Problem, Question
from backend.database import Preferences
from backend.local import LocalConfig
from backend.preferences import Directory, Rule
from backend.routing import decide, routed_answer
from backend.settings import Settings
from backend.worker import Worker
from tests.test_configuration import request
from tests.test_local import HEADERS, ORIGIN, PASSWORD, change

KEY = "synthetic-example-key"


def test_catalogue_after_upgrade_and_deletion(ledger):
    cfg = Settings(_env_file=None, operator=ledger.cfg.operator, gemini_model="models/gemini-demo")
    directory = Directory(cfg, ledger.db)
    old = directory.read()
    old.profiles = [m for m in old.profiles if m.provider != "gemini"]
    old.rules = [Rule(project="*", task="jira.ask", order=["DSH", "local"])]
    old.revision = 1
    with ledger.db.transaction() as s:
        s.add(
            Preferences(
                owner=cfg.namespace,
                revision=1,
                document=old.model_dump(exclude={"schema_version"}),
                updated=time.time(),
            )
        )
    migrated = directory.read()
    assert migrated.rules == old.rules and migrated.projects == old.projects
    assert migrated.profiles[-1].model == "gemini-demo" and migrated.profiles[:-1] == old.profiles
    migrated.profiles.pop()
    directory.save(migrated)
    assert directory.read().profiles == old.profiles


@pytest.mark.parametrize(
    "value",
    [
        "../user",
        "gemini-foo/../other",
        "gemini-x?key=123",
        "models/",
        "gemini-x:generateContent",
        "https://bad.example/gemini-x",
    ],
)
def test_reject_path_injection(value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, gemini_models=[value])


def test_save_discover_and_revoke(ledger, tmp_path, monkeypatch):
    path = tmp_path / ".env"
    local = LocalConfig(path)
    local.apply(change(local, access_key=PASSWORD, model_enabled=True, gemini_key=KEY))
    local.activate()
    local = LocalConfig(path)
    assert "gemini_key" in local.view().saved
    assert KEY not in local.view().model_dump_json()
    cfg = local.boot()
    cfg.embedded_worker = cfg.seed = False
    app = create_app(cfg, ledger.db, local=local)
    requests = []

    def fake(client, url, **kwargs):
        assert url == gemini.MODELS
        assert kwargs["headers"] == {"x-goog-api-key": KEY}
        requests.append(dict(kwargs["params"]))

        def row(name, method="generateContent"):
            return {"name": "models/" + name, "supportedGenerationMethods": [method]}

        data = (
            {
                "models": [
                    row("gemini-demo"),
                    row("gemini-embed", "embedContent"),
                    row("gemini-x-image"),
                    row("../user"),
                ],
                "nextPageToken": "page2",
            }
            if len(requests) == 1
            else {"models": [row("gemini-demo"), row("gemini-alpha")]}
        )
        return httpx.Response(200, json=data, request=httpx.Request("GET", url))

    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 40001)) as browser:
        browser.auth = ("seal", PASSWORD)
        monkeypatch.setattr(httpx.Client, "get", fake)
        url = "/api/v1/local/models/gemini"
        assert browser.post(url, headers=HEADERS).json() == ["gemini-alpha", "gemini-demo"]
        assert requests == [{"pageSize": 1000}, {"pageSize": 1000, "pageToken": "page2"}]
        d = Directory(cfg, ledger.db)
        data = d.read()
        data.paused_connections = ["gemini"]
        d.save(data)
        assert browser.post(url, headers=HEADERS).status_code == 403
        assert len(requests) == 2
    local.apply(
        change(local, gemini_model="models/gemini-demo", gemini_models=["models/gemini-alpha"])
    )
    active = local.activate()
    view = Directory(active, ledger.db).view()
    assert view.allowed["gemini"] == ["gemini-alpha", "gemini-demo"] and view.connected["gemini"]
    assert KEY not in view.model_dump_json()
    assert view.catalog.profiles[-1].model == "gemini-demo"


def test_ask_authorization_payload_and_project_rule(ledger):
    cfg = Settings(
        _env_file=None,
        operator=ledger.cfg.operator,
        model_enabled=True,
        gemini_model="gemini-demo",
        gemini_key=KEY,
    )
    directory = Directory(cfg, ledger.db)
    data = directory.read()
    data.rules = [Rule(project="FEL2WD", task="jira.urgent", order=["gemini", "local"])]
    assert decide(cfg, data, cfg.project, "jira.urgent").selected == "local"
    data.projects[0].allow_remote = True
    data = directory.save(data)
    rid = ledger.command("start", "jira-gemini-test", request(cfg)).run_id
    worker = Worker(ledger)
    for _ in range(3):
        assert worker.tick()
    calls = []

    def handle(req):
        assert (
            req.method == "POST" and str(req.url) == gemini.MODELS + "/gemini-demo:generateContent"
        )
        assert req.headers["x-goog-api-key"] == KEY and "authorization" not in req.headers
        body = json.loads(req.content)
        assert body["contents"] == [{"role": "user", "parts": [{"text": "高优事项"}]}]
        assert body["generationConfig"]["responseMimeType"] == "application/json"
        assert "intent" in body["generationConfig"]["responseJsonSchema"]["required"]
        assert "systemInstruction" in body and b"FEL2WD" not in req.content
        calls.append(req.method)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {"thought": True, "text": "private"},
                                {"text": '{"intent":'},
                                {"text": '"urgent"}'},
                            ]
                        },
                    }
                ]
            },
        )

    def ask(revision):
        q = Question(question="高优事项", model="auto", confirmed_revision=revision)
        return routed_answer(directory, data, ledger, rid, q, httpx.MockTransport(handle))

    with pytest.raises(Problem):
        ask(None)
    assert calls == []
    result = ask(data.revision)
    assert result.model == "gemini" and len(result.evidence) == 4 and calls == ["POST"]
    assert "private" not in result.model_dump_json()
    assert decide(cfg, data, cfg.project, "mr.review", "gemini").selected is None


@pytest.mark.parametrize(
    "status,body,expected",
    [
        (302, {}, 502),
        (429, {}, 503),
        (403, {"error": {"message": KEY}}, 502),
        (200, {"promptFeedback": {"blockReason": "SAFETY"}}, 502),
        (
            200,
            {
                "candidates": [
                    {
                        "finishReason": "MAX_TOKENS",
                        "content": {"parts": [{"text": '{"intent":"todo"}'}]},
                    }
                ]
            },
            502,
        ),
        (
            200,
            {
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {"parts": [{"text": '{"intent":"delete"}'}]},
                    }
                ]
            },
            502,
        ),
    ],
)
def test_no_redirect_and_no_unsafe_output(status, body, expected):
    calls = []

    def handle(req):
        calls.append(str(req.url))
        return httpx.Response(status, json=body, headers={"Location": "https://elsewhere.invalid"})

    cfg = Settings(_env_file=None, model_enabled=True, gemini_key=KEY, gemini_model="gemini-test")
    gateway = ModelGateway(cfg, httpx.MockTransport(handle))
    with pytest.raises(Problem) as err:
        gateway.classify(Question(model="gemini", question="今天有多少？"))
    assert err.value.status == expected and KEY not in err.value.message
    assert calls == [gemini.MODELS + "/gemini-test:generateContent"]
