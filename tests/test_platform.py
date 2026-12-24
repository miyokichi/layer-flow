"""Run actual workers through the shared service and scheduler without wall-clock waits."""

from datetime import UTC, datetime, timedelta

import pytest

from layerflow.automation import Busy, JobSpec, ScheduleSpec
from layerflow.engine import Session
from layerflow.models import Selection
from layerflow.paths import Problem
from layerflow.platform import Platform, Scheduler


@pytest.fixture
def advance(monkeypatch):
    current = datetime(2026, 1, 1, tzinfo=UTC)
    monkeypatch.setattr("layerflow.automation._clock", lambda: current)

    def step():
        nonlocal current
        current += timedelta(hours=1)

    return step


@pytest.fixture
def scheduler(engine):
    scheduler = Scheduler(Session(engine))
    yield scheduler
    scheduler.close()


STATS = JobSpec(name="件数確認", tool_id="text_stats", arguments={"text": "aA\n社内", "keyword": "A"})
CONVERT = JobSpec(name="資料更新", tool_id="layerflow.convert", arguments={"rule_id": "texts"})


def hourly(platform, spec):
    job = platform.save_job(spec)
    timing = ScheduleSpec(job_id=job["id"], frequency="interval")
    preview = platform.preview_schedule(timing)
    row = platform.save_schedule(timing, job_etag=preview["job_etag"])
    assert row["next_run"] == preview["next_runs"][0]
    return job, row


def test_ai_created_job_runs_once_in_shared_history(engine, scheduler, advance):
    job, row = hourly(Platform(engine, "mcp"), STATS)
    assert job["arguments"]["ignore_case"] is True
    assert job["origin"] == row["origin"] == "mcp"
    assert not scheduler.tick()
    advance()
    [key] = scheduler.tick()
    engine.thread.join(timeout=15)
    assert not engine.thread.is_alive()
    run = engine.db.run(key)
    assert run["origin"] == "schedule" and run["status"] == "success"
    assert run["label"] == job["name"] and run["revision"] == job["revision"]
    assert run["job_id"] == job["id"] and run["schedule_id"] == row["id"]
    assert run["arguments"] == job["arguments"]
    assert run["result"] == {"characters": 5, "non_whitespace": 4, "lines": 2, "keyword_matches": 2}
    assert Platform(engine).schedules()[0]["last_run_id"] == key
    assert [r["id"] for r in engine.db.history(visibility="ai")] == [key]
    assert not Scheduler(Session(engine)).tick()


def test_recurring_conversion_replans_files_and_checks_rule_revision(engine, source, scheduler, advance):
    job, row = hourly(Platform(engine, "mcp"), CONVERT)
    advance()
    [empty] = scheduler.tick(background=False)
    assert engine.db.run(empty)["total"] == 0
    original = source()
    advance()
    [key] = scheduler.tick(background=False)
    run = engine.db.run(key)
    assert run["success"] == 1 and run["tool_id"] == "layerflow.convert"
    assert run["schedule_id"] == row["id"] and run["job_id"] == job["id"]
    output = engine.ws.silver / run["items"][0]["files"][0]
    assert output.read_text("utf-8") == original.read_text("utf-8")
    advance()
    [skip] = scheduler.tick(background=False)
    assert engine.db.run(skip)["skipped"] == 1
    rule = engine.db.rules()["texts"]
    rule.destination = "変更後"
    engine.db.save_rule(rule, "texts")
    advance()
    assert not scheduler.tick(background=False)
    platform = Platform(engine)
    assert platform.jobs()[0]["problem"] and not Platform(engine, "mcp").jobs()
    [paused] = platform.schedules()
    assert not paused["enabled"] and paused["last_run_id"] == skip and paused["last_error"]
    assert not (engine.ws.silver / "変更後").exists()
    with pytest.raises(Problem, match="変更"):
        platform.toggle(row["id"], True)
    revised = platform.save_job(CONVERT, key=job["id"], etag=job["etag"])
    assert revised["revision"] != job["revision"]
    assert not platform.schedules()[0]["enabled"]
    platform.toggle(row["id"], True)
    advance()
    [fresh] = scheduler.tick(background=False)
    assert engine.db.run(fresh)["success"] == 1
    assert (engine.ws.silver / "変更後").is_dir()


def test_tool_invocation_and_legacy_conversion_share_the_lock(engine, source, advance, scheduler):
    source()
    platform = Platform(engine)
    job, row = hourly(platform, STATS)
    advance()
    with engine.exclusive():
        with pytest.raises(Busy):
            engine.submit(Selection(), background=False)
        with pytest.raises(Busy):
            platform.run_job(job["id"], background=False)
        assert scheduler.tick(background=False) == []
    assert not engine.db.history()
    assert platform.schedules() == [row]
    [key] = scheduler.tick(background=False)
    assert engine.db.run(key)["status"] == "success"
    assert engine.db.run(engine.submit(Selection(), background=False))["success"] == 1


def test_stale_schedule_preview_and_stale_job_cannot_submit(engine, advance):
    gui = Platform(engine)
    job, row = hourly(gui, STATS)
    timing = ScheduleSpec(job_id=job["id"], frequency="daily")
    preview = gui.preview_schedule(timing)
    cli = Platform(engine, "cli")
    cli.save_job(STATS.model_copy(update={"arguments": {"text": "別の文章"}}), key=job["id"])
    with pytest.raises(Problem, match="変更"):
        gui.save_schedule(timing, job_etag=preview["job_etag"])
    with pytest.raises(Problem, match="変更"):
        gui.toggle(row["id"], True, etag=row["etag"])
    with pytest.raises(Problem, match="変更"):
        gui.run_job(job["id"], etag=job["etag"], background=False)
    assert not engine.db.history() and not gui.schedules()[0]["enabled"]


def test_direct_converter_plan_and_layerflow_tools(engine, source):
    gui = Platform(engine)
    ai = Platform(engine, "mcp")
    direct = "normalize_text"
    source()
    args = {"folder": "営業部", "destination": "試行"}
    preview = gui.preview(direct, args)
    assert preview["plan"]["total"] == 1
    with pytest.raises(Problem):
        ai.run(direct, args, background=False)
    source("営業部/追加.txt", "追加資料")
    with pytest.raises(Problem, match="変更"):
        gui.run(direct, args, plan_token=preview["plan"]["plan_token"], background=False)
    key = gui.run(direct, args, background=False)
    assert engine.db.run(key)["success"] == 2
    assert not engine.db.history(visibility="ai")
    matches = ai.run("layerflow.search", {"query": "追加資料"}, background=False)
    [match] = engine.db.run(matches)["result"]["matches"]
    assert match["source"] == "営業部/追加.txt" and match["path"].startswith("試行/")
    inventory = ai.run("layerflow.inventory", {}, background=False)
    assert engine.db.run(inventory)["result"]["bronze"] == 2


def test_tool_permissions_and_code_change_are_checked_before_dispatch(
    engine, register, scheduler, advance
):
    path = register(
        """from layerflow import tool
@tool(name="社内限定", allow_ai=False)
def internal(number: int=4) -> int:
    return number + 1
@tool(name="手動限定", schedulable=False)
def manual() -> str:
    return "ok"
""",
        "internal",
    )
    engine.db.approve("manual", engine.db.scripts()[0]["manual"].checksum, True)
    gui = Platform(engine)
    job, row = hourly(gui, JobSpec(tool_id="internal", name="限定処理"))
    ai = Platform(engine, "mcp")
    assert ai.jobs() == ai.schedules() == []
    with pytest.raises(Problem):
        ai.run_job(job["id"], background=False)
    with pytest.raises(Problem):
        ai.toggle(row["id"], False)
    manual = gui.save_job(JobSpec(tool_id="manual", name="都度実行"))
    with pytest.raises(Problem) as denied:
        gui.save_schedule(ScheduleSpec(job_id=manual["id"], frequency="daily"))
    assert denied.value.code == 403
    advance()
    [key] = scheduler.tick(background=False)
    assert engine.db.run(key)["result"] == 5
    assert not engine.db.history(visibility="ai")
    path.write_text(path.read_text("utf-8").replace("number + 1", "number + 2"), encoding="utf-8")
    scripts, _ = engine.db.scripts()
    engine.db.approve("internal", scripts["internal"].checksum, True)
    advance()
    assert not scheduler.tick(background=False)
    [paused] = Platform(engine).schedules()
    assert not paused["enabled"] and paused["last_error"]
    assert len(engine.db.history()) == 1
