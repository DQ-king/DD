from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.api import create_app
from backend.contracts import Problem
from backend.database import Case, Run
from backend.local import LocalConfig
from backend.preferences import Directory
from backend.recent import read_recent
from tests.test_connections import KEY, ready
from tests.test_roster import TeamSite

NOW = datetime.fromisoformat("2026-12-28T12:00:00+00:00")


def issue(number=1, key="TEST", created="2026-12-26T00:00:00+00:00", assignee=None):
    return {
        "id": str(number),
        "key": f"{key}-{number}",
        "fields": {
            "project": {"key": key},
            "created": created,
            "summary": "现场新需求",
            "assignee": assignee,
            "issuetype": {"id": "55", "name": "未登记的子任务"},
            "status": {"name": "新建", "statusCategory": {"key": "new"}},
        },
    }


@pytest.mark.parametrize("auth", ["bearer", "basic"])
def test_all_people_three_calendar_days_no_ledger(ledger, auth):
    d = ready(
        ledger, allowed_jira_projects=["FEL2WD", "TEST"], jira_auth_mode=auth, jira_account="user"
    )
    d.cfg._jira_zone = ZoneInfo("Asia/Shanghai")
    pages = []

    def respond(req):
        assert req.method == "GET"
        assert req.url.path == (
            "/rest/api/2/search" if auth == "bearer" else "/rest/api/3/search/jql"
        )
        p = req.url.params
        assert (
            p["jql"]
            == 'project = "TEST" AND created >= "2026-12-26 08:00" AND created < "2026-12-29 08:00" ORDER BY created DESC, id DESC'
        )
        start = int(p.get("startAt", 3 if p.get("nextPageToken") == "A" else 0))
        pages.append(start)
        items = (
            [
                issue(),
                issue(
                    2,
                    created="2026-12-28T11:42:00Z",
                    assignee={"displayName": "其他组同事", "emailAddress": "private"},
                ),
                issue(3, created="2026-12-25T23:59:59Z"),
            ]
            if not start
            else [issue(), issue(4, created="2026-12-28T12:00:01Z")]
        )
        body = {"issues": items}
        if auth == "bearer":
            body.update(startAt=start, total=5)
        elif not start:
            body.update(nextPageToken="A", isLast=False)
        else:
            body.update(isLast=True)
        return httpx.Response(200, json=body)

    result = read_recent(d, "TEST", now=NOW, transport=httpx.MockTransport(respond))
    assert pages == [0, 3] and [i.key for i in result.items] == ["TEST-2", "TEST-1"]
    assert [i.assignee for i in result.items] == ["其他组同事", "未分配"]
    assert all(i.type == "未登记的子任务" for i in result.items)
    assert "private" not in result.model_dump_json()
    with d.db.session() as s:
        assert not s.scalar(select(Run.id)) and not s.scalar(select(Case.id))


def test_board_fails_closed_and_respects_global_pause(ledger):
    d = ready(ledger)
    with TestClient(create_app(d.cfg, d.db), base_url="http://localhost") as client:
        assert client.get("/api/v1/recent/FEL2WD").status_code == 401
        client.auth = ("seal", KEY)
        for key in ["UNLISTED", "TEST", "FMS", "bad-key"]:
            assert client.get("/api/v1/recent/" + key).status_code == 403
        assert client.get("/api/v1/capabilities?project=TEST").json()["jira_home"]
        assert (
            client.get("/api/v1/connections?project=TEST").json()
            == client.get("/api/v1/connections").json()
        )
        data = d.read()
        data.paused_connections = ["jira"]
        d.save(data)
        assert client.get("/api/v1/recent/FEL2WD").status_code == 403


def test_team_uses_saved_project_keys_and_rejects_foreign_rows(ledger, tmp_path):
    path = tmp_path / ".env"
    path.write_text(f"SEAL_POF_TEAM=true\nSEAL_JIRA_TOKEN=fake-only\nSEAL_ACCESS_KEY={KEY}\n")
    cfg = LocalConfig(path).boot(TeamSite().transport)
    d = Directory(cfg, ledger.db)
    doc = d.read()
    doc.projects.append(
        doc.projects[0].model_copy(deep=True, update={"key": "TEST", "name": "测试"})
    )
    d.save(doc)

    def respond(req):
        assert "assignee" not in req.url.params["jql"]
        return httpx.Response(200, json={"startAt": 0, "total": 1, "issues": [issue()]})

    transport = httpx.MockTransport(respond)
    assert read_recent(d, "TEST", now=NOW, transport=transport).items[0].key == "TEST-1"
    assert "TEST" not in cfg.allowed_jira_projects
    with pytest.raises(Problem, match="隔离"):
        read_recent(d, "FEL2WD", now=NOW, transport=transport)
    cfg._dashboard_keys = ["FEL2WD"]
    with pytest.raises(Problem, match="授权"):
        read_recent(d, "TEST", now=NOW, transport=transport)


def test_dashboard_only_identity_shared_with_new_projects(ledger, tmp_path):
    from backend.connections import Connections
    from backend.local import LocalEdit

    path = tmp_path / ".env"
    path.write_text(f"SEAL_ACCESS_KEY={KEY}\n")
    config = LocalConfig(path)
    initial = config.boot()
    d = Directory(initial, ledger.db)
    data = d.read()
    data.projects.append(
        data.projects[0].model_copy(deep=True, update={"key": "TEST", "name": "项目乙"})
    )
    d.save(data)
    config.apply(
        LocalEdit(revision=config.revision, changes={"jira_token": "test-only", "jira_board": True})
    )
    cfg = config.activate()
    assert cfg.jira_home and cfg.mode == "fixture" and cfg.namespace == initial.namespace
    d = Directory(cfg, ledger.db)
    jira = Connections(d).overview().services[0]
    assert all(f.ok for f in jira.fields) and len(jira.targets) == 2

    def respond(req):
        assert req.headers["authorization"] == "Bearer test-only"
        assert req.url.path == "/rest/api/2/search"
        assert 'project = "TEST"' in req.url.params["jql"]
        return httpx.Response(200, json={"startAt": 0, "total": 1, "issues": [issue()]})

    value = read_recent(d, "TEST", now=NOW, transport=httpx.MockTransport(respond))
    assert value.items[0].key == "TEST-1"
    config.apply(LocalEdit(revision=config.revision, changes={"allowed_jira_projects": []}))
    blocked = Directory(config.activate(), ledger.db)
    with pytest.raises(Problem, match="授权"):
        read_recent(blocked, "TEST", now=NOW, transport=httpx.MockTransport(respond))
