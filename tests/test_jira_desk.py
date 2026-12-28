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
from backend.local import LocalConfig, LocalSettings
from tests.test_connections import KEY, REPO, ready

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
        self.types = [
            issue(FIX)["fields"]["issuetype"],
            {"id": "47", "name": "Task", "subtask": False},
        ]
        self.git = None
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
        if self.git and req.url.host == "git.example.org":
            return self.git(req)
        assert req.url.host == "jira.example.org" and req.headers["authorization"].startswith(
            "Bearer "
        )
        path = req.url.path.removeprefix("/rest/api/2/")
        key = path.split("/")[1] if "/" in path else ""
        if req.method == "GET":
            if path == "myself":
                data = {"name": self.actor, "active": True}
            elif path == "project/FMS":
                data = {"key": "FMS", "issueTypes": self.types}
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
            source = add["outwardIssue"]["key"]
            assert add == {"type": {"id": "5", "name": "Fix"}, "outwardIssue": {"key": source}}
            fix = self.items[FIX] = issue(FIX)
            f = fix["fields"]
            fields = content["fields"].copy()
            assert fields.pop("issuetype") == {"id": "47"}
            f["issuetype"] = self.types[-1]
            f.update(fields)
            if not self.no_link:
                f["issuelinks"] = [link(source)]
                self.items[source]["fields"]["issuelinks"] = [link(FIX, "inward")]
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
        allowed_jira_projects=["FEL2WD", "FMS", "TEST"],
        jira_people={"example": "小林", "dev": "陈远"},
    )
    d.cfg = LocalSettings(_env_file=None, **d.cfg.model_dump())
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
    assert choices["transitions"]["1"] == "DESIGNING"
    assert choices["transitions"]["2"] != choices["transitions"]["3"]
    assert "4" in choices["gates"] and choices["transitions"]["5"] == "未知"
    assert c.get(path(FIX)).json()["kind"] == "Task"
    assert "创建 FMS · Task" in body["preview"]["lines"]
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
    assert len(site.queries) == 3 and "issuetype in (2,47)" in site.queries[0]
    assert {v["key"] for v in results} == {FIX, "FMS-4", "FMS-5"}
    row = next(r for r in results if r["key"] == FIX)
    assert row["versions"] == ["POF 3.2"] and row["origins"] == [SRC]
    assert len(c.get("/api/v1/jira/fixes?days=0").json()["items"]) == 4
    assert c.get(path("FMS-3")).status_code == 200
    assert c.get(path("FMS-1")).status_code == 200
    d.cfg.allowed_jira_projects.clear()
    assert c.get(path(FIX)).status_code == 200


@pytest.mark.parametrize(
    "change",
    ["edit", "lines", "restart", "actor", "assignee", "expired", "updated", "task_type", "paused"],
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
    elif change == "task_type":
        site.types[1]["id"] = "97"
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
        "wrong_kind",
        "subtask",
        "ambiguous",
        "badlink",
        "version",
        "done",
        "gate",
        "invalid_id",
        "missing_links",
        "duplicate",
    ],
)
def test_previews_deny_unsupported_writes(desk, change):
    c, site, _ = desk
    edit = PLAN.copy()
    key = SRC
    if change in {"version", "done", "gate", "invalid_id"}:
        key = FIX
        site.items[FIX] = issue(FIX)
        site.items[FIX]["fields"]["issuelinks"] = [link(SRC)]
        edit = (
            {"action": "version", "version": "99"}
            if change == "version"
            else {
                "action": "transition",
                "transition": {"done": "4", "gate": "1", "invalid_id": "77"}[change],
            }
        )
    elif change == "wrong_kind":
        site.types.pop()
    elif change == "subtask":
        site.types[-1]["subtask"] = True
    elif change == "ambiguous":
        site.types.append({"id": "48", "name": "任务", "subtask": False})
    elif change == "badlink":
        edit["link"] = "99-inward"
    elif change == "missing_links":
        site.items[SRC]["fields"].pop("issuelinks")
    elif change == "duplicate":
        site.items[SRC]["fields"]["issuelinks"] = [link(FIX, "inward")]
    edit["snapshot"] = c.get(path(key)).json()["snapshot"]
    assert c.post(path(key, "/preview"), json=edit).status_code in (403, 409, 422)
    assert not site.writes


def test_non_pof_task_from_unassigned_and_transfer_to_any_account(desk):
    c, site, _ = desk
    source = "TEST-24"
    row = site.items[source] = issue(source)
    row["fields"].update(assignee=None, issuetype={"id": "91", "name": "Task"})
    site.types[-1]["name"] = "任务"

    def apply(key, **edit):
        detail = c.get(path(key, project="TEST")).json()
        edit["snapshot"] = detail["snapshot"]
        plan = c.post(path(key, "/preview", "TEST"), json=edit)
        assert plan.status_code == 200, plan.text
        res = c.post(
            path(key, "/confirm", "TEST"),
            json={"edit": edit, "preview": plan.json(), "confirmed": True},
        )
        assert res.json()["state"] == "VERIFIED", res.text

    apply(source, **PLAN)
    assert site.writes[0][2]["fields"]["issuetype"] == {"id": "47"}
    assert c.get(path(FIX, project="TEST")).json()["related"] == {source: "fixes"}
    assert c.get("/api/v1/jira/fixes?project=TEST").json()["items"][0]["origins"] == [source]
    assert not c.get("/api/v1/jira/fixes?project=FEL2WD").json()["items"]
    site.items[FIX]["fields"]["issuelinks"].append(link(SRC))
    results = c.get("/api/v1/jira/fixes?project=*").json()["items"]
    assert len(results) == 1 and set(results[0]["origins"]) == {SRC, source}
    apply(source, action="follow", owner="external.account", comment="请确认")
    assert row["fields"]["assignee"] == {"name": "external.account"}
    apply(FIX, action="transition", transition="5")
    assert site.items[FIX]["fields"]["status"]["name"] == "未知"


def test_non_owner_may_create_and_permission_denial_is_not_success(desk):
    c, site, _ = desk
    site.actor = "dev"
    site.error = 403
    assert act(c, **PLAN)["state"] == "REJECTED"
    assert len(site.writes) == 1 and not c.get(path()).json()["pending"]
    site.error = 0
    assert act(c, **PLAN)["state"] == "VERIFIED"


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


def test_personal_legacy_switch_and_lists_are_ignored(tmp_path, ledger):
    from backend.business import repositories
    from backend.connections import Connections
    from backend.preferences import Directory

    path = tmp_path / ".env"
    path.write_text(
        f"SEAL_ACCESS_KEY={KEY}\nSEAL_JIRA_BOARD=true\nSEAL_JIRA_TOKEN=demo\n"
        "SEAL_JIRA_WRITE_ENABLED=false\nSEAL_ALLOWED_JIRA_PROJECTS=[]\nSEAL_ALLOWED_GITLAB_PROJECTS=[]\n"
        "SEAL_GITLAB_URL=https://git.example.org\nSEAL_GITLAB_TOKEN=fake-only\n"
    )
    local = LocalConfig(path)
    cfg = local.boot()
    assert "jira_write_enabled" not in local.view().values
    directory = Directory(cfg, ledger.db)
    assert REPO in repositories(cfg, directory.read().projects[0])
    for service in Connections(directory).overview().services[:2]:
        assert all(not t.blocked for t in service.targets)
        assert all(not f.key.startswith("SEAL_ALLOWED_") for f in service.fields)

    def handle(req):
        req.url = req.url.copy_with(host="jira.example.org")
        return site(req)

    site = Site()
    with open_desk(directory, "FEL2WD", httpx.MockTransport(handle)) as api:
        assert api.detail(api.load(SRC)).writable
        assert api.fix_kind() == "47"
        assert api.gitlab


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
    assert c.get(path(FIX)).status_code == 200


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


class GitLab:
    def __init__(self, repo=REPO):
        self.repo = repo
        self.issue = None
        self.writes = []
        self.uid = 15
        self.failure = ""

    def __call__(self, req):
        assert "authorization" not in req.headers and req.headers["private-token"]
        path = req.url.path.removeprefix("/api/v4/")
        if req.method == "GET":
            if path == "user":
                return httpx.Response(200, json={"id": self.uid, "username": "developer"})
            if path == "projects/" + self.repo:
                return httpx.Response(200, json={"id": 31, "path_with_namespace": self.repo})
            if path == "projects/31/issues":
                assert req.url.params["in"] == "title" and req.url.params["scope"] == "all"
                return httpx.Response(200, json=[self.issue] if self.issue else [])
            assert path == "projects/31/issues/71"
            return httpx.Response(200, json=self.issue)
        assert path == "projects/31/issues" and req.method == "POST"
        body = json.loads(req.content)
        self.writes.append(body)
        if self.failure == "denied":
            return httpx.Response(403, json={"message": "PRIVATE"})
        if self.failure == "redirect":
            return httpx.Response(307, headers={"Location": "https://other.invalid"})
        self.issue = {
            **body,
            "iid": 71,
            "project_id": 31,
            "author": {"id": 15},
            "web_url": f"https://git.example.org/{self.repo}/-/issues/71",
        }
        if self.failure == "timeout":
            raise httpx.ReadTimeout("token-not-logged")
        if self.failure == "wrong":
            self.issue["project_id"] = 32
        return httpx.Response(201, json=self.issue)


@pytest.mark.parametrize(
    "failure", ["", "timeout", "wrong", "redirect", "denied", "actor", "pause", "repo"]
)
def test_gitlab_issue_preflight_persistence_and_reconcile(desk, failure):
    c, site, d = desk
    git = site.git = GitLab()
    git.failure = failure
    act(c, **PLAN)
    edit = {"action": "gitlab", "repo": REPO, "title": "处理故障"}
    body = preview(c, FIX, **edit)
    assert not git.writes and REPO in str(body["preview"]["lines"])
    if failure == "actor":
        git.uid = 16
    if failure == "pause":
        data = d.read()
        data.paused_connections = ["gitlab"]
        d.save(data)
    if failure == "repo":
        body["edit"]["repo"] = "https://unrelated.invalid"
    response = c.post(path(FIX, "/confirm"), json=body)
    if failure in {"actor", "pause", "repo"}:
        assert response.status_code in (403, 409, 422)
        assert not git.writes
        return
    assert response.status_code == 200 and "PRIVATE" not in response.text
    result = response.json()
    assert git.writes == [
        {
            "title": "[FMS-7001] 处理故障",
            "description": "Jira · https://jira.example.org/browse/FMS-7001",
        }
    ]
    if failure == "denied":
        assert result["state"] == "REJECTED" and not c.get(path(FIX)).json()["pending"]
    elif failure:
        assert result["state"] == "UNKNOWN"
        checked = c.post(path(FIX, "/reconcile")).json()
        assert checked["state"] == ("VERIFIED" if failure == "timeout" else "UNKNOWN")
    else:
        assert result["state"] == "VERIFIED"
        assert c.get(path(FIX)).json()["work_item"] == git.issue["web_url"]
    assert c.post(path(FIX, "/confirm"), json=body).status_code == 409
    assert len(git.writes) == 1
    with d.db.session() as session:
        record = session.scalar(select(JiraChange).where(JiraChange.action == "gitlab"))
        assert "处理故障" not in str(record.proof)


def test_gitlab_existing_issue_stops_creation(desk):
    c, site, _ = desk
    git = site.git = GitLab()
    git.issue = {"title": f"already tracked [{SRC}]", "iid": 42}
    response = c.post(
        path(SRC, "/preview"),
        json={
            "snapshot": c.get(path()).json()["snapshot"],
            "action": "gitlab",
            "repo": REPO,
            "title": "修复",
        },
    )
    assert response.status_code == 409 and "#42" in response.text
    assert not git.writes


def test_legacy_bugfix_is_visible_without_task_type(desk):
    c, site, _ = desk
    site.types.pop()
    fix = site.items[FIX] = issue(FIX)
    fix["fields"]["issuelinks"] = [link(SRC)]
    rows = c.get("/api/v1/jira/fixes").json()["items"]
    assert [r["type"] for r in rows] == ["Bugfix"]
    assert c.get(path(SRC, "/options") + "&action=create").status_code == 409
    assert not site.writes


def test_cloud_task_uses_account_ids_and_adf(desk, monkeypatch):
    c, _, d = desk
    d.cfg.jira_auth_mode = "basic"
    d.cfg.jira_account = "user@example.org"
    # The Cloud adapter uses v3 and ADF for descriptions, not the Data Center payload.
    rows = {SRC: issue(SRC)}
    rows[SRC]["fields"]["assignee"] = {"accountId": "another"}
    writes = []

    def respond(req):
        assert req.headers["authorization"].startswith("Basic ")
        assert req.url.path.startswith("/rest/api/3/")
        path = req.url.path.removeprefix("/rest/api/3/")
        if req.method == "POST":
            assert path == "issue"
            data = json.loads(req.content)
            writes.append(data)
            assert data["fields"]["assignee"] == {"accountId": "acct:123"}
            assert data["fields"]["issuetype"] == {"id": "47"}
            assert data["fields"]["description"]["type"] == "doc"
            rows[FIX] = issue(FIX)
            rows[FIX]["fields"].update(data["fields"], issuelinks=[link(SRC)])
            rows[FIX]["fields"]["issuetype"]["name"] = "Task"
            rows[SRC]["fields"]["issuelinks"] = [link(FIX, "inward")]
            return httpx.Response(201, json={"id": rows[FIX]["id"], "key": FIX})
        if path == "myself":
            data = {"active": True, "accountId": "acct:own"}
        elif path == "issueLinkType":
            data = {"issueLinkTypes": [LINK]}
        elif path == "project/FMS":
            data = {"key": "FMS", "issueTypes": Site().types}
        else:
            data = rows[path.split("/")[1]]
        return httpx.Response(200, json=data)

    monkeypatch.setattr(
        "backend.api.open_desk", partial(open_desk, transport=httpx.MockTransport(respond))
    )
    result = act(c, **{**PLAN, "owner": "acct:123", "description": "第一行\n\n第二行"})
    assert result["state"] == "VERIFIED" and len(writes) == 1


def test_managed_server_does_not_inherit_local_access(ledger):
    from backend.contracts import Problem

    d = ready(ledger)
    site = Site()
    with open_desk(d, "FEL2WD", httpx.MockTransport(site)) as api:
        detail = api.detail(api.load(SRC))
        assert not detail.writable and not detail.gitlab
        with pytest.raises(Problem):
            api.choices(detail, "follow")


def test_manual_unlisted_issue_and_code_repo_follow_local_tokens(desk):
    c, site, d = desk
    d.cfg.allowed_gitlab_projects = []
    other = "MEX-23"
    site.items[other] = issue(other, "somebody")
    site.git = GitLab("mex/code")
    result = act(c, other, action="gitlab", repo="mex/code", title="核对项目")
    assert result["state"] == "VERIFIED" and "/mex/code/" in result["work_item"]
    assert c.get(path(other)).json()["repos"] == []
    assert len(site.git.writes) == 1


def test_managed_writes_still_require_matching_account_and_shared_members(ledger):
    from backend.contracts import Problem

    d = ready(
        ledger,
        jira_account="example",
        jira_write_enabled=True,
        jira_people={"example": "小林", "dev": "陈远"},
        allowed_jira_projects=["FEL2WD", "FMS"],
    )
    data = d.read()
    fms = data.project("FEL2WD").model_copy(deep=True, update={"key": "FMS", "name": "研发项目"})
    fms.members = [m for m in fms.members if m.account == "example"]
    data.projects.append(fms)
    d.save(data)
    site = Site()
    with open_desk(d, "FEL2WD", httpx.MockTransport(site)) as api:
        detail = api.detail(api.load(SRC))
        assert api.choices(detail, "create").members == {"example": "小林"}
        site.actor = "dev"
        with pytest.raises(Problem) as exc:
            api.actor()
        assert exc.value.status == 403


def test_reporter_expands_fms_without_polluting_origin_projects(desk):
    c, site, _ = desk
    assert c.get("/api/v1/capabilities").json()["fix_reporter"] == "qiang.deng"
    for i in range(1, 7):
        key = f"FMS-{i}"
        site.items[key] = issue(key, "example" if i in (1, 2) else "other", 120 if i == 6 else 0)
        fields = site.items[key]["fields"]
        fields.update(
            issuetype=site.types[1], reporter={"name": "someone" if i in (1, 5) else "qiang.deng"}
        )
        if i in (1, 2, 3, 5):
            fields["issuelinks"] = [link(SRC if i != 3 else "TEST-2")]
        if i == 4:
            fields["assignee"] = None
            fields.pop("issuelinks", None)

    def fetch(project="*", match="combined", days=90):
        resp = c.get(
            "/api/v1/jira/fixes", params={"project": project, "match": match, "days": days}
        )
        assert resp.status_code == 200, resp.text
        return {r["key"]: r for r in resp.json()["items"]}

    combined = fetch()
    assert set(combined) == {"FMS-1", "FMS-2", "FMS-3", "FMS-4"}
    assert combined["FMS-4"]["assignee"] == "未分配" and not combined["FMS-4"]["origins"]
    assert combined["FMS-3"]["origins"] == ["TEST-2"]
    assert combined["FMS-2"]["reporter"] == "qiang.deng"
    assert 'OR reporter = "qiang.deng"' in site.queries[-1]
    assert set(fetch("TEST")) == {"FMS-3"}
    assert set(fetch("FEL2WD")) == {"FMS-1", "FMS-2"}
    assert set(fetch(match="reported", days=0)) == {"FMS-2", "FMS-3", "FMS-4", "FMS-6"}
    assert "assignee" not in site.queries[-1]
    assert set(fetch(match="linked")) == {"FMS-1", "FMS-2"}
    assert "reporter" not in site.queries[-1]
    assert not site.writes
