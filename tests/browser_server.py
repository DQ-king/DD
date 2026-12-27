"""Start an isolated fixture-only server for the browser tests."""

import os
from tempfile import TemporaryDirectory

import uvicorn

from backend.api import create_app
from backend.database import Base, Database
from backend.settings import Settings

if __name__ == "__main__":
    for key in list(os.environ):
        if key.startswith("SEAL_"):
            os.environ.pop(key)
    with TemporaryDirectory() as tmp:
        cfg = Settings(_env_file=None, database_url="sqlite:///" + tmp + "/ledger.db")
        db = Database(cfg.database_url)
        Base.metadata.create_all(db.engine)
        uvicorn.run(create_app(cfg, db), host="127.0.0.1", port=39127, access_log=False)
