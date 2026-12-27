"""Regression tests for the single local entry point and private configuration."""

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api import create_app
from backend.contracts import Problem
from backend.local import LocalConfig, LocalEdit, preload, prepare
from backend.pof import configure_team
from backend.preferences import Directory
from tests.test_roster import TeamSite

PASSWORD = "test-workspace-password"
ORIGIN = "http://127.0.0.1:3000"
HEADERS = {"origin": ORIGIN, "X-Seal-Client": "workspace"}


def change(local, **values):
    return LocalEdit(revision=local.revision, changes=values)


def test_legacy_team_preserved_with_models_and_integrations(ledger, tmp_path):
    site = TeamSite(ledger.cfg.operator)
    old = site.setup(ledger.cfg.database_url)
    configure_team(old, ledger.db, transport=site.transport)
    directory = Directory(old, ledger.db)
    catalog = directory.read()
    catalog.projects[0].allow_remote = True
    catalog.projects[0].name = "之前保存的项目"
    directory.save(catalog)
    file = tmp_path / ".env"
    file.write_text(
        "# keep\nSEAL_DATABASE_URL=" + ledger.cfg.database_url + "\nUNRELATED=original\n"
    )
    local = LocalConfig(file)
    local.apply(
        change(
            local,
            access_key=PASSWORD,
            pof_team=True,
            jira_token="fake-only",
            feishu_app_id="mock-id",
            feishu_app_secret="secret-keep",
            feishu_send_enabled=True,
            feishu_chat_id="oc_abc",
            allowed_feishu_chats=["oc_abc"],
            feishu_chat_name="模拟群",
            model_enabled=True,
            dsh_allow_loopback=True,
            dsh_key="fake-dsh",
            dsh_model="mock",
            dsh_url="http://127.0.0.1:8822/v1",
            gitlab_token="fake-gitlab",
        ),
        site.transport,
    )
    assert local.activate().namespace == old.namespace
    reloaded = LocalConfig(file)
    cfg = prepare(reloaded.base, site.transport)
    preload(cfg, ledger.db, site.transport)
    view = Directory(cfg, ledger.db).view()
    assert view.team and view.catalog.projects[0].name == "之前保存的项目"
    assert view.roster.issues == 2 and view.catalog.projects[0].allow_remote
    assert cfg.allowed_gitlab_projects == old.allowed_gitlab_projects
    assert cfg.gitlab_token and cfg.feishu_send_enabled and cfg.model_enabled
    assert view.connected["DSH"] and view.allowed["DSH"] == ["mock"]
    assert "secret-keep" not in reloaded.view().model_dump_json()
    if os.name == "posix":
        assert file.stat().st_mode & 0o077 == 0
    assert file.read_text().startswith("# keep\nSEAL_DATABASE_URL=")
    assert "UNRELATED=original" in file.read_text()


def test_invalid_updates_and_races_preserve_previous_file(tmp_path):
    file = tmp_path / ".env"
    initial = f"SEAL_ACCESS_KEY={PASSWORD}\nSEAL_KIMI_KEY=credential\n"
    file.write_text(initial)
    local = LocalConfig(file)
    for changes in [
        {"database_url": "other"},
        {"access_key": "short"},
        {"kimi_url": "https://other.invalid/v1"},
        {"openai_key": "abc\nSEAL_MODE=jira"},
        {"feishu_send_enabled": True},
        {"model_enabled": True, "dsh_url": "http://other.invalid/v1"},
    ]:
        with pytest.raises(Problem):
            local.apply(change(local, **changes))
        assert file.read_text() == initial
    site = TeamSite(scenario="denied")
    with pytest.raises(Problem):
        local.apply(change(local, jira_token="fake-only", pof_team=True), site.transport)
    assert file.read_text() == initial
    pending = change(local, kimi_model="mock-model")
    local.apply(pending)
    with pytest.raises(Problem, match="变更"):
        local.apply(pending)
    assert local.activate().kimi_key.get_secret_value() == "credential"
    with pytest.raises(Problem, match="变更"):
        local.apply(pending)
    file.write_text(initial)
    with pytest.raises(Problem, match="变更"):
        local.apply(change(local, kimi_model="new"))
    assert file.read_text() == initial
    assert list(tmp_path.iterdir()) == [file]


def test_environment_priority_and_clear(tmp_path, monkeypatch):
    monkeypatch.setenv("SEAL_OPENAI_KEY", "from-process")
    local = LocalConfig(tmp_path / ".env")
    assert "openai_key" in local.view().locked
    with pytest.raises(Problem):
        local.apply(change(local, access_key=PASSWORD, openai_key="from-file"))
    key = "abc=+ '\\#key"
    local.apply(change(local, access_key=PASSWORD, dsh_key=key))
    assert local.activate().dsh_key.get_secret_value() == key
    local.apply(LocalEdit(revision=local.revision, changes={}, clear=["dsh_key"]))
    assert not local.activate().dsh_key


def test_local_form_auth_and_loopback(ledger, tmp_path):
    file = tmp_path / ".env"
    file.write_text(f"SEAL_ACCESS_KEY={PASSWORD}\nSEAL_OPENAI_KEY=hidden-credential\n")
    local = LocalConfig(file)
    applied = []
    local.restart = lambda: applied.append(True)
    cfg = local.base.model_copy(
        update={
            "database_url": ledger.cfg.database_url,
            "operator": ledger.cfg.operator,
            "seed": False,
            "embedded_worker": False,
        }
    )
    app = create_app(cfg, ledger.db, local=local)
    url = "/api/v1/local"
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 40001)) as client:
        assert client.get(url).status_code == 401
        client.auth = ("seal", PASSWORD)
        result = client.get(url)
        assert "hidden-credential" not in result.text and PASSWORD not in result.text
        assert "openai_key" in result.json()["saved"]
        payload = change(local, openai_model="test").model_dump()
        assert client.post(url, json=payload).status_code == 403
        assert (
            client.post(
                url, json=payload, headers={**HEADERS, "origin": "https://other.invalid"}
            ).status_code
            == 403
        )
        assert client.post(url, json=payload, headers=HEADERS).status_code == 200
        assert applied == [True]
    with TestClient(app, base_url=ORIGIN, client=("192.0.2.5", 40002)) as client:
        client.auth = ("seal", PASSWORD)
        assert client.get(url).status_code == 403


def test_team_default_ledger_and_optional_keys(tmp_path):
    local = LocalConfig(tmp_path / ".env")
    site = TeamSite()
    local.apply(
        change(local, pof_team=True, jira_token="fake-only", access_key=PASSWORD), site.transport
    )
    cfg = local.activate()
    assert Path(cfg.database_url.removeprefix("sqlite:///")) == Path(".data/uk-pof.db")
    assert not cfg.feishu_send_enabled and not cfg.model_enabled and cfg._pilot_from


def test_team_preserves_explicit_empty_gitlab_allowlist(tmp_path):
    file = tmp_path / ".env"
    file.write_text("SEAL_ALLOWED_GITLAB_PROJECTS=[]\n")
    local = LocalConfig(file)
    site = TeamSite()
    local.apply(
        change(local, pof_team=True, jira_token="fake-only", access_key=PASSWORD), site.transport
    )
    assert local.activate().allowed_gitlab_projects == []
    assert LocalConfig(file).base.allowed_gitlab_projects == []


@pytest.mark.parametrize("reachable", [True, False])
def test_model_toggle_is_independent_of_jira(tmp_path, reachable):
    file = tmp_path / ".env"
    file.write_text(
        f"SEAL_ACCESS_KEY={PASSWORD}\nSEAL_POF_TEAM=true\nSEAL_JIRA_TOKEN=fake-only\nSEAL_MODEL_ENABLED=false\n"
    )
    local = LocalConfig(file)
    site = TeamSite(scenario="normal" if reachable else "denied")
    initial = local.boot(site.transport)
    assert initial._team is reachable
    assert bool(local.notice) is not reachable
    before = len(site.requests)
    local.apply(change(local, model_enabled=True, openai_model="test-model"), site.transport)
    cfg = local.activate()
    assert cfg.model_enabled and not local.reconnect and cfg.namespace == initial.namespace
    assert len(site.requests) == before and bool(local.notice) is not reachable
    after = LocalConfig(file)
    assert after.boot(site.transport).model_enabled
    assert after.view().values["model_enabled"] is True
    after.apply(change(after, model_enabled=False), site.transport)
    assert not after.activate().model_enabled
    assert not LocalConfig(file).base.model_enabled


def test_model_loopback_field_and_process_override(tmp_path, monkeypatch):
    file = tmp_path / ".env"
    file.write_text(f"SEAL_ACCESS_KEY={PASSWORD}\nSEAL_DSH_URL=http://127.0.0.1:8822/v1\n")
    local = LocalConfig(file)
    with pytest.raises(Problem, match="允许本机 HTTP 服务"):
        local.apply(change(local, model_enabled=True))
    local.apply(change(local, model_enabled=True, dsh_allow_loopback=True))
    assert local.activate().model_enabled
    monkeypatch.setenv("SEAL_MODEL_ENABLED", "false")
    locked = LocalConfig(file)
    assert "model_enabled" in locked.view().locked and not locked.base.model_enabled
    with pytest.raises(Problem):
        locked.apply(change(locked, model_enabled=True))


def test_global_model_directory_without_project_egress(ledger, tmp_path, monkeypatch):
    import httpx

    file = tmp_path / ".env"
    file.write_text(
        f"SEAL_ACCESS_KEY={PASSWORD}\nSEAL_MODEL_ENABLED=true\nSEAL_OPENAI_KEY=synthetic-only\nSEAL_OPENAI_MODEL=mock-id\nSEAL_POF_TEAM=true\nSEAL_JIRA_TOKEN=fake-only\n"
    )
    local = LocalConfig(file)
    cfg = local.boot(TeamSite(scenario="denied").transport)
    app = create_app(cfg, ledger.db, local=local)
    real_send = httpx.Client.send

    def send(self, request, **kwargs):
        if isinstance(self, TestClient):
            return real_send(self, request, **kwargs)
        assert request.method == "GET" and str(request.url) == "https://api.openai.com/v1/models"
        return httpx.Response(200, json={"data": [{"id": "mock-id"}]}, request=request)

    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 40001)) as client:
        client.auth = ("seal", PASSWORD)
        monkeypatch.setattr(httpx.Client, "send", send)
        assert client.post("/api/v1/local/models/openai_gpt", headers=HEADERS).json() == ["mock-id"]
        overview = client.get("/api/v1/connections").json()
        target = next(x for x in overview["services"] if x["id"] == "openai_gpt")["targets"][0]
        assert not target["blocked"]
        assert client.get("/api/v1/capabilities").json()["models"] == ["local"]
