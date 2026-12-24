"""An explicitly requested, separate demo built from synthetic Office fixtures."""

from __future__ import annotations

import zipfile
from pathlib import Path

from .automation import JobSpec, ScheduleSpec
from .engine import Engine
from .locations import DEMO_FOLDERS, DEMO_SHARE
from .models import Rule, Selection, default_rules
from .paths import Problem
from .platform import Platform

SAMPLES = Path(__file__).with_name("samples") / "demo.zip"

DEMO_RULES = {
    "slides": Rule(
        name="提案資料の変換",
        script_id="pptx_to_md",
        folder="営業部/提案資料",
        destination="提案資料",
        extensions=[".pptx"],
    ),
    "sheets": Rule(
        name="売上データの CSV 化",
        script_id="excel_to_csv",
        folder="経理部/月次売上",
        destination="売上データ",
        extensions=[".xlsx"],
    ),
    "documents": Rule(
        name="議事録の整理",
        script_id="docx_to_md",
        folder="全社共有/議事録",
        destination="議事録",
        extensions=[".docx"],
    ),
    "pdf": Rule(
        name="社内規程のテキスト抽出",
        script_id="pdf_to_text",
        folder="人事部/社内規程",
        destination="規程集",
        extensions=[".pdf"],
    ),
    "texts": Rule(
        name="開発メモの文字コード統一",
        script_id="normalize_text",
        folder="開発部/メモ",
        destination="開発メモ",
        extensions=[".txt"],
        enabled=False,
    ),
}


def load_demo(engine: Engine) -> None:
    ws, db = engine.ws, engine.db
    marker = ws.state / "demo"
    if marker.exists():
        sample_jobs(engine)
        return
    if (
        any(ws.bronze.iterdir())
        or any(p.name != ".layerflow-work" for p in ws.silver.iterdir())
        or db.rules() != dict(default_rules())
        or db.history()
        or db.settings().watch
        or (ws.home / "layerflow.toml").exists()
    ):
        raise Problem("デモは空の専用フォルダで起動してください。")
    for key, rule in DEMO_RULES.items():
        db.save_rule(rule, key)
    with zipfile.ZipFile(SAMPLES) as archive:

        def add(name):
            with archive.open(name) as stream:
                ws.add(name, stream)

        initial = [name for name in archive.namelist() if "新規" not in name]
        for name in initial:
            add(name)
        for key in ("pdf", "documents", "sheets", "slides"):
            run_id = engine.submit(Selection(rule_id=key), origin="demo", background=False)
            run = db.run(run_id)
            if run["status"] != "success":
                raise Problem(f"サンプルの読み込みに失敗しました。{run['items']}")
        for name in archive.namelist():
            if name not in initial:
                add(name)
    marker.write_text("synthetic", encoding="utf-8")
    sample_jobs(engine)


def sample_jobs(engine: Engine):
    """Offer examples once in a synthetic demo, without starting any automations."""
    marker = engine.ws.state / "sample-jobs"
    if marker.exists() or engine.db.rules() != DEMO_RULES or engine.ws.customized:
        return
    platform = Platform(engine, "demo")
    if platform.jobs() or platform.schedules():
        return
    job = platform.save_job(
        JobSpec(name="月次売上の更新", tool_id="layerflow.convert", arguments={"rule_id": "sheets"})
    )
    platform.save_schedule(
        ScheduleSpec(job_id=job["id"], frequency="monthly", day=1, time="09:00", enabled=False)
    )
    platform.save_job(
        JobSpec(
            name="出張精算の関連資料を抽出", tool_id="layerflow.search", arguments={"query": "出張精算"}
        )
    )
    platform.save_job(
        JobSpec(
            name="部門別予算の合計",
            tool_id="csv_summary",
            arguments={"csv_text": "部門,予算\n営業,180000\n人事,60000\n開発,120000", "column": "予算"},
        )
    )
    marker.write_text("synthetic", encoding="utf-8")


def prepare_folder_demo(home: Path):
    """Provide a second pair of folders for testing without opening host paths."""
    share = home / DEMO_SHARE
    if share.exists() or share.is_symlink():
        return
    source = share / DEMO_FOLDERS["bronze"]
    output = share / DEMO_FOLDERS["silver"]
    source.mkdir(parents=True)
    output.mkdir()
    with zipfile.ZipFile(SAMPLES) as archive:
        for suffix in (".pptx", ".xlsx"):
            entry = next(name for name in archive.namelist() if name.endswith(suffix))
            target = source / entry
            target = target.with_name("共有_" + target.name)
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(archive.read(entry))
