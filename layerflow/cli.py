"""Command line launcher for ToolDock and its LayerFlow document module."""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import tomllib
import webbrowser
from pathlib import Path

from pydantic import ValidationError

from .catalog import Catalog
from .engine import Engine, Session
from .models import Selection
from .paths import Problem, Workspace
from .platform import Platform, Scheduler


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(
        prog="layerflow",
        description="ToolDock で Python ツールの登録、ジョブの実行、定期実行、LayerFlow の資料変換を管理します。",
    )
    cli.add_argument(
        "--home",
        default=os.getenv("LAYERFLOW_HOME"),
        help="ワークスペースの場所。省略時はカレントディレクトリの data",
    )
    sub = cli.add_subparsers(dest="command")
    sub.add_parser("init", help="フォルダと初期ルールを用意")
    for name in ("serve", "demo"):
        p = sub.add_parser(name, help="GUI を起動" if name == "serve" else "独立したデモを起動")
        p.add_argument("--port", type=int, default=8765)
        p.add_argument("--open", action="store_true", help="起動後にブラウザを開く")
        p.add_argument("--cloud-preview", action="store_true", help=argparse.SUPPRESS)
    sub.add_parser("rules", help="登録済みの変換ルールを一覧表示")
    scripts = sub.add_parser("scripts", help="スクリプトを確認・登録")
    scripts.add_argument("--register", metavar="ID", help="確認済みのローカル関数を登録")
    sub.add_parser("tools", help="ツールの一覧と引数の定義を表示")
    tool = sub.add_parser("tool", help="ツールを実行")
    tool.add_argument("tool_id")
    tool.add_argument("--args", default="{}", help="JSON オブジェクト")
    tool.add_argument("--dry-run", action="store_true")
    sub.add_parser("jobs", help="保存済みジョブを表示")
    task = sub.add_parser("run-job", help="保存済みジョブを実行")
    task.add_argument("job_id")
    sub.add_parser("schedules", help="定期実行の一覧を表示")
    scheduling = sub.add_parser("scheduler", help="定期実行を開始")
    scheduling.add_argument(
        "--once", action="store_true", help="期限を迎えたジョブを一度チェックして終了"
    )
    sub.add_parser("history", help="直近の実行履歴")
    run = sub.add_parser("run", help="有効なルールで変換。省略時は一括実行")
    choice = run.add_mutually_exclusive_group()
    choice.add_argument("--rule", metavar="ID")
    choice.add_argument("--script", metavar="ID", help="ルールの条件を使わず拡張子に従い実行")
    run.add_argument("--file", action="append", help="Bronze 内の相対パス。複数指定可")
    run.add_argument("--force", action="store_true")
    run.add_argument("--dry-run", action="store_true", help="入力と出力先のみ確認")
    search = sub.add_parser("search", help="Silver 内の本文を検索")
    search.add_argument("query")
    mcp = sub.add_parser("mcp", help="MCP サーバーを標準入出力で起動")
    mcp.add_argument("--allow-run", action="store_true", help="公開されたツールや変換ルールの実行も許可")
    mcp.add_argument(
        "--no-layerflow",
        action="store_true",
        help="LayerFlow の資料管理を公開せず、AI に許可された関数だけを対象にする（--allow-tools を含む）",
    )
    mcp.add_argument(
        "--allow-tools", action="store_true", help="AI が利用できるツール・ジョブ・スケジュールを公開"
    )
    mcp.add_argument(
        "--allow-schedule", action="store_true", help="ツールの実行とジョブ・スケジュールの管理も許可"
    )
    return cli


def show(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = parser().parse_args()
    if not args.command:
        args = parser().parse_args(["--home", args.home or "data", "serve"])
    try:
        if getattr(args, "cloud_preview", False) and args.command != "demo":
            raise Problem("クラウドプレビューには専用のデモ環境を使用してください。")
        home = args.home or ("demo-data" if args.command == "demo" else "data")
        no_layerflow = args.command == "mcp" and args.no_layerflow
        engine = Engine(
            Workspace.open(Path(home), platform_only=no_layerflow),
            platform_only=no_layerflow,
            allow_offline=args.command
            in (
                "serve",
                "demo",
                "mcp",
                "scheduler",
                "jobs",
                "schedules",
                "tools",
                "tool",
                "run-job",
                "scripts",
                "history",
            ),
        )
        db = engine.db
        platform = Platform(engine, "cli", include_documents=not no_layerflow)
        match args.command:
            case "init":
                show({name: str(getattr(engine.ws, name)) for name in ("bronze", "silver", "plugins")})
            case "serve" | "demo":
                import uvicorn

                from .web import create_app

                if args.command == "demo":
                    from .demo import load_demo

                    load_demo(engine)
                preview = os.getenv("CODEX_PREVIEW_HOST", "") if args.cloud_preview else ""
                if args.cloud_preview and not preview:
                    raise Problem("Cloud プレビューのホスト名が設定されていません。")
                host = "0.0.0.0" if preview else "127.0.0.1"
                if not 1 <= args.port <= 65535:
                    raise Problem("ポートは 1〜65535 の範囲で指定してください。")
                timer = None
                if args.open:
                    timer = threading.Timer(
                        1.2, webbrowser.open, args=(f"http://127.0.0.1:{args.port}",)
                    )
                    timer.daemon = True
                    timer.start()
                try:
                    uvicorn.run(
                        create_app(engine, preview_host=preview),
                        host=host,
                        port=args.port,
                        access_log=False,
                        log_level="info",
                    )
                finally:
                    if timer:
                        timer.cancel()
            case "scripts":
                scripts, warnings = db.scripts()
                if args.register:
                    if args.register not in scripts:
                        raise Problem("指定した関数が見つかりません。")
                    db.approve(args.register, scripts[args.register].checksum, True)
                    scripts, warnings = db.scripts()
                show({"scripts": [s.public() for s in scripts.values()], "warnings": warnings})
            case "tools":
                show(platform.tools())
            case "jobs":
                show(platform.jobs())
            case "schedules":
                show(platform.schedules())
            case "scheduler":
                scheduler = Scheduler(Session(engine))
                if args.once:
                    show({"runs": scheduler.tick(background=False)})
                else:
                    try:
                        scheduler.loop()
                    except KeyboardInterrupt:
                        scheduler.close()
            case "tool" | "run-job":
                if args.command == "tool":
                    inputs = json.loads(args.args)
                    if args.dry_run:
                        show(platform.preview(args.tool_id, inputs))
                        return 0
                    key = platform.run(args.tool_id, inputs, background=False)
                else:
                    key = platform.run_job(args.job_id, background=False)
                result = db.run(key)
                show(result)
                if result["status"] not in ("success", "skipped"):
                    return 1
            case "rules":
                show({key: rule.model_dump() for key, rule in db.rules().items()})
            case "history":
                show(db.history())
            case "run":
                selection = Selection(
                    rule_id=args.rule, script_id=args.script, files=args.file, force=args.force
                )
                if args.dry_run:
                    show(engine.preview(selection))
                else:
                    key = engine.submit(selection, background=False, origin="cli")
                    result = db.run(key)
                    show(result)
                    if result["status"] not in ("success", "skipped"):
                        return 1
            case "search":
                show(Catalog(engine).search(args.query))
            case "mcp":
                from .ai import server

                server(
                    engine,
                    allow_run=args.allow_run,
                    allow_tools=args.allow_tools,
                    allow_schedule=args.allow_schedule,
                    no_layerflow=no_layerflow,
                ).run(transport="stdio")
    except (Problem, OSError, json.JSONDecodeError, ValidationError, tomllib.TOMLDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0
