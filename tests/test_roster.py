"""Offline Jira Data Center contract and configuration checks."""

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from backend.api import create_app
from backend.contracts import Problem
from backend.database import Preferences
from backend.pof import configure_team
from backend.preferences import Directory, Member, scoped
from backend.roster import CHILD_REPO, CODE_REPO, DOCS_REPO, JQL, load_roster
from backend.sources import JiraCloudSource
from tests.test_configuration import request
from tests.test_pof import Site


class TeamSite(Site):
    def respond(self, req):
        path = req.url.path.split("/")[-1]
        if path not in ("search", "member"):
            return super().respond(req)
        assert req.method == "GET" and req.url.host == "jira.westwell-lab.com"
        assert req.headers["authorization"] == "Bearer fake-only"
        self.requests.append(path)
        args = req.url.params
        offset = int(args["startAt"])
        if self.scenario == "redirect":
            return httpx.Response(302, headers={"Location": "https://invalid.example/"})
        if self.scenario == "denied" or path == self.scenario:
            return httpx.Response(403, text="private")
        one = {"name": "user1", "displayName": "成员一", "active": True, "emailAddress": "private"}
        two = {"name": "user2", "displayName": "成员二", "active": True}
        if path == "member":
            assert args["groupname"] == "FMS" and args["includeInactiveUsers"] == "false"
            users = [one, two, {"name": "left", "active": False}]
            if self.scenario == "missing":
                users = [one]
            if self.scenario == "mismatch":
                users = [two]
            return httpx.Response(
                200,
                json={
                    "values": [users[offset]],
                    "startAt": 0 if self.scenario == "badgroup" else offset,
                    "total": len(users),
                    "isLast": offset + 1 == len(users),
                },
            )
        assert args["jql"] == JQL and "assignee in (membersOf(FMS))" in JQL
        assert args["fields"] == "assignee,project"
        item = self.issue(offset + 1, "Low")
        item["fields"]["assignee"] = one
        if self.scenario == "outside":
            item["fields"]["project"]["key"] = "OTHER"
        return httpx.Response(
            200,
            json={
                "issues": [item],
                "startAt": 0 if self.scenario == "pagination" else offset,
                "total": 2,
            },
        )


@pytest.fixture
def team(ledger):
    site = TeamSite(ledger.cfg.operator)
    cfg = site.setup(ledger.cfg.database_url)
    cfg.embedded_worker = False
    configure_team(
        cfg,
        ledger.db,
        transport=site.transport,
        gitlab=SecretStr("private"),
        app_id=SecretStr("private"),
        app_secret=SecretStr("private"),
    )
    return Directory(cfg, ledger.db), site


def test_complete_group_is_default_and_saved_subset_is_preserved(team):
    directory, site = team
    cfg = directory.cfg
    info = directory.view()
    assert site.requests[-5:] == ["member", "member", "member", "search", "search"]
    assert [p.account for p in info.roster.people] == ["user1", "user2"]
    assert [p.assigned for p in info.roster.people] == [True, False]
    assert info.roster.issues == 2 and "private" not in info.model_dump_json()
    assert cfg.allowed_gitlab_projects == [CODE_REPO, CHILD_REPO, DOCS_REPO]
    assert not cfg.feishu_send_enabled
    assert list(cfg.people) == [site.account]
    project = info.catalog.project(cfg.project)
    assert [m.account for m in project.members] == ["user1", "user2"]
    assert info.default_members == project.members
    project.members = [Member(account=site.account, name="协调人", role="协调人")]
    project.members.append(Member(account="unauthorized", name="新同事", role="其他"))
    with pytest.raises(Problem, match="新成员"):
        directory.save(info.catalog)
    project.members[-1].account = "user2"
    project.members[-1].gitlab_username = "gituser"
    owner = cfg.namespace
    saved = directory.save(info.catalog)
    local = scoped(cfg, directory.read().project(cfg.project))
    assert local.namespace != owner == cfg.namespace
    assert set(local.people) == {site.account, "user2"}
    jql = JiraCloudSource(local).params(request(local).input, None)["jql"]
    assert "membersOf(FMS)" in jql and '"user2"' in jql and '"user1"' not in jql
    site.scenario = "missing"
    directory.refresh_roster(saved.revision, site.transport)
    after = directory.read().project(cfg.project)
    assert after.members[-1].gitlab_username == "gituser"
    assert "user2" not in scoped(cfg, after).people


@pytest.mark.parametrize(
    ("case", "source", "size"),
    [
        ("member", "assignees", 1),
        ("search", "group", 2),
        ("pagination", "group", 2),
        ("outside", "group", 2),
        ("mismatch", "group", 1),
    ],
)
def test_readable_subset(team, case, source, size):
    directory, site = team
    site.scenario = case
    result = load_roster(directory.cfg, site.transport)
    assert result.note and result.source == source and len(result.people) == size
    assert "private" not in result.model_dump_json()


@pytest.mark.parametrize("case", ["redirect", "badgroup", "denied"])
def test_bad_roster_preserves_previous(team, case):
    directory, site = team
    site.scenario = case
    before = directory.view()
    with pytest.raises(Problem) as failure:
        directory.refresh_roster(0, site.transport)
    assert "private" not in failure.value.message and before == directory.view()


def test_pause_revision_and_access(team, monkeypatch):
    directory, site = team
    cfg = directory.cfg
    monkeypatch.setattr(
        "backend.preferences.load_roster", lambda cfg, transport: load_roster(cfg, site.transport)
    )
    with TestClient(create_app(cfg, directory.db), base_url="http://localhost") as client:
        url = "/api/v1/settings/fms"
        client.headers.update({"X-Seal-Client": "workspace", "origin": "http://localhost"})
        assert client.post(url, json={"revision": 0}).status_code == 401
        client.auth = ("seal", "local-test-password")
        assert client.post(url, json={"revision": 0}).status_code == 200
        count = len(site.requests)
        assert client.post(url + "?project=OTHER", json={"revision": 0}).status_code == 403
        assert client.post(url, json={"revision": 1}).status_code == 409
        doc = directory.read()
        doc.projects[0].members.pop(0)
        doc.paused_connections = ["jira"]
        directory.save(doc)
        assert directory.view().roster is None
        assert client.post(url, json={"revision": 1}).status_code == 409
        assert len(site.requests) == count
        doc = directory.read()
        doc.project(cfg.project).members.append(Member(name="成员一", account="user1", role="其他"))
        with pytest.raises(Problem, match="暂停"):
            directory.save(doc)


def test_legacy_repo_upgrade(ledger):
    directory = Directory(ledger.cfg, ledger.db)
    doc = directory.read().model_dump(mode="json")
    doc["revision"] = 1
    retired = "project-code/pof/jira-workitems"
    doc["projects"][0].update(work_item_repo=retired, code_repos=[CHILD_REPO, "group/other"])
    with ledger.db.transaction() as s:
        s.add(Preferences(owner=ledger.cfg.namespace, revision=1, document=doc, updated=1))
    current = directory.read()
    assert current.projects[0].code_repos == [CODE_REPO, CHILD_REPO, "group/other"]
    assert "work_item_repo" not in current.model_dump_json()
    current.projects[0].code_repos.append(retired)
    with pytest.raises(Problem, match="停用"):
        directory.save(current)
    with pytest.raises(Problem):
        directory.refresh_roster(1)
