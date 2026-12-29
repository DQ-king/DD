"""从仓库根目录运行 uv run --frozen pytest -q -s docs/agent-lab/test_reading.py"""

import json
import os
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.api import create_app
from backend.assistant import ModelGateway
from backend.contracts import Problem, Question
from backend.database import Base, Database
from backend.graph import Graph, Rehearsal, compile_graph, rehearse
from backend.settings import Settings


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    # 和本机部署完全隔离，包括可能设置过的数据库地址和凭据。
    for name in list(os.environ):
        if name.startswith("SEAL_"):
            monkeypatch.delenv(name)


def test_1_from_snapshot_to_saved_run(tmp_path):
    """只在内存中走 HTTP 请求。数据库为本次测试的临时 SQLite 文件。"""
    cfg = Settings(
        _env_file=None,
        database_url=f"sqlite:///{tmp_path / 'practice.db'}",
        mode="fixture",
        embedded_worker=False,
        seed=False,
        page_size=2,
    )
    db = Database(cfg.database_url)
    Base.metadata.create_all(db.engine)
    app = create_app(cfg, db)
    headers = {"X-Seal-Client": "workspace"}
    with TestClient(app, base_url="http://localhost/api/v1/", headers=headers) as client:
        today = datetime.now(cfg.tz).date()
        query = {
            "task": "jira.collect",
            "mode": "read_only",
            "scope": "uk_pof",
            "input": {
                "from": (today - timedelta(days=2)).isoformat(),
                "through": today.isoformat(),
            },
        }

        # ① 两次点击得到同一个采集任务，只有 worker 负责取数。
        def collect():
            return (
                client.post("runs", json=query, headers={"Idempotency-Key": "read-demo-query"})
                .raise_for_status()
                .json()
            )

        job = collect()
        rid = job["run_id"]
        assert collect()["run_id"] == rid and job["status"] == "QUEUED"
        for _ in range(20):
            if not app.state.worker.dispatch():
                break
        snapshot = client.get(f"runs/{rid}").raise_for_status().json()
        assert snapshot["status"] == "SUCCEEDED"
        print("① 采集", job["status"], "→", snapshot["status"], snapshot["counts"])

        # ② 使用本地分类器。选用答案引用的第一份证据，不按标题重新搜索。
        answer = (
            client.post(
                f"runs/{rid}/ask", json={"question": "有哪些高优先级事项？", "model": "local"}
            )
            .raise_for_status()
            .json()
        )
        item = answer["evidence"][0]
        assert item["rank"] == "high" and item["run_id"] == rid
        print("② 问答", answer["answer"], "采用", item["key"])

        # ③ 模板、发布版本和运行实例有各自的 ID。source 来自采集快照。
        graph = {
            "nodes": [
                {"id": "source", "kind": "source", "name": "读取事项"},
                {"id": "note", "kind": "summary", "name": "处理摘要"},
                {"id": "review", "kind": "review", "name": "人工确认"},
            ],
            "edges": [["source", "note"], ["note", "review"]],
        }
        draft = (
            client.post("studio/drafts", json={"name": "学习用流程", "revision": 0, "graph": graph})
            .raise_for_status()
            .json()
        )
        release = (
            client.post(
                f"studio/templates/{draft['id']}/publish", json={"revision": draft["revision"]}
            )
            .raise_for_status()
            .json()
        )
        run = (
            client.post(
                "studio/runs",
                headers={"Idempotency-Key": "read-demo-studio"},
                json={
                    "release": release["release_id"],
                    "evidence": item["evidence_ref"],
                    "mode": "assist",
                },
            )
            .raise_for_status()
            .json()
        )
        assert run["item"]["case_id"] == item["case_id"]
        assert run["state"] == "WAITING"
        note = run["steps"]["review"]["output"]
        assert note == run["steps"]["note"]["output"] and item["key"] in note
        print("③ 运行", {key: step["status"] for key, step in run["steps"].items()})

        # ④ 模拟刷新、确认、另一个旧标签页重复确认。
        path = f"studio/runs/{run['id']}"
        assert client.get(path).json()["revision"] == run["revision"]
        command = {"action": "submit", "node": "review", "text": note, "revision": run["revision"]}
        saved = client.post(path + "/advance", json=command).raise_for_status().json()
        stale = client.post(path + "/advance", json=command)
        assert saved["state"] == "SAVED" and stale.status_code == 409
        print("④ 确认", saved["state"], "旧请求", stale.status_code)


def test_2_schedule():
    """只推演图。先预测高优、普通、未知三种情况下 risk 的状态。"""
    graph = Graph(
        nodes=[
            {"id": "source", "kind": "source", "name": "读取事项"},
            {"id": "risk", "kind": "risk", "name": "排查风险", "when": "high"},
            {"id": "draft", "kind": "draft", "name": "起草", "model": "local", "format": "follow"},
            {"id": "review", "kind": "review", "name": "人工确认"},
        ],
        edges=[("source", "risk"), ("risk", "draft"), ("draft", "review")],
    )
    order, before = compile_graph(graph)
    print("顺序", [node.id for node in order], "依赖", before)
    for sample, expected in [("high", "DONE"), ("normal", "SKIPPED"), ("unknown", "FAILED")]:
        walk = rehearse(Rehearsal(graph=graph, sample=sample))
        print(sample, walk.steps["risk"].status, "→", walk.state)
        assert walk.steps["risk"].status == expected
        assert walk.state == ("FAILED" if sample == "unknown" else "WAITING")
        assert ("排查风险" in walk.steps["review"].output) == (sample == "high")


def test_3_model_contract():
    """经过真实解析器，用 MockTransport 替代模型服务，全程不访问外部网络。"""
    cfg = Settings(_env_file=None, model_enabled=True, openai_key="demo", openai_model="demo")
    replies = iter([{"intent": "urgent"}, {"intent": "urgent", "action": "assign"}])
    sent = []

    def fake_provider(request):
        sent.append(json.loads(request.content)["input"])
        part = {"type": "output_text", "text": json.dumps(next(replies))}
        return httpx.Response(200, json={"output": [{"type": "message", "content": [part]}]})

    gateway = ModelGateway(cfg, httpx.MockTransport(fake_provider))
    question = Question(question="有哪些高优先级事项？", model="openai_gpt")
    intent = gateway.classify(question)
    assert intent == "urgent"
    with pytest.raises(Problem) as error:
        gateway.classify(question)
    assert error.value.status == 502
    refused = gateway.classify(Question(question="请修改负责人", model="openai_gpt"))
    assert refused == "unsupported" and sent == [question.question, question.question]
    print("合法分类", intent, "多余字段", error.value.status, "写请求", refused)
