"""Stateful Data Center double. No real traffic, even on negative paths."""

import base64
import json
from datetime import UTC, datetime, timedelta
from functools import partial

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.api import create_app
from backend.database import JiraChange
from backend.jira_desk import open_desk
from backend.local import LocalConfig, LocalEdit
from tests.test_connections import KEY, ready

SRC = "FEL2WD-1001"
FIX = "FMS-7001"
LINK = {"id": "5", "name": "Fix", "outward": "fixes", "inward": "is fixed by"}
PLAN = {
    "action": "create",
    "owner": "dev",
    "title": "修复列表日期",
    "description": "返回后保留日期",
    "link": "5-outward",
}


def issue(key, user="example", days=0):
    project, num = key.split("-")
    fix = project == "FMS"
    time = (datetime.now(UTC) - timedelta(days=days, minutes=3)).isoformat()
    return {
        "key": key,
        "id": num,
        "fields": {
            "project": {"key": project},
            "summary": "切换日期后列表条件丢失",
            "description": "切换到下周，打开详情。\n返回列表后，日期被重置。",
            "issuetype": {
                "id": "2" if fix else "1",
                "name": "Bugfix" if fix else "缺陷",
                "subtask": False,
            },
            "status": {"name": "OPEN", "statusCategory": {"key": "new"}},
            "created": time,
            "updated": time,
            "priority": {"name": "高"},
            "assignee": {"name": user},
            "issuelinks": [],
            "fixVersions": [],
        },
    }


def link(key, side="outward"):
    return {"type": LINK, side + "Issue": {"key": key}}


class Site:
    def __init__(self):
        self.items = {SRC: issue(SRC)}
        self.actor = "example"
        self.comments = []
        self.writes = []
        self.error = 0
        self.timeout = False
        self.no_link = False
        self.states = ["DESIGNING", "DEVELOPING", "DEVELOPING", "DONE", "未知", "WAITING GCP"]
        self.versions = [
            {"id": "100", "name": "POF 3.2"},
            {"id": "99", "name": "归档", "archived": True},
        ]
        self.queries = []

    def __call__(self, req):
        assert req.url.host == "jira.example.org" and req.headers["authorization"].startswith(
            "Bearer "
        )
        path = req.url.path.removeprefix("/rest/api/2/")
        key = path.split("/")[1] if "/" in path else ""
        if req.method == "GET":
            if path == "myself":
                data = {"name": self.actor, "active": True}
            elif path == "project/FMS":
                data = {"key": "FMS", "issueTypes": [issue(FIX)["fields"]["issuetype"]]}
            elif path == "project/FMS/versions":
                data = self.versions
            elif path == "issueLinkType":
                data = {"issueLinkTypes": [LINK]}
            elif path.endswith("/comment"):
                data = {"comments": self.comments, "total": len(self.comments), "startAt": 0}
            elif path.endswith("/transitions"):
                data = {
                    "transitions": [
                        {
                            "id": str(i + 1),
                            "to": {"name": name, "statusCategory": {"key": "indeterminate"}},
                        }
                        for i, name in enumerate(self.states)
                    ]
                }
            elif path == "search":
                q = req.url.params["jql"]
                self.queries.append(q)
                rows = [v for k, v in self.items.items() if k.startswith(q.split('"')[1] + "-")]
                start = int(req.url.params.get("startAt", 0))
                data = {"issues": rows[start : start + 2], "startAt": start, "total": len(rows)}
            elif path == "issue/" + key and key in self.items:
                data = self.items[key]
            else:
                return httpx.Response(404, json={"errorMessages": ["PRIVATE"]})
            return httpx.Response(200, json=data)
        content = json.loads(req.content)
        self.writes.append((req.method, path, content))
        if self.error:
            return httpx.Response(
                self.error,
                json={"errors": {"summary": "PRIVATE"}},
                headers={"Location": "https://other.invalid"},
            )
        if path == "issue":
            assert req.method == "POST"
            add = content["update"]["issuelinks"][0]["add"]
            assert add == {"type": {"id": "5", "name": "Fix"}, "outwardIssue": {"key": SRC}}
            fix = self.items[FIX] = issue(FIX)
            f = fix["fields"]
            fields = content["fields"]
            assert fields.pop("issuetype") == {"id": "2"}
            f.update(fields)
            if not self.no_link:
                f["issuelinks"] = [link(SRC)]
                self.items[SRC]["fields"]["issuelinks"] = [link(FIX, "inward")]
            resp = httpx.Response(201, json={"key": FIX, "id": fix["id"]})
        else:
            f = self.items[key]["fields"]
            if path.endswith("transitions"):
                assert req.method == "POST"
                f["status"]["name"] = self.states[int(content["transition"]["id"]) - 1]
            else:
                assert req.method == "PUT"
                fields = content.get("fields", {})
                if "fixVersions" in fields:
                    assert fields["fixVersions"] == [{"id": "100"}]
                    f["fixVersions"] = self.versions[:1]
                if "assignee" in fields:
                    f["assignee"] = fields["assignee"]
                if "update" in content:
                    self.comments.append(
                        {
                            "id": str(len(self.comments) + 1),
                            "author": {"name": self.actor},
                            "body": content["update"]["comment"][0]["add"]["body"],
                        }
                    )
            f["updated"] = datetime.now(UTC).isoformat()
            resp = httpx.Response(204)
        if self.timeout:
            raise httpx.ReadTimeout("PRIVATE")
        return resp


@pytest.fixture
def desk(ledger, monkeypatch):
    d = ready(
        ledger,
        jira_write_enabled=True,
        allowed_jira_projects=["FEL2WD", "FMS", "TEST"],
        jira_people={"example": "小林", "dev": "陈远"},
    )
    site = Site()
    monkeypatch.setattr(
        "backend.api.open_desk", partial(open_desk, transport=httpx.MockTransport(site))
    )
    with TestClient(
        create_app(d.cfg, d.db),
        base_url="http://localhost",
        headers={
            "x-seal-client": "workspace",
            "authorization": "Basic " + base64.b64encode(("seal:" + KEY).encode()).decode(),
        },
    ) as client:
        yield client, site, d


def path(key=SRC, method="", project="FEL2WD"):
    return "/api/v1/jira/issues/" + key + method + "?project=" + project


def preview(client, key=SRC, **changes):
    detail = client.get(path(key))
    assert detail.status_code == 200, detail.text
    edit = dict(snapshot=detail.json()["snapshot"], **changes)
    response = client.post(path(key, "/preview"), json=edit)
    assert response.status_code == 200, response.text
    return {"edit": edit, "preview": response.json(), "confirmed": True}


def act(client, key=SRC, **changes):
    response = client.post(path(key, "/confirm"), json=preview(client, key, **changes))
    assert response.status_code == 200, response.text
    return response.json()


def test_create_follow_version_transition_and_verify(desk):
    c, site, d = desk
    body = preview(c, **PLAN)
    assert not site.writes and body["preview"]["actor"] == "example"
    response = c.post(path(SRC, "/confirm"), json=body)
    assert response.json()["state"] == "VERIFIED" and response.json()["target"] == FIX
    assert c.post(path(SRC, "/confirm"), json=body).status_code == 409
    assert c.get(path()).json()["related"] == {FIX: "is fixed by"}
    assert c.get(path(FIX)).json()["related"] == {SRC: "fixes"}
    assert act(c, FIX, action="version", version="100")["state"] == "VERIFIED"
    choices = c.get(path(FIX, "/options") + "&action=transition").json()
    assert choices["transitions"] == {"1": "DESIGNING", "6": "WAITING GCP"}
    assert (
        act(c, FIX, action="transition", transition="1", gate_confirmed=True)["state"] == "VERIFIED"
    )
    result = act(c, action="follow", owner="dev", comment="请复核")
    assert result["state"] == "VERIFIED" and len(site.writes) == 4
    assert site.items[SRC]["fields"]["assignee"]["name"] == "dev"
    assert site.comments[-1]["body"] == "请复核"
    with d.db.session() as s:
        records = s.scalars(select(JiraChange)).all()
        assert len(records) == 4 and all(r.slot is None and r.state == "VERIFIED" for r in records)
        assert not any("请复核" in str(r.proof) or "列表" in str(r.proof) for r in records)


def test_fix_dashboard_paginates_filters_scopes_and_updated(desk):
    c, site, d = desk
    act(c, **PLAN)
    act(c, FIX, action="version", version="100")
    for i in range(1, 6):
        key = f"FMS-{i}"
        row = site.items[key] = issue(key, "example" if i != 3 else "outside", 120 if i == 2 else 0)
        row["fields"]["issuelinks"] = [link("TEST-1" if i == 1 else SRC)]
    value = c.get("/api/v1/jira/fixes?days=90")
    assert value.status_code == 200, value.text
    results = value.json()["items"]
    assert len(site.queries) == 3 and "issuetype = 2" in site.queries[0]
    assert {v["key"] for v in results} == {FIX, "FMS-4", "FMS-5"}
    row = next(r for r in results if r["key"] == FIX)
    assert row["versions"] == ["POF 3.2"] and row["origins"] == [SRC]
    assert len(c.get("/api/v1/jira/fixes?days=0").json()["items"]) == 4
    assert c.get(path("FMS-3")).status_code == 403
    assert c.get(path("FMS-1")).status_code == 403
    d.cfg.allowed_jira_projects.remove("FMS")
    assert c.get(path(FIX)).status_code == 403


@pytest.mark.parametrize(
    "change",
    ["edit", "lines", "restart", "actor", "assignee", "expired", "updated", "disabled", "paused"],
)
def test_confirmation_is_bound_to_exact_preview_and_facts(desk, change):
    c, site, d = desk
    body = preview(c, **PLAN)
    if change == "actor":
        site.actor = "dev"
    elif change == "assignee":
        site.items[SRC]["fields"]["assignee"] = {"name": "dev"}
    elif change == "updated":
        site.items[SRC]["fields"]["summary"] = "changed"
    elif change == "disabled":
        d.cfg.jira_write_enabled = False
    elif change == "paused":
        data = d.read()
        data.paused_connections = ["jira"]
        d.save(data)
    elif change == "edit":
        body["edit"]["title"] = "changed"
    elif change == "lines":
        body["preview"]["lines"] = []
    elif change == "expired":
        body["preview"]["expires"] = 1
    elif change == "restart":
        c = TestClient(
            create_app(d.cfg, d.db),
            base_url="http://localhost",
            headers={
                "x-seal-client": "workspace",
                "authorization": "Basic " + base64.b64encode(("seal:" + KEY).encode()).decode(),
            },
        )
    assert c.post(path(SRC, "/confirm"), json=body).status_code in (403, 409)
    assert not site.writes


@pytest.mark.parametrize(
    "change",
    [
        "disabled",
        "project",
        "origin",
        "version",
        "done",
        "gate",
        "duplicate",
        "owner",
        "unauthorized",
        "requirement",
    ],
)
def test_previews_deny_unsupported_writes(desk, change):
    c, site, d = desk
    edit = PLAN.copy()
    project = "FEL2WD"
    key = SRC
    if change in {"version", "done", "gate", "duplicate"}:
        key = FIX
        site.items[FIX] = issue(FIX)
        site.items[FIX]["fields"]["issuelinks"] = [link(SRC)]
        edit = (
            {"action": "version", "version": "99"}
            if change == "version"
            else {
                "action": "transition",
                "transition": {"done": "4", "duplicate": "3", "gate": "1"}[change],
                "gate_confirmed": change != "gate",
            }
        )
    elif change == "project":
        project = "TEST"
        key = "TEST-24"
        site.items[key] = issue(key)
        edit = {"action": "follow", "comment": "不允许"}
    elif change == "origin":
        site.actor = "dev"
    elif change == "unauthorized":
        d.cfg.allowed_jira_projects.remove("FMS")
    elif change == "requirement":
        site.items[SRC]["fields"]["issuetype"]["name"] = "Task"
    elif change == "owner":
        edit = {"action": "follow", "owner": "outside"}
    else:
        d.cfg.jira_write_enabled = False
    edit["snapshot"] = c.get(path(key, project=project)).json()["snapshot"]
    assert c.post(path(key, "/preview", project), json=edit).status_code in (403, 409, 422)
    assert not site.writes


@pytest.mark.parametrize("failure", ["timeout", "missing", "redirect", "bad", "server", "comment"])
def test_no_unknown_replay_and_read_only_reconciliation(desk, failure):
    c, site, _d = desk
    site.timeout = failure in ("timeout", "comment")
    site.no_link = failure == "missing"
    site.error = {"bad": 400, "redirect": 302, "server": 503}.get(failure, 0)
    body = preview(
        c, **(PLAN if failure != "comment" else {"action": "follow", "comment": "请核对"})
    )
    response = c.post(path(SRC, "/confirm"), json=body)
    assert "PRIVATE" not in response.text and response.status_code == 200
    if failure == "bad":
        assert response.json()["state"] == "REJECTED"
        assert not c.get(path()).json()["pending"]
    else:
        assert response.json()["state"] == "UNKNOWN" and c.get(path()).json()["pending"]
        if failure == "missing":
            assert response.json()["target"] == FIX
            site.items[FIX]["fields"]["issuelinks"] = [link(SRC)]
            site.items[SRC]["fields"]["issuelinks"] = [link(FIX, "inward")]
        result = c.post(path(SRC, "/reconcile")).json()
        assert result["state"] == ("UNKNOWN" if failure in {"redirect", "server"} else "VERIFIED")
    assert c.post(path(SRC, "/confirm"), json=body).status_code == 409
    assert len(site.writes) == 1


def test_switch_is_off_by_default_and_persistent(tmp_path):
    cfg = LocalConfig(tmp_path / ".env")
    assert cfg.view().values["jira_write_enabled"] is False
    cfg.apply(
        LocalEdit(revision=cfg.revision, changes={"access_key": KEY, "jira_write_enabled": True})
    )
    assert LocalConfig(cfg.path).view().values["jira_write_enabled"] is True


def test_assignment_changes_during_final_checks(desk, monkeypatch):
    from backend.jira_desk import Desk

    c, site, _ = desk
    body = preview(c, **PLAN)
    original = Desk.fix_kind

    def reassigned(current):
        site.items[SRC]["fields"]["assignee"] = {"name": "dev"}
        return original(current)

    monkeypatch.setattr(Desk, "fix_kind", reassigned)
    assert c.post(path(SRC, "/confirm"), json=body).status_code == 409
    assert not site.writes


def test_comment_needs_a_new_id_and_normalizes_line_endings(desk):
    c, site, _ = desk
    site.comments = [{"id": "1", "author": {"name": "example"}, "body": "one\r\ntwo"}]
    site.timeout = True
    assert act(c, action="follow", comment="one\ntwo")["state"] == "UNKNOWN"
    new = site.comments.pop()
    assert c.post(path(SRC, "/reconcile")).json()["state"] == "UNKNOWN"
    new["body"] = "one\r\ntwo"
    site.comments.append(new)
    site.actor = "dev"
    assert c.post(path(SRC, "/reconcile")).status_code == 403
    site.actor = "example"
    assert c.post(path(SRC, "/reconcile")).json()["state"] == "VERIFIED"
    assert len(site.writes) == 1


def test_configured_fms_project_narrows_fix_members(desk):
    c, _, d = desk
    act(c, **PLAN)
    data = d.read()
    fms = data.project("FEL2WD").model_copy(deep=True, update={"key": "FMS", "name": "研发项目"})
    fms.members = [m for m in fms.members if m.account != "dev"]
    data.projects.append(fms)
    d.save(data)
    assert not c.get("/api/v1/jira/fixes").json()["items"]
    assert c.get(path(FIX)).status_code == 403


def test_fix_dates_filter_by_last_update_not_creation(desk):
    c, site, _ = desk
    for i, stamp in enumerate(
        [
            "2025-06-01T22:59:59Z",
            "2025-06-01T23:00:00Z",
            "2025-06-02T22:59:59Z",
            "2025-06-02T23:00:00Z",
        ]
    ):
        key = f"FMS-{i + 1}"
        row = site.items[key] = issue(key)
        row["fields"].update(issuelinks=[link(SRC)], updated=stamp, created="2024-01-01T00:00:00Z")
    url = "/api/v1/jira/fixes?from=2025-06-02&through=2025-06-02"
    assert c.get(url + "&days=0").status_code == 422
    assert c.get("/api/v1/jira/fixes?from=2025-06-02").status_code == 422
    assert not site.queries
    result = c.get(url)
    assert result.status_code == 200, result.text
    assert [r["key"] for r in result.json()["items"]] == ["FMS-3", "FMS-2"]
    assert 'updated >= "2025-05-31"' in site.queries[0]
    assert 'updated < "2025-06-05"' in site.queries[0]
    assert not site.writes
