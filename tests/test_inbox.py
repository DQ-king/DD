"""The inbox only links to authorized runs. It never resumes or sends."""

from fastapi.testclient import TestClient

from backend.api import create_app
from backend.database import IssueFlow
from backend.flows import FlowStart, Workflows
from backend.inbox import read_inbox
from backend.ledger import Ledger
from backend.preferences import Directory, Member, Project, scoped
from backend.studio import Studio
from backend.worker import Worker
from tests.test_configuration import request
from tests.test_flows import move
from tests.test_studio import graph, publish, start, studio, submit  # noqa: F401


def draft(st, scope, item, token="inbox-draft"):
    f = Workflows(st.directory)
    body = FlowStart(
        mode="manual",
        goal="follow",
        revision=st.directory.read().revision,
        brief="不应出现在待办摘要",
        evidence=item.evidence_ref,
    )
    return f.start(scope, body, token)[0]


def test_inbox_aggregates_old_and_parallel_work_without_changing_it(studio, item, graph):  # noqa: F811
    f = Workflows(studio.directory)
    flow = draft(studio, studio.cfg, item)
    with studio.db.transaction() as s:
        s.get(IssueFlow, flow.id).updated -= 86400 * 12
    run = start(studio, publish(studio, graph), item)
    inbox = read_inbox(studio)
    assert inbox.total == 2 and inbox.issues == 1
    assert [e.id for e in inbox.entries] == [run.id, flow.id]
    assert not inbox.attention and "不应出现在待办摘要" not in inbox.model_dump_json()
    assert not read_inbox(studio, limit=0).entries
    assert read_inbox(studio, offset=1, limit=1).entries == inbox.entries[1:]
    assert studio.read(studio.cfg, run.id) == run
    assert submit(studio, run, "review", "仅本地").state == "SAVED"
    assert read_inbox(studio).total == 1
    move(f, flow, "cancel")
    assert read_inbox(studio).total == 0


def test_inbox_project_filter_and_membership_revocation(ledger, item):
    directory = Directory(ledger.cfg, ledger.db)
    st = Studio(directory)
    draft(st, ledger.cfg, item)
    data = directory.read()
    data.projects.append(
        Project(
            key="MX",
            name="项目乙",
            allow_remote=False,
            members=[Member(account="a", name="甲", role="协调人")],
        )
    )
    data = directory.save(data)
    scope = scoped(ledger.cfg, data.project("MX"))
    book = Ledger(ledger.db, scope)
    run = book.command("start", "mx-inbox", request(scope).model_copy(update={"scope": "MX"}))
    worker = Worker(book)
    while worker.tick():
        pass
    other = draft(st, scope, book.items(run.run_id).items[0])
    with TestClient(create_app(ledger.cfg, ledger.db), base_url="http://localhost/api/v1/") as c:
        assert c.get("inbox").json()["total"] == 2
        assert c.get("inbox?limit=0").json()["entries"] == []
        assert c.get("inbox?project=MX").json()["entries"][0]["id"] == other.id
        assert c.get("inbox?project=BAD").status_code == 403
        assert c.get("inbox?offset=-1").status_code == 422
        data.project("MX").members[0].name = "新成员"
        directory.save(data)
        assert c.get("inbox?project=MX").json()["total"] == 0
        assert c.get("inbox").json()["total"] == 1
        assert c.get(f"flows/{other.id}?project=MX").status_code == 404
