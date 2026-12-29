"""Published desk steps use synthetic Jira and GitLab, including failed readback."""

import itertools
from types import SimpleNamespace

import pytest

from backend.contracts import Problem
from backend.domain import Page
from backend.graph import Graph, Rehearsal, compile_graph, rehearse
from backend.ledger import Ledger
from backend.preferences import scoped
from backend.sources import JiraCloudSource
from backend.studio import Studio
from backend.worker import Worker
from tests.test_configuration import request
from tests.test_jira_desk import FIX, PLAN, REPO, SRC, GitLab, act, path, preview
from tests.test_studio import publish, start

pytest_plugins = ["tests.test_jira_desk"]


def workflow(*kinds):
    ids = ["source", *kinds, "review"]
    return Graph(
        nodes=[
            {"kind": k, "id": k, "name": k, "target": "fix" if k == "workitem" else None}
            for k in ids
        ],
        edges=list(itertools.pairwise(ids)),
    )


def begin(desk, *kinds):
    _c, site, d = desk
    cfg = scoped(d.cfg, d.read().projects[0])
    ledger = Ledger(d.db, cfg)
    job = ledger.command("start", "query-desk", request(cfg))
    page = Page([JiraCloudSource(cfg).parse(site.items[SRC])], None)
    Worker(ledger, SimpleNamespace(fetch=lambda *a, **kw: page)).tick()
    st = Studio(d)
    st.cfg = cfg
    t = publish(st, workflow(*kinds))
    return start(st, t, ledger.items(job.run_id).items[0]).model_dump(mode="json")


def action(c, run, node, op, code=200, **kw):
    r = c.post(
        f"/api/v1/studio/runs/{run['id']}/desk/{node}",
        json={"revision": run["revision"], "operation": op, **kw},
    )
    assert r.status_code == code, r.text
    return r.json()


def confirm(c, run, node, **kw):
    item = action(c, run, node, "load")["item"]
    edit = dict(snapshot=item["snapshot"], **kw)
    p = action(c, run, node, "preview", edit=edit)["preview"]
    return action(
        c, run, node, "confirm", approval={"edit": edit, "preview": p, "confirmed": True}
    )["run"]


def test_live_chain_with_target_propagation(desk):
    c, site, _ = desk
    site.git = GitLab()
    run = begin(
        desk, "detail", "comment", "assign", "fix", "version", "transition", "workitem", "summary"
    )
    assert not site.writes
    item = action(c, run, "detail", "load")["item"]
    assert "日期" in item["description"]
    run = action(c, run, "detail", "ack", snapshot=item["snapshot"])["run"]
    assert item["description"] not in str(run)
    run = confirm(c, run, "comment", action="follow", comment="请核实")
    run = confirm(c, run, "assign", action="follow", owner="dev")
    run = confirm(c, run, "fix", **PLAN)
    assert run["steps"]["version"]["ticket"] == FIX
    run = confirm(c, run, "version", action="version", version="100")
    run = confirm(c, run, "transition", action="transition", transition="1", gate_confirmed=True)
    run = confirm(c, run, "workitem", action="gitlab", title="修复异常", repo=REPO)
    assert run["steps"]["workitem"]["work_item"] == site.git.issue["web_url"]
    assert run["steps"]["review"]["status"] == "WAITING"
    report = run["steps"]["review"]["output"]
    assert "POF 3.2" in report and FIX in report and "DESIGNING" in report
    assert "请核实" not in report and item["description"] not in report
    assert site.git.writes[0]["title"].startswith("[" + FIX + "]")
    assert len(site.writes) == 5 and site.comments[0]["body"] == "请核实"


def test_no_skip_no_replay_no_cross_approval(desk):
    c, site, _ = desk
    run = begin(desk, "comment", "fix")
    bad = {"action": "follow", "owner": "dev", "comment": "不应转派"}
    action(c, run, "fix", "load", 409)
    r = c.post(
        f"/api/v1/studio/runs/{run['id']}/advance",
        json={"action": "submit", "node": "comment", "text": "跳过", "revision": run["revision"]},
    )
    assert r.status_code == 409
    p = preview(c, action="follow", comment="仅评论")
    action(c, run, "comment", "preview", 422, edit=dict(p["edit"], **bad))
    action(c, run, "comment", "confirm", 409, approval=p)
    p["preview"] = action(c, run, "comment", "preview", edit=p["edit"])["preview"]
    assert c.post(path(SRC, "/confirm"), json=p).status_code == 409
    assert not site.writes
    site.timeout = True
    stopped = action(c, run, "comment", "confirm", approval=p)["run"]
    assert stopped["state"] == "UNKNOWN"
    action(c, run, "comment", "confirm", 409, approval=p)
    action(c, stopped, "comment", "load", 409)
    site.timeout = False
    restored = action(c, stopped, "comment", "reconcile")["run"]
    assert len(site.writes) == 1 and restored["steps"]["fix"]["status"] == "WAITING"


def test_only_reuse_actual_linked_fix(desk):
    c, site, _ = desk
    act(c, **PLAN)
    run = begin(desk, "fix", "version")
    assert action(c, run, "fix", "load")["fixes"] == [FIX]
    action(c, run, "fix", "load", 409, fix="FMS-99")
    item = action(c, run, "fix", "load", fix=FIX)["item"]
    run = action(c, run, "fix", "ack", fix=FIX, snapshot=item["snapshot"])["run"]
    assert run["steps"]["version"]["ticket"] == FIX and len(site.writes) == 1
    action(c, run, "version", "load", 409, fix="FMS-99")


def test_action_order_and_simulation(desk):
    g = workflow("version", "fix")
    with pytest.raises(Problem):
        compile_graph(g)
    g = workflow("fix", "version", "workitem")
    walk = rehearse(Rehearsal(graph=g, sample="normal"))
    assert "模拟" in walk.steps["workitem"].output and not desk[1].writes
    g.edges = [
        ("source", "fix"),
        ("source", "version"),
        ("fix", "workitem"),
        ("version", "workitem"),
        ("workitem", "review"),
    ]
    with pytest.raises(Problem):
        compile_graph(g)


def test_choose_fix_at_first_version_step_without_creating_one(desk):
    c, site, _ = desk
    act(c, **PLAN)
    run = begin(desk, "version", "transition", "summary")
    result = action(c, run, "version", "load")
    assert result["item"] is None and result["fixes"] == [FIX]
    action(c, run, "version", "load", 409, fix="FMS-99")
    item = action(c, run, "version", "load", fix=FIX)["item"]
    edit = {"action": "version", "version": "100", "snapshot": item["snapshot"]}
    p = action(c, run, "version", "preview", fix=FIX, edit=edit)["preview"]
    approval = {"edit": edit, "preview": p, "confirmed": True}
    action(c, run, "version", "confirm", 422, approval=approval)
    run = action(c, run, "version", "confirm", fix=FIX, approval=approval)["run"]
    assert len(site.writes) == 2
    assert action(c, run, "transition", "load")["item"]["key"] == FIX


def test_rejected_write_requires_new_preview_and_does_not_advance(desk):
    c, site, _ = desk
    run = begin(desk, "comment", "summary")
    site.error = 403
    waiting = confirm(c, run, "comment", action="follow", comment="请核实")
    assert waiting["state"] == "WAITING"
    assert waiting["steps"]["comment"]["status"] == "WAITING"
    assert waiting["steps"]["summary"]["status"] == "PENDING"
    assert not site.comments
    site.error = 0
    action(c, run, "comment", "load", 409)
    retry = confirm(c, waiting, "comment", action="follow", comment="请核实")
    assert retry["steps"]["summary"]["status"] == "DONE"
    assert len(site.comments) == 1
