"""Jira Data Center acceptance run. Synthetic requests only."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select

from backend.api import create_app
from backend.contracts import Problem
from backend.database import Case, IssueFlow
from backend.ledger import Ledger
from backend.pof import PROJECT, accept, discover
from backend.preferences import Directory
from start_pof import with_team_models


def test_team_model_opt_in_loads_only_gateway_fields(ledger, tmp_path, monkeypatch):
    site = Site(ledger.cfg.operator)
    cfg = site.setup(ledger.cfg.database_url)
    models_file = tmp_path / ".env"
    models_file.write_text(
        "SEAL_MODEL_ENABLED=true\nSEAL_DSH_URL=http://127.0.0.1:8822/v1\n"
        "SEAL_DSH_ALLOW_LOOPBACK=true\nSEAL_DSH_MODEL=mock-flash\nSEAL_DSH_KEY=fake-dsh\n"
        "SEAL_GEMINI_KEY=fake-gemini\nSEAL_GEMINI_MODEL=gemini-demo\n"
        "SEAL_KIMI_KEY=fake-kimi\nSEAL_KIMI_MODEL=mock-plan\n"
        'SEAL_OPENAI_MODELS=["mock-responses"]\nSEAL_OPENAI_KEY=file-key\n'
        "SEAL_FEISHU_SEND_ENABLED=true\nSEAL_JIRA_URL=https://wrong.invalid\n"
        "SEAL_DATABASE_URL=other-db\n",
        encoding="utf-8-sig",
    )
    monkeypatch.setenv("SEAL_OPENAI_KEY", "process-key")
    combined = with_team_models(cfg, models_file)
    assert not cfg.model_enabled and not cfg.dsh_key
    assert combined.model_enabled and combined.dsh_allow_loopback
    assert (
        combined.gemini_key.get_secret_value() == "fake-gemini"
        and combined.gemini_model == "gemini-demo"
    )
    assert combined.openai_models == ["mock-responses"]
    assert combined.openai_key.get_secret_value() == "process-key"
    assert combined.dsh_key.get_secret_value() == "fake-dsh"
    assert combined.kimi_key.get_secret_value() == "fake-kimi"
    assert not combined.feishu_send_enabled
    assert combined.database_url == cfg.database_url and combined.jira_url == cfg.jira_url
    assert combined.namespace == cfg.namespace and combined._pilot_from == cfg._pilot_from
    models_file.write_text("SEAL_MODEL_ENABLED=true\nSEAL_DSH_URL=http://wrong.invalid\n")
    with pytest.raises(Problem, match="模型配置"):
        with_team_models(cfg, models_file)


class Site:
    def __init__(self, account="demo.user", scenario="ok"):
        self.account = account
        self.scenario = scenario
        self.requests = []
        self.searches = 0
        self.created = (datetime.now(UTC) - timedelta(minutes=6)).isoformat()
        self.transport = httpx.MockTransport(self.respond)

    def issue(self, identifier, priority):
        state = "done" if self.scenario == "closed" else "indeterminate"
        return {
            "id": str(identifier),
            "key": f"FEL2WD-{identifier}",
            "fields": {
                "summary": "核验样本 " + str(identifier),
                "assignee": {"name": self.account},
                "created": self.created,
                "issuetype": {"id": "101"},
                "project": {"key": "FEL2WD"},
                "status": {
                    "name": "已完成" if state == "done" else "进行中",
                    "statusCategory": {"key": state},
                },
                "priority": {"name": priority},
            },
        }

    def respond(self, req):
        assert req.method == "GET" and req.url.host == "jira.westwell-lab.com"
        assert req.headers["authorization"] == "Bearer fake-only"
        path = req.url.path.removeprefix("/rest/api/2/")
        self.requests.append(path)
        if path == "myself":
            if self.scenario == "redirect":
                return httpx.Response(302, headers={"location": "https://example.invalid/"})
            if self.scenario == "proxy":
                raise httpx.ProxyError("sensitive upstream")
            result = {
                "active": True,
                "name": self.account,
                "displayName": "示例用户",
                "timeZone": "Asia/Shanghai",
            }
        elif path == "mypermissions":
            assert req.url.params["projectKey"] == "FEL2WD"
            result = {
                "permissions": {"BROWSE_PROJECTS": {"havePermission": self.scenario != "denied"}}
            }
        elif path == "project/FEL2WD":
            result = {
                "key": "OTHER" if self.scenario == "wrong" else PROJECT,
                "issueTypes": [
                    {"id": "101", "name": "Bug", "subtask": False},
                    {"id": "102", "name": "Task", "subtask": True},
                    {"id": "103", "name": "Epic", "subtask": False},
                ],
            }
        elif path == "search":
            self.searches += 1
            assert f'assignee in ("{self.account}")' in req.url.params["jql"]
            assert "issuetype in (101)" in req.url.params["jql"]
            assert req.url.params["jql"].startswith('project = "FEL2WD"')
            issues = [self.issue(10, "Low"), self.issue(11, "High")]
            if self.scenario == "empty":
                issues = []
            if self.scenario == "changed" and self.searches == 2:
                issues[0]["fields"]["summary"] = "内容已变化"
            if self.scenario == "assignee":
                issues[0]["fields"]["assignee"]["name"] = "other"
            if self.scenario == "other-project":
                issues[0]["fields"]["project"]["key"] = "OTHER"
            if self.scenario == "old":
                for issue in issues:
                    issue["fields"]["created"] = "2026-12-09T23:59:59Z"
            result = {"startAt": 0, "total": len(issues), "issues": issues}
        elif path == "issue/FEL2WD-11":
            result = self.issue(11, "High")
            if self.scenario == "drift":
                result["id"] = "404"
        else:
            raise AssertionError(path)
        return httpx.Response(200, json=result)

    def setup(self, url, types=()):
        return discover(
            SecretStr("fake-only"), SecretStr("local-test-password"), url, types, self.transport
        )


def test_scope_auth_readback_and_repeated_start(ledger, monkeypatch):
    monkeypatch.setenv("SEAL_MODEL_ENABLED", "true")
    monkeypatch.setenv("SEAL_FEISHU_SEND_ENABLED", "true")
    monkeypatch.setenv("SEAL_GITLAB_TOKEN", "must-not-be-loaded")
    site = Site(ledger.cfg.operator)
    cfg = site.setup(ledger.cfg.database_url)
    assert cfg.people == {site.account: "示例用户"} and cfg.kinds == {"101": "Bug"}
    assert not cfg.model_enabled and not cfg.feishu_send_enabled and not cfg.gitlab_token
    report = accept(cfg, ledger.db, site.transport)
    assert report.count == 2 and report.sample == "FEL2WD-11" and report.flow
    assert site.requests == [
        "myself",
        "mypermissions",
        "project/FEL2WD",
        "search",
        "search",
        "issue/FEL2WD-11",
    ]
    assert accept(cfg, ledger.db, site.transport).flow == report.flow
    with ledger.db.session() as s:
        assert (
            s.scalar(select(func.count()).select_from(Case).where(Case.scope == cfg.namespace)) == 2
        )
    assert Ledger(ledger.db, cfg).snapshot(report.run).counts.first_seen == 0
    cfg.embedded_worker = False
    with TestClient(
        create_app(cfg, ledger.db, pilot=report), base_url="http://localhost"
    ) as client:
        assert client.get("/api/v1/capabilities").status_code == 401
        client.auth = ("seal", "local-test-password")
        response = client.get("/api/v1/capabilities")
        assert response.status_code == 200 and response.json()["source"] == "jira"
        assert (
            response.json()["pilot"]["sample"] == report.sample and "fake-only" not in response.text
        )
        flow = client.get("/api/v1/flows/" + report.flow).json()
        assert (
            flow["state"] == "REVIEW" and flow["recipient"] == "" and report.sample in flow["facts"]
        )
        bad = client.post(
            "/api/v1/runs",
            headers={"X-Seal-Client": "workspace", "Idempotency-Key": "pof-test-001"},
            json={
                "mode": "read_only",
                "task": "jira.collect",
                "scope": "uk_pof",
                "input": {"from": "2026-12-09", "through": "2026-12-09"},
            },
        )
        assert bad.status_code == 403


@pytest.mark.parametrize("case", ["redirect", "proxy", "denied", "wrong"])
def test_metadata_denied(ledger, case):
    site = Site(ledger.cfg.operator, case)
    with pytest.raises(Problem) as err:
        site.setup(ledger.cfg.database_url)
    assert "search" not in site.requests
    assert "sensitive upstream" not in err.value.message


@pytest.mark.parametrize("case", ["changed", "assignee", "other-project", "drift", "paused"])
def test_no_unsafe_drafts(ledger, case):
    site = Site(ledger.cfg.operator, case)
    cfg = site.setup(ledger.cfg.database_url)
    if case == "paused":
        directory = Directory(cfg, ledger.db)
        catalog = directory.read()
        catalog.paused_connections = ["jira"]
        directory.save(catalog)
    with pytest.raises(Problem):
        accept(cfg, ledger.db, site.transport)
    if case == "paused":
        assert site.searches == 0
    with ledger.db.session() as s:
        assert not s.scalar(select(IssueFlow).where(IssueFlow.scope == cfg.namespace))


@pytest.mark.parametrize("case", ["empty", "old", "closed"])
def test_no_open_items(ledger, case):
    site = Site(ledger.cfg.operator, case)
    cfg = site.setup(ledger.cfg.database_url)
    report = accept(cfg, ledger.db, site.transport)
    assert report.count == (2 if case == "closed" else 0)
    assert bool(report.sample) == (case == "closed")
    assert not report.flow


def test_types_must_exist_and_be_top_level(ledger):
    site = Site(ledger.cfg.operator)
    for types in (["101", "102"], ["999"]):
        with pytest.raises(Problem):
            site.setup(ledger.cfg.database_url, types)
    assert site.setup(ledger.cfg.database_url, ["103"]).kinds == {"103": "Epic"}
