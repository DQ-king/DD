"""Start the scoped UK POF pilot on a computer authorized to access Jira."""

import argparse
import getpass
import json
import os
import sys
import warnings
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from pydantic import SecretStr

from backend.api import create_app
from backend.contracts import Problem
from backend.database import Database
from backend.pof import PilotSettings, accept, configure_team, discover


def with_team_models(cfg, path):
    """Load only the model gateway fields from the local file and process environment."""
    fields = (
        "model_enabled",
        "openai_key",
        "openai_model",
        "openai_models",
        "gemini_key",
        "gemini_model",
        "gemini_models",
        "dsh_key",
        "dsh_url",
        "dsh_allow_loopback",
        "dsh_model",
        "dsh_models",
        "kimi_key",
        "kimi_url",
        "kimi_model",
        "kimi_models",
    )
    values = {}
    try:
        local = dotenv_values(path, encoding="utf-8-sig", interpolate=False)
        for field in fields:
            name = "SEAL_" + field.upper()
            value = os.environ.get(name, local.get(name))
            if value is not None:
                values[field] = json.loads(value) if field.endswith("_models") else value
        models = PilotSettings(**values)
    except (OSError, ValueError):
        raise Problem(
            422, "模型配置读取失败。请核对 .env 的布尔值、JSON 列表和模型服务地址。"
        ) from None
    return cfg.model_copy(update={field: getattr(models, field) for field in fields})


def read_secret(name, label, optional=False):
    value = os.environ.get(name, "")
    if not value:
        if not sys.stdin.isatty():
            if optional:
                return SecretStr("")
            raise Problem(422, f"请使用交互终端或在受保护的环境设置中配置 {name}。")
        with warnings.catch_warnings():
            # Do not let getpass fall back to echoing credentials.
            warnings.simplefilter("error", getpass.GetPassWarning)
            value = getpass.getpass(label + "（输入不回显） ")
    return SecretStr(value)


def main():
    parser = argparse.ArgumentParser(description="Seal · 英国 POF Jira 只读试点")
    parser.add_argument("--team", action="store_true", help="预加载 FMS 名单并配置团队，不采集事项")
    parser.add_argument(
        "--models", action="store_true", help="团队模式加载本地 .env 或环境变量中的模型配置"
    )
    parser.add_argument("--port", type=int, default=3010)
    parser.add_argument("--check", action="store_true", help="检查后退出，不启动工作台")
    parser.add_argument("--types", nargs="+", default=[], help="限定 FEL2WD 非子任务类型 ID")
    args = parser.parse_args()
    if args.models and not args.team:
        parser.error("--models 需与 --team 一起使用")
    os.chdir(Path(__file__).resolve().parent)
    if os.name == "posix":
        os.umask(0o077)
    print("Seal · 英国 POF · FEL2WD · 只读", "团队配置" if args.team else "当前账号")
    if not args.check and not Path("apps/web/dist/index.html").is_file():
        raise Problem(422, "请使用含前端页面的完整包，或先构建页面。")
    token = read_secret("SEAL_JIRA_TOKEN", "Jira Data Center 个人访问令牌")
    key = read_secret("SEAL_ACCESS_KEY", "本次工作台登录口令，请自设至少 16 位英文、数字或符号")
    print("1/3  核验当前账号、英国 POF 浏览权限和项目类型。", flush=True)
    cfg = discover(token, key, "sqlite:///./.data/uk-pof.db", args.types)
    if args.models:
        cfg = with_team_models(cfg, Path(".env"))
        print(
            "模型服务已启用。"
            if cfg.model_enabled
            else "模型服务已关闭。可在 .env 中设置 SEAL_MODEL_ENABLED=true。"
        )
    migrations = Config("alembic.ini")
    migrations.attributes["database_url"] = cfg.database_url
    command.upgrade(migrations, "head")
    db = Database(cfg.database_url)
    try:
        report = None
        location = ""
        if args.team:
            print("2/3  配置 GitLab 与飞书。可直接回车跳过，稍后重启补齐。")
            gitlab = read_secret("SEAL_GITLAB_TOKEN", "GitLab read_api 令牌", optional=True)
            app_id = read_secret("SEAL_FEISHU_APP_ID", "飞书应用 ID", optional=True)
            secret = read_secret("SEAL_FEISHU_APP_SECRET", "飞书应用密钥") if app_id else None
            print("3/3  读取 FMS 候选名单，不自动添加人员。", flush=True)
            configure_team(cfg, db, gitlab=gitlab, app_id=app_id, app_secret=secret)
            if cfg._roster is None:
                if args.check:
                    raise Problem(503, cfg._roster_notice)
                print(cfg._roster_notice)
            else:
                print(f"已读取 {len(cfg._roster.people)} 名候选人。", cfg._roster.note)
            location = "?view=connections&setup=people"
        else:
            print(
                f"2/3  已核准 {len(cfg.kinds)} 种事项类型。开始两轮只读查询和去重核对。", flush=True
            )
            report = accept(cfg, db)
            print(f"3/3  {report.start} 至 {report.through} · 两次结果一致，共 {report.count} 项。")
            if report.sample:
                print(
                    "单条回读一致。", "本地跟进记录可查看。" if report.flow else "没有未完成事项。"
                )
            else:
                print("未匹配到事项，未验证单条回读、实际去重或起草。")
        if args.check:
            return
        print(
            f"工作台 http://127.0.0.1:{args.port}/{location}  用户名 seal，密码为工作台登录口令。",
            flush=True,
        )
        uvicorn.run(
            create_app(cfg, db, pilot=report),
            host="127.0.0.1",
            port=args.port,
            access_log=False,
            proxy_headers=False,
        )
    finally:
        db.engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Problem as exc:
        raise SystemExit("试点已停止 · " + exc.message) from None
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("已取消。") from None
    except Exception as exc:  # noqa: BLE001 - suppress sensitive configuration and response details
        raise SystemExit(
            f"试点启动失败（{type(exc).__name__}）。请检查本地数据目录和运行环境。"
        ) from None
