"""Start the full single-user Seal workspace and reload after local settings change."""

import argparse
import os
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from pydantic_settings import SettingsError

from backend.api import create_app
from backend.contracts import Problem
from backend.database import Database
from backend.local import LocalConfig, preload
from backend.pof import accept


def main():
    parser = argparse.ArgumentParser(description="Seal 个人工作台")
    parser.add_argument("--port", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    os.chdir(Path(__file__).resolve().parent)
    if os.name == "posix":
        os.umask(0o077)
    if not Path("apps/web/dist/index.html").is_file():
        raise SystemExit("请先运行 npm --prefix apps/web ci 和 npm --prefix apps/web run build")
    local = LocalConfig(Path(".env"))
    port = args.port or local.base.port
    setup = "?view=connections&setup=local" if not local.base.access_key else ""
    print(f"Seal · http://127.0.0.1:{port}/{setup}  登录用户名 seal", flush=True)
    cfg = local.boot()
    if local.notice:
        print(local.notice, flush=True)
    while True:
        migrations = Config("alembic.ini")
        migrations.attributes["database_url"] = cfg.database_url
        command.upgrade(migrations, "head")
        db = Database(cfg.database_url)
        if local.reconnect:
            preload(cfg, db)
        report = None
        if local.reconnect and cfg._team and cfg.pof_verify and cfg._roster is not None:
            try:
                report = accept(cfg, db)
            except Problem as exc:
                local.notice = "采集核验未完成。" + exc.message
        app = create_app(cfg, db, pilot=report, local=local)
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, proxy_headers=False)
        )
        local.restart = lambda current=server: setattr(current, "should_exit", True)
        server.run()
        if local.pending is None:
            break
        cfg = local.activate()


if __name__ == "__main__":
    try:
        main()
    except (ValidationError, SettingsError, ValueError, OSError, KeyError):
        raise SystemExit("启动失败，请核对 .env 的格式、连接配置和本机数据目录权限。") from None
