"""One-time, local-only import for the macOS launcher. No settings values in output."""

import filecmp
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
from contextlib import ExitStack, closing
from pathlib import Path

from dotenv import dotenv_values, set_key
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


def contents(root):
    """Detect changes during the copy and refuse links to files outside the old install."""
    result = {}
    for name in (".env", ".data"):
        start = root / name
        if not os.path.lexists(start):
            continue
        for entry in [start, *start.rglob("*")]:
            if entry.is_symlink() or not (entry.is_dir() or entry.is_file()):
                raise SystemExit("旧配置或数据包含链接或特殊文件，请先核对。")
            stat = entry.stat()
            result[entry.relative_to(root)] = (stat.st_size, stat.st_mtime_ns)
    return result


def check_config(staged, old):
    env = staged / ".env"
    settings = dotenv_values(env, encoding="utf-8-sig") if env.exists() else {}
    port = int(os.environ.get("SEAL_PORT") or settings.get("SEAL_PORT") or 3000)
    with socket.socket() as sock:
        sock.settimeout(1)
        if sock.connect_ex(("127.0.0.1", port)) == 0:
            raise SystemExit(f"端口 {port} 正在使用。请先停止旧服务，再重新运行脚本。")
    # An absolute SQLite URL must not make the new process write into the old installation.
    explicit = settings.get("SEAL_DATABASE_URL")
    if os.environ.get("SEAL_DATABASE_URL"):
        raise SystemExit("启动环境指定了 SEAL_DATABASE_URL。请先取消该变量，再导入本机台账。")
    if not explicit:
        return
    url = make_url(explicit)
    if url.get_backend_name() != "sqlite" or not url.database:
        raise SystemExit("检测到自定义数据库。已停止自动迁移，未连接或更改外部数据库。")
    db = (old / url.database).resolve()
    if not db.is_relative_to(old / ".data"):
        raise SystemExit("数据库位于旧版 .data 之外。已停止，避免两个版本共用原库。")
    relative = db.relative_to(old)
    if not (staged / relative).is_file():
        raise SystemExit("未在旧版 .data 中找到配置指定的数据库，已停止。")
    if Path(url.database).is_absolute():
        adjusted = url.set(database="./" + relative.as_posix())
        set_key(str(env), "SEAL_DATABASE_URL", str(adjusted), encoding="utf-8-sig")
        print("新配置中的数据库路径已改为新目录下的相对路径。")


def migrate(old, target):
    old = old.resolve()
    marker = target / ".git/seal-import-080"
    if marker.exists():
        return
    if any(os.path.lexists(target / p) for p in (".env", ".data")):
        raise SystemExit(
            "SealCode 已有配置或数据，未覆盖。如需直接使用现有数据，请在此运行 uv run start.py。"
        )
    if not (old / ".env").is_file() and not (old / ".data").is_dir():
        # Some 0.8 archives have an additional Seal/ directory.
        old = old / "Seal"
    if not (old / ".env").is_file() and not (old / ".data").is_dir():
        raise SystemExit("未找到 Seal0.8.0 的 .env 或 .data，未启动空台账。请核对旧目录。")
    if old == target or old.is_relative_to(target) or target.is_relative_to(old):
        raise SystemExit("新旧部署目录必须相互独立。")
    before = contents(old)
    if not any((old / key).is_file() for key in before):
        raise SystemExit("旧目录没有可导入的文件，已停止。")
    print(f"正在从 {old} 复制配置与数据，旧目录保持不变。", flush=True)
    with tempfile.TemporaryDirectory(prefix="seal-import-", dir=target / ".git") as folder:
        stage = Path(folder)
        for key in before:
            source, copy = old / key, stage / key
            if source.is_dir():
                copy.mkdir(mode=0o700, parents=True, exist_ok=True)
            else:
                copy.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                shutil.copyfile(source, copy)
                copy.chmod(0o600)
                if not filecmp.cmp(source, copy, shallow=False):
                    raise SystemExit("文件校验失败，请停止旧服务后重试。")
        check_config(stage, old)
        count = 0
        for file in (stage / ".data").rglob("*"):
            if file.is_file() and file.suffix.lower() in {".db", ".sqlite", ".sqlite3"}:
                with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as conn:
                    if conn.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                        raise SystemExit("数据库完整性检查未通过，原库未改动。")
                count += 1
        if contents(old) != before:
            raise SystemExit("复制期间旧数据发生变化。请停止旧版服务后重试。")
        with ExitStack() as undo:
            for name in (".env", ".data"):
                source, dest = stage / name, target / name
                if not source.exists():
                    continue
                if os.path.lexists(dest):
                    raise SystemExit("目标目录已发生变化，已停止导入。")
                source.rename(dest)
                undo.callback(dest.rename, source)
            marker.touch(mode=0o600, exist_ok=False)
            undo.pop_all()
        print(f"首次迁移完成。已校验 {count} 个 SQLite 数据库，以后启动不再导入。")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        migrate(Path(sys.argv[1]), Path.cwd())
    except (OSError, ValueError, OverflowError, sqlite3.Error, ArgumentError):
        raise SystemExit(
            "无法完成迁移。请核对文件权限、可用空间、旧配置及数据库完整性。原部署未改动。"
        ) from None
