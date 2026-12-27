"""Always use synthetic input. Never connect to an operator's configured database."""

import os
from uuid import uuid4

import pytest

from backend.database import Base, Database
from backend.ledger import Ledger
from backend.settings import Settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in list(os.environ):
        if name.startswith("SEAL_") and name != "SEAL_TEST_DB":
            monkeypatch.delenv(name)


@pytest.fixture
def ledger(tmp_path):
    url = os.environ.get("SEAL_TEST_DB", "sqlite:///" + str(tmp_path / "test.db"))
    cfg = Settings(
        _env_file=None, operator=uuid4().hex, database_url=url, seed=False, embedded_worker=False
    )
    db = Database(url)
    if "SEAL_TEST_DB" not in os.environ:
        Base.metadata.create_all(db.engine)
    try:
        yield Ledger(db, cfg)
    finally:
        db.engine.dispose()


@pytest.fixture
def item(ledger):
    from backend.worker import Worker
    from tests.test_configuration import request

    rid = ledger.command("start", "sample-fetch", request(ledger.cfg)).run_id
    worker = Worker(ledger)
    while worker.tick():
        pass
    return ledger.items(rid).items[0]
