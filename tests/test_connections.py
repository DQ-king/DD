"""Synthetic endpoints only. A probe should never need a real credential."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select

from backend.api import create_app
from backend.connections import CheckRequest, Connections
from backend.contracts import Problem
from backend.database import ConnectionCheck
from backend.evaluation import options
from backend.preferences import Directory
from backend.routing import decide
from backend.settings import Settings

REPO = "project-code/pof/fms"
KEY = "synthetic-workspace-key"
SECRET = "synthetic-credential"
HEADERS = {"x-seal-client": "workspace", "Idempotency-Key": "check-00001"}


def ready(ledger, **kw):
    values = {
        "operator": ledger.cfg.operator,
        "access_key": KEY,
        "jira_url": "https://jira.example.org",
        "jira_token": SECRET,
        "mode": "jira",
        "jira_auth_mode": "bearer",
        "allowed_jira_projects": ["FEL2WD"],
        "jira_people": {"example": "测试"},
        "jira_kinds": {"1": "缺陷"},
        "gitlab_url": "https://git.example.org",
        "allowed_gitlab_projects": [REPO],
        "gitlab_token": SECRET,
        "feishu_app_id": "simulated-id",
        "feishu_app_secret": SECRET,
        "model_enabled": True,
        "openai_key": SECRET,
        "gemini_key": SECRET,
        "gemini_model": "gemini-demo",
        "openai_model": "demo-gpt",
        "dsh_key": SECRET,
        "dsh_model": "demo-dsh",
        "dsh_url": "http://127.0.0.1:8822/v1",
        "dsh_allow_loopback": True,
        "kimi_key": SECRET,
        "kimi_model": "demo-kimi",
        "seed": False,
        "embedded_worker": False,
    }
    cfg = Settings(_env_file=None, **{**values, **kw})
    d = Directory(cfg, ledger.db)
    data = d.read()
    data.projects[0].allow_remote = True
    data.projects.append(
        data.projects[0].model_copy(deep=True, update={"key": "TEST", "name": "演示项目"})
    )
    d.save(data)
    return d


def request(checks, service):
    item = next(c for c in checks.overview().services if c.id == service)
    return CheckRequest(snapshot=item.snapshot, target=item.targets[0].name, confirmed=True)


@pytest.mark.parametrize(
    "service", ["jira", "gitlab", "feishu", "openai_gpt", "DSH", "kimi", "gemini"]
)
def test_probe_traffic_and_redacted_evidence(ledger, service):
    d = ready(ledger)
    calls = []

    def sent(req):
        calls.append(req)
        if service == "feishu":
            assert (
                str(req.url)
                == "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
            )
            assert req.method == "POST" and json.loads(req.content) == {
                "app_id": "simulated-id",
                "app_secret": SECRET,
            }
            obj = {"code": 0, "tenant_access_token": "temporary-only", "expire": 3600}
        else:
            assert req.method == "GET" and not req.content
            if service == "gemini":
                assert req.headers["x-goog-api-key"] == SECRET
                assert "authorization" not in req.headers
                assert (
                    str(req.url)
                    == "https://generativelanguage.googleapis.com/v1beta/models/gemini-demo"
                )
                obj = {
                    "name": "models/gemini-demo",
                    "supportedGenerationMethods": ["generateContent"],
                }
            elif service == "gitlab":
                assert req.headers["PRIVATE-TOKEN"] == SECRET
                assert req.url.raw_path == b"/api/v4/projects/project-code%2Fpof%2Ffms"
                obj = {"id": 55, "path_with_namespace": REPO}
            else:
                assert req.headers["Authorization"] == "Bearer " + SECRET
                if service == "jira":
                    assert req.url.path == "/rest/api/2/mypermissions"
                    assert dict(req.url.params) == {
                        "projectKey": "FEL2WD",
                        "permissions": "BROWSE_PROJECTS",
                    }
                    obj = {"permissions": {"BROWSE_PROJECTS": {"havePermission": True}}}
                else:
                    expected = {
                        "openai_gpt": ("api.openai.com", "demo-gpt"),
                        "DSH": ("127.0.0.1", "demo-dsh"),
                        "kimi": ("api.moonshot.cn", "demo-kimi"),
                    }
                    site, model = expected[service]
                    assert req.url.host == site and req.url.path == "/v1/models"
                    obj = {"data": [{"id": model}, {"id": "hidden-model"}]}
        return httpx.Response(200, json={**obj, "private": "redacted-result"})

    checks = Connections(d, httpx.MockTransport(sent))
    body = request(checks, service)
    assert calls == []
    result = checks.check(service, body, "one-key")
    assert result.status == "VERIFIED" and result.duration_ms >= 0
    assert checks.check(service, body, "one-key").id == result.id
    assert len(calls) == 1
    view = checks.overview()
    assert view.history == [result]
    assert "TEST" in [t.name for t in view.services[0].targets]
    with d.db.session() as session:
        rows = session.scalars(
            select(ConnectionCheck).where(ConnectionCheck.scope == d.cfg.namespace)
        ).all()
        saved = str([vars(r) for r in rows])
    for private in [
        SECRET,
        KEY,
        "redacted-result",
        "temporary-only",
        "simulated-id",
        "hidden-model",
    ]:
        assert private not in saved + view.model_dump_json()
    fresh = Connections(d)
    assert request(fresh, service).snapshot != body.snapshot
    assert fresh.overview().history == [result]


@pytest.mark.parametrize(
    "service,status,obj,expected",
    [
        ("jira", 200, {"permissions": {"BROWSE_PROJECTS": {"havePermission": False}}}, "DENIED"),
        (
            "jira",
            200,
            {"permissions": {"BROWSE_PROJECTS": {"havePermission": "true"}}},
            "UNCONFIRMED",
        ),
        ("gitlab", 200, {"id": 55, "path_with_namespace": "private/other"}, "UNCONFIRMED"),
        ("feishu", 200, {"code": 123, "msg": SECRET}, "DENIED"),
        ("feishu", 200, {"code": 0}, "UNCONFIRMED"),
        ("DSH", 200, {"data": [{"id": "another"}]}, "UNCONFIRMED"),
        ("kimi", 200, {}, "UNCONFIRMED"),
        ("gitlab", 302, {}, "UNCONFIRMED"),
        ("openai_gpt", 403, {}, "DENIED"),
        ("gemini", 400, {"error": {"message": SECRET}}, "DENIED"),
        (
            "gemini",
            200,
            {"name": "models/gemini-other", "supportedGenerationMethods": ["generateContent"]},
            "UNCONFIRMED",
        ),
        (
            "gemini",
            200,
            {"name": "models/gemini-demo", "supportedGenerationMethods": ["embedContent"]},
            "UNCONFIRMED",
        ),
        ("DSH", 503, {}, "UNAVAILABLE"),
        ("jira", 0, {}, "UNKNOWN"),
    ],
)
def test_failure_does_not_follow_redirect_or_replay(ledger, service, status, obj, expected):
    d = ready(ledger)
    calls = []

    def send(req):
        calls.append(req)
        if not status:
            raise httpx.ReadTimeout(SECRET)
        return httpx.Response(
            status, json=obj, headers={"Location": "https://elsewhere.example.org"}
        )

    checks = Connections(d, httpx.MockTransport(send))
    body = request(checks, service)
    for _ in range(2):
        result = checks.check(service, body, "repeat")
        assert result.status == expected and SECRET not in result.model_dump_json()
    assert len(calls) == 1


def test_no_egress_to_unconfirmed_paused_or_unauthorized_targets(ledger):
    d = ready(ledger)
    checks = Connections(d, httpx.MockTransport(lambda req: pytest.fail("unexpected request")))
    jira = request(checks, "jira")
    with pytest.raises(Problem) as err:
        checks.check("jira", jira.model_copy(update={"target": "TEST"}), "other")
    assert err.value.status == 403
    body = request(checks, "gitlab")
    for changes in [
        {"confirmed": False},
        {"target": "project-hub/pof"},
        {"target": "https://elsewhere.example.org"},
    ]:
        with pytest.raises(Problem):
            checks.check("gitlab", body.model_copy(update=changes), "bad-key")
    data = d.read()
    data.paused_connections = ["gitlab", "DSH"]
    data = d.save(data)
    with pytest.raises(Problem) as err:
        checks.check("gitlab", body, "stale")
    assert err.value.status == 409
    for service in ("gitlab", "DSH"):
        with pytest.raises(Problem) as err:
            checks.check(service, request(checks, service), "nope")
        assert err.value.status == 403
    assert decide(d.cfg, data, "FEL2WD", "jira.ask", manual="DSH").selected is None
    assert decide(d.cfg, data, "TEST", "jira.ask", manual="DSH").selected is None
    assert "暂停" in next(
        c.reason for c in options(d.cfg, data, "FEL2WD").candidates if c.id == "DSH"
    )
    assert checks.overview().history == []


def test_api_confirmations_cloud_permissions_and_pause(ledger, monkeypatch):
    d = ready(ledger, jira_auth_mode="basic", jira_account="test@example.org")
    calls = []

    def fake_get(self, url, **kwargs):
        assert url == "https://jira.example.org/rest/api/3/mypermissions"
        assert kwargs["auth"] == ("test@example.org", SECRET)
        calls.append(url)
        return httpx.Response(
            200, json={"permissions": {"BROWSE_PROJECTS": {"havePermission": True}}}
        )

    monkeypatch.setattr(httpx.Client, "get", fake_get)
    with TestClient(create_app(d.cfg, d.db), base_url="http://localhost/api/v1/") as c:
        assert c.get("connections").status_code == 401
        auth = ("seal", KEY)
        res = c.get("connections", auth=auth)
        assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
        assert SECRET not in res.text
        jira = res.json()["services"][0]
        body = {"target": "FEL2WD", "confirmed": True, "snapshot": jira["snapshot"]}

        def post(url, body):
            return c.post(url, json=body, auth=auth, headers=HEADERS)

        path = "connections/jira/check"
        assert c.post(path, json=body, auth=auth).status_code == 403
        assert post(path, {**body, "url": "https://other.example.org"}).status_code == 422
        assert post(path, {**body, "confirmed": 1}).status_code == 422
        assert not calls
        assert post(path, body).json()["status"] == "VERIFIED"
        assert len(calls) == 1
        data = d.read()
        data.paused_connections = ["jira"]
        data = d.save(data)
        query = {
            "task": "jira.collect",
            "mode": "read_only",
            "scope": "uk_pof",
            "input": {"from": "2026-12-20", "through": "2026-12-20"},
        }
        assert post("runs", query).status_code == 403
        data.paused_connections = []
        d.save(data)
        assert post("runs", query).status_code == 202
        data = d.read()
        data.paused_connections = ["jira"]
        with pytest.raises(Problem):
            d.save(data)


@pytest.mark.parametrize(
    "url",
    [
        "http://git.example.org",
        "https://user:pass@example.org",
        "https://git.example.org/api",
        "https://git.example.org?key=foo",
    ],
)
def test_config_rejects_unsafe_gitlab_url(url):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, gitlab_url=url)
