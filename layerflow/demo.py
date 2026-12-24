"""An explicitly requested, separate demo built from synthetic Office fixtures."""

from __future__ import annotations

import zipfile
from pathlib import Path

from .automation import JobSpec, ScheduleSpec
from .builtin_tools import EXAMPLES
from .engine import Engine
from .locations import DEMO_FOLDERS, DEMO_SHARE, Folders
from .models import FolderPreset, Rule, Selection, default_rules
from .paths import Problem, linked
from .platform import Platform

SAMPLES = Path(__file__).with_name("samples") / "demo.zip"
SAMPLE_TOOLS = (
    ("部門別予算の合計", "csv_summary"),
    ("案内先の重複を整理", "unique_lines"),
    ("土日を除く 5 日後の期日", "date_offset"),
)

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
        if not _synthetic(marker):
            raise Problem("デモ専用のフォルダを確認してください。")
        sample_jobs(engine)
        sample_folders(engine)
        return
    if (
        linked(marker)
        or ws.customized
        or any(ws.plugins.iterdir())
        or any(ws.bronze.iterdir())
        or any(p.name != ".layerflow-work" for p in ws.silver.iterdir())
        or db.rules() != dict(default_rules())
        or db.history()
        or db.folder_presets()
        or Platform(engine).automation.jobs()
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
    sample_folders(engine)


def _initial_jobs(platform: Platform):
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
    name, tool_id = SAMPLE_TOOLS[0]
    platform.save_job(JobSpec(name=name, tool_id=tool_id, arguments=EXAMPLES[tool_id]))


def _synthetic(marker: Path) -> bool:
    return (
        not linked(marker)
        and marker.is_file()
        and marker.stat().st_size == len(b"synthetic")
        and marker.read_bytes() == b"synthetic"
    )


def sample_jobs(engine: Engine):
    """Only seed known local examples in a synthetic demo, including an existing 2.0 demo."""
    ws = engine.ws
    legacy = ws.state / "sample-jobs"
    marker = ws.state / "sample-tools"
    if (
        marker.exists()
        or linked(marker)
        or not _synthetic(ws.state / "demo")
        or ws.customized
        or (ws.home / "layerflow.toml").exists()
        or engine.db.rules() != DEMO_RULES
        or engine.db.settings().watch
    ):
        return
    platform = Platform(engine, "demo")
    if not _synthetic(legacy):
        if legacy.exists() or linked(legacy) or platform.jobs() or platform.schedules():
            return
        _initial_jobs(platform)
        legacy.write_bytes(b"synthetic")

    # Never run a user-edited job even if it has the same name as an example.
    jobs = {job["name"]: job for job in platform.jobs()}
    completed = {row["job_id"] for row in engine.db.history() if row["origin"] == "demo"}
    for name, tool_id in SAMPLE_TOOLS:
        arguments = EXAMPLES[tool_id]
        job = jobs.get(name)
        if job is None:
            if tool_id == "csv_summary":
                continue  # Respect a deleted example in an older demo.
            job = platform.save_job(JobSpec(name=name, tool_id=tool_id, arguments=arguments))
            if tool_id == "date_offset":
                platform.save_schedule(
                    ScheduleSpec(
                        job_id=job["id"],
                        frequency="weekly",
                        weekdays=[0, 1, 2, 3, 4],
                        time="09:00",
                        enabled=False,
                    )
                )
        if (
            job["origin"] == "demo"
            and job["tool_id"] == tool_id
            and job["arguments"] == arguments
            and not job.get("problem")
            and job["id"] not in completed
        ):
            run_id = platform.run_job(job["id"], etag=job["etag"], background=False)
            if engine.db.run(run_id)["status"] != "success":
                raise Problem(f"サンプルの実行に失敗しました。{name}")
    marker.write_bytes(b"synthetic")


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


def sample_folders(engine: Engine):
    """Offer a real switch in a synthetic demo without changing the current settings."""
    ws = engine.ws
    marker = ws.state / "sample-folders"
    if (
        marker.exists()
        or linked(marker)
        or not _synthetic(ws.state / "demo")
        or ws.customized
        or (ws.home / "layerflow.toml").exists()
        or engine.db.folder_presets()
        or engine.db.rules() != DEMO_RULES
    ):
        return
    prepare_folder_demo(ws.home)
    share = ws.home / DEMO_SHARE
    source, dest = (str(share / DEMO_FOLDERS[k]) for k in ("bronze", "silver"))
    book = Folders(ws, engine.db, limited=True)
    for item in (
        FolderPreset(
            kind="pair",
            name="全社資料",
            bronze=str(ws.bronze),
            silver=str(ws.silver),
            bronze_read_only=False,
        ),
        FolderPreset(kind="pair", name="部門資料", bronze=source, silver=dest),
        FolderPreset(kind="bronze", name="営業部", bronze=str(ws.bronze / "営業部")),
        FolderPreset(kind="bronze", name="経理部", bronze=str(ws.bronze / "経理部")),
        FolderPreset(kind="silver", name="部門用の出力先", silver=dest),
    ):
        try:
            book.save_preset(item)
        except (OSError, Problem):
            # A user may have removed or changed the synthetic folders already.
            continue
    marker.write_bytes(b"synthetic")
