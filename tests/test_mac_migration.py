import socket
import sqlite3
from contextlib import closing

import pytest
from dotenv import dotenv_values

from scripts.migrate_local import migrate


@pytest.fixture
def folders(tmp_path, monkeypatch):
    monkeypatch.delenv("SEAL_DATABASE_URL", raising=False)
    monkeypatch.setenv("SEAL_PORT", "0")
    source = tmp_path / "Seal0.8.0"
    destination = tmp_path / "SealCode"
    (destination / ".git").mkdir(parents=True)
    data = source / ".data"
    data.mkdir(parents=True)
    (source / ".env").write_text("SEAL_MODEL_ENABLED=true\n")
    (data / "files").mkdir()
    (data / "files" / "note").write_text("custom")
    for name in ("uk-pof.db", "seal.db"):
        with closing(sqlite3.connect(data / name)) as db:
            db.execute("CREATE TABLE records(x)")
            db.execute("INSERT INTO records VALUES(42)")
            db.commit()
    return source, destination


def test_one_time_import_preserves_old_and_new(folders):
    old, target = folders
    migrate(old, target)
    assert (target / ".env").stat().st_mode & 0o777 == 0o600
    assert (target / ".env").read_bytes() == (old / ".env").read_bytes()
    for name in ("uk-pof.db", "seal.db"):
        assert (old / ".data" / name).read_bytes() == (target / ".data" / name).read_bytes()
    note = target / ".data/files/note"
    assert note.read_text() == "custom"
    note.write_text("after")
    (target / ".env").write_text("SEAL_MODEL_ENABLED=false\n")
    migrate(old, target)
    assert note.read_text() == "after"
    assert (old / ".data/files/note").read_text() == "custom"
    assert (target / ".env").read_text() == "SEAL_MODEL_ENABLED=false\n"


def test_absolute_database_path_is_rebased(folders):
    old, target = folders
    url = "sqlite:///" + str(old / ".data/uk-pof.db")
    (old / ".env").write_text("SEAL_DATABASE_URL=" + url)
    migrate(old, target)
    assert dotenv_values(old / ".env")["SEAL_DATABASE_URL"] == url
    assert (
        dotenv_values(target / ".env", encoding="utf-8-sig")["SEAL_DATABASE_URL"]
        == "sqlite:///./.data/uk-pof.db"
    )


@pytest.mark.parametrize("case", ["existing", "invalid", "external", "link", "missing"])
def test_do_not_overwrite_existing_or_import_partial_data(folders, case):
    old, target = folders
    if case == "existing":
        (target / ".env").write_text("existing")
    elif case == "invalid":
        (old / ".data/uk-pof.db").write_text("not a database")
    elif case == "external":
        (old / ".env").write_text("SEAL_DATABASE_URL=sqlite:////tmp/other.db")
    elif case == "link":
        (old / ".data/link").symlink_to(old / ".env")
    else:
        old = old / "missing"
    with pytest.raises((SystemExit, sqlite3.DatabaseError)):
        migrate(old, target)
    if case == "existing":
        assert (target / ".env").read_text() == "existing"
    else:
        assert not (target / ".env").exists()
    assert not (target / ".data").exists()
    assert not list((target / ".git").iterdir())


def test_old_server_running(folders, monkeypatch):
    old, target = folders
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        monkeypatch.setenv("SEAL_PORT", str(sock.getsockname()[1]))
        with pytest.raises(SystemExit, match="端口"):
            migrate(old, target)
    assert not (target / ".env").exists()
