from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.api import create_app
from backend.contracts import Problem
from backend.database import Case, Run
from backend.local import LocalConfig, preload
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
def test_only_selected_people_three_calendar_days_no_ledger(ledger, auth):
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
            == 'project = "TEST" AND issuetype in (1) AND assignee in ("example") AND created >= "2026-12-26 08:00" AND created < "2026-12-29 08:00" ORDER BY created DESC, id DESC'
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
        for row in items:
            row["fields"]["issuetype"]["id"] = "1"
            if row["key"] == "TEST-2":
                row["fields"]["assignee"]["name" if auth == "bearer" else "accountId"] = "example"
            if row["key"] == "TEST-3":
                row["fields"]["assignee"] = {"name": "example", "accountId": "example"}
        body = {"issues": items}
        if auth == "bearer":
            body.update(startAt=start, total=5)
        elif not start:
            body.update(nextPageToken="A", isLast=False)
        else:
            body.update(isLast=True)
        return httpx.Response(200, json=body)

    result = read_recent(d, "TEST", now=NOW, transport=httpx.MockTransport(respond))
    assert pages == [0, 3] and [i.key for i in result.items] == ["TEST-2"]
    assert result.people == {"example": "测试"}
    assert result.items[0].account == "example"
    assert result.items[0].assignee == "测试" and result.items[0].type == "缺陷"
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
        assert 'assignee in ("demo.user")' in req.url.params["jql"]
        return httpx.Response(
            200, json={"startAt": 0, "total": 1, "issues": [issue(assignee={"name": "demo.user"})]}
        )

    transport = httpx.MockTransport(respond)
    assert read_recent(d, "TEST", now=NOW, transport=transport).items[0].key == "TEST-1"
    assert "TEST" not in cfg.allowed_jira_projects
    with pytest.raises(Problem, match="隔离"):
        read_recent(d, "FEL2WD", now=datetime.now(cfg.tz), transport=transport)
    cfg._dashboard_keys = []  # A failed login still blocks access.
    with pytest.raises(Problem, match="授权"):
        read_recent(d, "TEST", now=NOW, transport=transport)


def test_board_mode_migrates_placeholder_to_fms_and_preserves_catalog(ledger, tmp_path):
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
    data.projects[-1].members = [
        data.projects[0]
        .members[0]
        .model_copy(update={"account": "owner", "name": initial.operator})
    ]
    d.save(data)
    config.apply(
        LocalEdit(revision=config.revision, changes={"jira_token": "fake-only", "jira_board": True})
    )
    cfg = config.activate()
    assert cfg.jira_home and cfg.mode == "fixture" and cfg.namespace == initial.namespace
    preload(cfg, ledger.db, TeamSite().transport)
    d = Directory(cfg, ledger.db)
    jira = Connections(d).overview().services[0]
    assert all(f.ok for f in jira.fields) and len(jira.targets) == 2

    def respond(req):
        assert req.headers["authorization"] == "Bearer fake-only"
        assert req.url.path == "/rest/api/2/search"
        assert 'project = "TEST"' in req.url.params["jql"]
        assert 'assignee in ("user1","user2")' in req.url.params["jql"]
        return httpx.Response(
            200, json={"startAt": 0, "total": 1, "issues": [issue(assignee={"name": "user1"})]}
        )

    value = read_recent(d, "TEST", now=NOW, transport=httpx.MockTransport(respond))
    assert value.items[0].key == "TEST-1"
    # Legacy local allowlists are configuration history, no longer permission checks.
    path.write_text(path.read_text() + "SEAL_ALLOWED_JIRA_PROJECTS=[]\n")
    cfg = LocalConfig(path).boot()
    preload(cfg, ledger.db, TeamSite().transport)
    updated = Directory(cfg, ledger.db)
    assert (
        read_recent(updated, "TEST", now=NOW, transport=httpx.MockTransport(respond)).items[0].key
        == "TEST-1"
    )


def real_board(ledger, tmp_path, *, team=False):
    path = tmp_path / ".env"
    switch = "POF_TEAM" if team else "JIRA_BOARD"
    path.write_text(f"SEAL_{switch}=true\nSEAL_JIRA_TOKEN=fake-only\nSEAL_ACCESS_KEY={KEY}\n")
    site = TeamSite()
    cfg = LocalConfig(path).boot(site.transport)
    cfg.embedded_worker = False
    preload(cfg, ledger.db, site.transport)
    directory = Directory(cfg, ledger.db)
    data = directory.read()
    project = data.projects[0]
    assert {m.account for m in project.members} == {"user1", "user2"}
    project.members = [project.members[0]]
    secondary = project.model_copy(
        deep=True,
        update={"key": "TEST", "name": "测试项目", "members": directory.view().default_members[1:]},
    )
    data.projects.append(secondary)
    directory.save(data)
    return directory


@pytest.mark.parametrize("team", [False, True])
def test_project_board_to_ledger_flow_and_live_workflow(ledger, tmp_path, team, monkeypatch):
    from backend import business
    from backend.assistant import ModelGateway
    from backend.graph import Graph
    from backend.preferences import scoped
    from backend.sources import JiraCloudSource
    from backend.studio import SaveDraft, StartGraph, StepCommand, Studio

    d = real_board(ledger, tmp_path, team=team)
    cfg = d.cfg
    scope = scoped(cfg, d.read().project("TEST"))
    assert scope.mode == "jira" and scope.people == {"user2": "成员二"}
    assert scope._pilot_from is None and business.destination(scope, d.read())[1]
    assert scoped(cfg, d.read().project("FEL2WD")).people == {"user1": "成员一"}
    now = datetime.now(scope.tz)

    def row(number, owner):
        return issue(
            number, created=now.isoformat(), assignee={"name": owner, "displayName": "同名"}
        )

    calls = []

    def reply(req):
        assert req.method == "GET"
        assert req.headers["authorization"] == "Bearer fake-only"
        calls.append(req.url.path)
        if req.url.path.endswith("/issue/TEST-9"):
            return httpx.Response(200, json=row(9, "user2"))
        query = req.url.params["jql"]
        assert 'project = "TEST"' in query and 'assignee in ("user2")' in query
        assert "issuetype in" not in query and "membersOf(FMS)" in query
        rows = [row(9, "user2")]
        if 'key = "TEST-9"' not in query:
            rows += [row(10, "user1"), row(11, "outsider"), issue(12, created=now.isoformat())]
        return httpx.Response(200, json={"startAt": 0, "total": len(rows), "issues": rows})

    transport = httpx.MockTransport(reply)
    recent = read_recent(d, "TEST", transport=transport)
    assert [i.key for i in recent.items] == ["TEST-9"]
    assert recent.people == {"user2": "成员二"} and recent.items[0].account == "user2"
    assert recent.items[0].assignee == "成员二"
    app = create_app(cfg, d.db, source=JiraCloudSource(scope, transport))
    headers = {"X-Seal-Client": "workspace", "Idempotency-Key": "from-board-test"}
    with TestClient(app, base_url="http://localhost/api/v1/", headers=headers) as client:
        client.auth = ("seal", KEY)
        cap = client.get("capabilities?project=TEST").json()
        assert cap["source"] == "jira" and cap["people"] == recent.people
        params = {"project": "TEST"}
        query = {
            "from": str(recent.start),
            "through": str(recent.through),
            "issue_key": "TEST-9",
            "assignees": ["user2"],
        }
        body = {"scope": "TEST", "task": "jira.collect", "mode": "read_only", "input": query}
        for bad in [{"issue_key": "FEL2WD-9"}, {"assignees": ["user1"]}]:
            assert (
                client.post(
                    "runs", params=params, json={**body, "input": {**query, **bad}}
                ).status_code
                == 403
            )
        res = client.post("runs", params=params, json=body)
        assert res.status_code == 202
        rid = res.json()["run_id"]
        assert app.state.worker.dispatch()
        assert client.get("runs/" + rid, params=params).json()["complete"]
        assert client.get("runs/" + rid).status_code == 404
        item = client.get("runs/" + rid + "/items", params=params).json()["items"][0]
        assert item["key"] == "TEST-9" and item["type"] == "未登记的子任务"
        ref = item["evidence_ref"]
        assert client.get("flows/options", params={"evidence": ref}).status_code == 404
        flow = client.post(
            "flows",
            params=params,
            json={
                "mode": "manual",
                "goal": "diagnose",
                "revision": d.read().revision,
                "evidence": ref,
            },
        )
        assert flow.status_code == 201 and flow.json()["item"]["key"] == "TEST-9"

        studio = Studio(d, transport)
        graph = Graph(
            nodes=[
                {"id": k, "kind": k, "name": k, **extra}
                for k, extra in [
                    ("source", {}),
                    ("jira", {}),
                    ("facts", {}),
                    ("gaps", {}),
                    ("draft", {"format": "follow", "model": "local"}),
                    ("review", {}),
                ]
            ],
            edges=[
                ("source", "jira"),
                ("jira", "facts"),
                ("source", "gaps"),
                ("facts", "draft"),
                ("gaps", "draft"),
                ("draft", "review"),
            ],
        )
        draft = studio.save(scope, SaveDraft(name="真实核验", graph=graph, revision=0))
        release = studio.publish(scope, draft.id, draft.revision)
        instance = studio.start(
            scope, StartGraph(release=release.release_id, evidence=ref, mode="assist"), "test-issue"
        )
        step = instance.steps["jira"]
        assert not step.simulated
        pending = studio.advance(
            scope,
            instance.id,
            StepCommand(
                node="jira",
                action="confirm_read",
                revision=instance.revision,
                recipient=step.recipient,
                fields=step.fields,
            ),
        )
        studio.generate(scope, instance.id, "jira", pending.revision)
        assert studio.read(scope, instance.id).steps["jira"].status == "DONE"
        assert calls == ["/rest/api/2/search", "/rest/api/2/search", "/rest/api/2/issue/TEST-9"]

        ask = f"runs/{rid}/ask"
        wrong = client.post(ask, params=params, json={"question": "TEST-3 进展如何"})
        assert wrong.status_code == 422 and "仅核验了 TEST-9" in wrong.text
        revision = d.read().revision

        def refresh_during_classification(*_):
            d.refresh_roster(revision, TeamSite(scenario="missing").transport)
            return "overview"

        monkeypatch.setattr(ModelGateway, "classify", refresh_during_classification)
        stale = client.post(ask, params=params, json={"question": "汇总项目进展"})
        assert d.read().revision == revision
        assert stale.status_code == 409 and "TEST-9" not in stale.text


def test_membership_changed_during_board_read_and_empty_config(ledger, tmp_path):
    d = real_board(ledger, tmp_path)

    def respond(req):
        doc = d.read()
        doc.project("TEST").members = []
        d.save(doc)
        return httpx.Response(
            200, json={"startAt": 0, "total": 1, "issues": [issue(assignee={"name": "user2"})]}
        )

    with pytest.raises(Problem, match="成员已变更"):
        read_recent(d, "TEST", now=NOW, transport=httpx.MockTransport(respond))
    with pytest.raises(Problem, match="项目成员"):
        read_recent(
            d,
            "TEST",
            now=NOW,
            transport=httpx.MockTransport(lambda req: pytest.fail("must not query")),
        )


def test_large_group_same_names_and_missing_group_permissions(ledger, tmp_path):
    from backend.roster import Candidate

    path = tmp_path / ".env"
    path.write_text(f"SEAL_JIRA_BOARD=true\nSEAL_JIRA_TOKEN=fake-only\nSEAL_ACCESS_KEY={KEY}\n")
    cfg = LocalConfig(path).boot()
    preload(cfg, ledger.db, TeamSite(scenario="member").transport)
    d = Directory(cfg, ledger.db)
    assert not d.view().default_members and d.view().roster is None and d.view().roster_notice
    with pytest.raises(Problem, match="项目成员"):
        read_recent(
            d, "FEL2WD", now=NOW, transport=httpx.MockTransport(lambda req: pytest.fail("no group"))
        )
    roster = d.refresh_roster(0, TeamSite().transport)
    roster.people.extend(
        Candidate(
            account=f"long-account-{i}", name="重名" if i < 2 else f"新成员{i}", assigned=False
        )
        for i in range(505)
    )
    doc = d.read()
    project = doc.project("FEL2WD")
    assert len({m.name for m in project.members}) == 507
    project.members.pop(0)
    d.save(doc)

    def respond(req):
        assert "membersOf(FMS)" in req.url.params["jql"] and len(str(req.url)) < 1000
        items = [
            issue(i, key="FEL2WD", assignee={"name": account})
            for i, account in enumerate(("user1", "user2", "long-account-1", "other"), 1)
        ]
        return httpx.Response(200, json={"issues": items, "total": 4, "startAt": 0})

    result = read_recent(d, "FEL2WD", now=NOW, transport=httpx.MockTransport(respond))
    assert {i.account for i in result.items} == {"user2", "long-account-1"}


def test_refresh_does_not_orphan_running_member_query(ledger, tmp_path):
    from backend.ledger import Ledger
    from backend.preferences import scoped
    from tests.test_configuration import request

    d = real_board(ledger, tmp_path)
    revision = d.read().revision
    scope = scoped(d.cfg, d.read().project("TEST"))
    book = Ledger(ledger.db, scope, d.guard_query)
    body = request(scope).model_copy(update={"scope": "TEST"})
    rid = book.command("start", "scope-refresh", body).run_id
    site = TeamSite(scenario="missing")
    with pytest.raises(Problem, match="查询运行"):
        d.refresh_roster(revision, site.transport)
    assert d.matches(scope, revision)
    book.command("cancel", "cancel-query", rid=rid)
    d.refresh_roster(revision, site.transport)
    assert d.read().revision == revision and not d.matches(scope, revision)


def test_board_custom_creation_dates_and_dst(ledger, monkeypatch):
    from functools import partial

    d = ready(ledger, allowed_jira_projects=["FEL2WD", "TEST"])
    d.cfg._jira_zone = ZoneInfo("Asia/Shanghai")
    calls = []

    def respond(req):
        calls.append(req.url.params["jql"])
        items = []
        for i, stamp in enumerate(
            [
                "2025-03-29T23:59:59Z",
                "2025-03-30T00:00:00Z",
                "2025-03-30T22:59:59Z",
                "2025-03-30T23:00:00Z",
            ],
            1,
        ):
            row = issue(i, created=stamp, assignee={"name": "example"})
            row["fields"]["issuetype"]["id"] = "1"
            items.append(row)
        return httpx.Response(200, json={"startAt": 0, "total": 4, "issues": items})

    monkeypatch.setattr(
        "backend.api.read_recent",
        partial(read_recent, now=NOW, transport=httpx.MockTransport(respond)),
    )
    with TestClient(create_app(d.cfg, d.db), base_url="http://localhost") as c:
        c.auth = ("seal", KEY)
        path = "/api/v1/recent/TEST?"
        for bad in [
            "from=2025-03-30",
            "through=2025-03-30",
            "from=2025-04-01&through=2025-03-30",
            "from=2025-01-01&through=2026-01-02",
            "from=2026-12-28&through=2026-12-29",
        ]:
            assert c.get(path + bad).status_code == 422
        assert not calls
        reply = c.get(path + "from=2025-03-30&through=2025-03-30")
        assert reply.status_code == 200, reply.text
        assert [row["key"] for row in reply.json()["items"]] == ["TEST-3", "TEST-2"]
        assert reply.json()["through"] == reply.json()["start"] == "2025-03-30"
        assert 'created >= "2025-03-30 08:00" AND created < "2025-03-31 07:00"' in calls[0]
        assert c.get(path + "from=2025-01-01&through=2026-01-01").status_code == 200
        assert c.get(path).json()["start"] == "2026-12-26"
        with d.db.session() as s:
            assert not s.scalar(select(Run.id))
