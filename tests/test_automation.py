"""Calendar boundaries, persisted definitions and safe scheduler dispatch."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from layerflow.automation import Automation, Busy, JobSpec, ScheduleSpec, next_runs
from layerflow.paths import Problem, Workspace
from layerflow.store import Store

START = datetime(2026, 1, 5, tzinfo=UTC)  # Monday at 09:00 in Tokyo
JOB = JobSpec(name="営業部　月報", tool_id="layerflow.convert", arguments={"files": ["営業部/a.xlsx"]})


@pytest.fixture
def clock(monkeypatch):
    current = [START]
    monkeypatch.setattr("layerflow.automation._clock", lambda: current[0])

    def advance(minutes):
        current[0] += timedelta(minutes=minutes)

    return advance


@pytest.fixture
def workspace(tmp_path):
    return Workspace.open(tmp_path / "資料")


@pytest.fixture
def automation(workspace, clock):
    return Automation(Store(workspace))


def recurring(manager):
    job = manager.save_job(JOB, "v1", origin="cli")
    schedule = manager.save_schedule(
        ScheduleSpec(job_id=job["id"], frequency="interval", interval_minutes=3), origin="mcp"
    )
    return job, schedule


@pytest.mark.parametrize(
    "settings",
    [
        {"interval_minutes": 0},
        {"interval_minutes": True},
        {"interval_minutes": 525601},
        {"frequency": "weekly", "weekdays": []},
        {"weekdays": [-1]},
        {"weekdays": [7]},
        {"weekdays": [True]},
        {"day": 32},
        {"time": "24:00"},
        {"time": "9:00"},
        {"time": "00:60"},
        {"frequency": "unsupported"},
        {"timezone": "JST"},
        {"enabled": "yes"},
        {"job_id": " "},
        {"unexpected": True},
    ],
)
def test_invalid_schedule(settings):
    with pytest.raises(ValidationError):
        ScheduleSpec.model_validate({"job_id": "example", "frequency": "daily"} | settings)


@pytest.mark.parametrize(
    "changes",
    [
        {"name": " "},
        {"name": "two\nlines"},
        {"tool_id": " "},
        {"arguments": {"x": float("nan")}},
        {"extra": 1},
    ],
)
def test_invalid_job(changes):
    with pytest.raises(ValidationError):
        JobSpec.model_validate(JOB.model_dump() | changes)


def test_calendar_previews(clock):
    daily = ScheduleSpec(job_id="test", frequency="daily", enabled=False)
    assert next_runs(daily, 1) == ["2026-01-06T00:00:00.000+00:00"]
    assert next_runs(daily.model_copy(update={"timezone": "UTC"}), 1) == [
        "2026-01-05T09:00:00.000+00:00"
    ]
    weekly = ScheduleSpec(job_id="test", frequency="weekly", weekdays=[4, 2, 0, 2])
    assert weekly.weekdays == [0, 2, 4]
    assert next_runs(weekly) == [
        "2026-01-07T00:00:00.000+00:00",
        "2026-01-09T00:00:00.000+00:00",
        "2026-01-12T00:00:00.000+00:00",
    ]
    monthly = ScheduleSpec(job_id="test", frequency="monthly", day=31, time="00:15")
    assert next_runs(monthly) == [
        "2026-01-30T15:15:00.000+00:00",
        "2026-03-30T15:15:00.000+00:00",
        "2026-05-30T15:15:00.000+00:00",
    ]
    clock(1440 * 756)  # January 2028
    leap = ScheduleSpec(job_id="test", frequency="monthly", day=29)
    assert next_runs(leap, 1) == ["2028-02-29T00:00:00.000+00:00"]


def test_job_and_schedule_lifecycle(automation, workspace, clock):
    revision = "x" * 256
    job = automation.save_job(JOB, revision)
    assert job["name"] == JOB.name and job["revision"] == revision
    assert job["arguments"] == JOB.arguments and job["origin"] == "gui"
    key = job["id"]
    with pytest.raises(Problem, match="同名"):
        automation.save_job(JOB, revision)
    spec = ScheduleSpec(job_id=key, frequency="interval")
    row = automation.save_schedule(spec, expected_job=job["etag"], origin="mcp")
    with pytest.raises(Problem, match="既に登録"):
        automation.save_schedule(spec.model_copy(update={"day": 23, "timezone": "UTC"}))
    again = Automation(Store(workspace))
    assert again.jobs() == [job] and again.schedules() == [row]
    clock(5)
    edited = again.save_schedule(spec, key=row["id"], origin="cli")
    assert edited["next_run"] == row["next_run"] and edited["origin"] == "cli"
    with pytest.raises(Problem, match="変更"):
        automation.toggle(row["id"], False, expected_schedule=row["etag"])
    renamed = JOB.model_copy(update={"name": "定例処理"})
    job2 = again.save_job(renamed, revision, key=key, origin="cli", expected_job=job["etag"])
    assert job2["origin"] == "cli" and again.schedule(row["id"]) == edited
    with pytest.raises(Problem, match="変更"):
        automation.save_schedule(spec, key=row["id"], expected_job=job["etag"])
    with pytest.raises(Problem, match="変更"):
        automation.delete_job(key, expected_job=job["etag"])
    changed = renamed.model_copy(update={"arguments": {"files": ["別資料.xlsx"]}})
    again.save_job(changed, revision, key=key)
    paused = automation.schedule(row["id"])
    assert not paused["enabled"] and paused["next_run"] is None and paused["last_error"]
    with pytest.raises(Problem, match="変更"):
        automation.toggle(row["id"], True, expected_job=job2["etag"])
    resumed = automation.toggle(row["id"], True, origin="mcp", expected_schedule=paused["etag"])
    assert resumed["origin"] == "mcp" and not resumed["last_error"]
    assert resumed["next_run"] == "2026-01-05T01:05:00.000+00:00"
    again.save_job(changed, "v2", key=key)
    assert not automation.schedule(row["id"])["enabled"]
    with pytest.raises(Problem, match="先に削除"):
        automation.delete_job(key)
    with pytest.raises(Problem, match="変更"):
        automation.delete_schedule(row["id"], expected_schedule=resumed["etag"])
    again.delete_schedule(row["id"])
    again.delete_job(key)
    assert automation.jobs() == automation.schedules() == []


def test_scopes_and_pause_on_folder_change(automation, workspace, clock):
    job, row = recurring(automation)
    other = replace(workspace, bronze=workspace.home / "別資料", revision="two", customized=True)
    automation.store.save_locations(other)
    clock(5)
    for read in (automation.jobs, automation.schedules, automation.due):
        with pytest.raises(Problem) as stale:
            read()
        assert stale.value.code == 409
    current = Automation(Store(other))
    assert current.jobs() == current.schedules() == []
    assert current.fire(row["id"], lambda *_: pytest.fail()) is None
    with pytest.raises(Problem) as hidden:
        current.job(job["id"])
    assert hidden.value.code == 404
    with pytest.raises(Problem):
        current.save_schedule(ScheduleSpec(job_id=job["id"], frequency="daily"))
    current.save_job(JOB, "v1")  # job name is unique per scope
    original = replace(workspace, revision="three")
    current.store.save_locations(original)
    back = Automation(Store(original))
    assert back.jobs() == [job]
    paused = back.schedule(row["id"])
    assert not paused["enabled"] and paused["last_error"] and not back.due()


def test_missed_slots_coalesce_and_worker_busy_retries(automation, clock, workspace):
    job, row = recurring(automation)
    assert automation.due() == []
    assert automation.fire(row["id"], lambda *_: pytest.fail()) is None
    clock(10)
    assert automation.due() == [row]

    def busy(*_):
        raise Busy()

    assert Busy().code == 409
    assert automation.fire(row["id"], busy) is None
    assert automation.due() == [row]
    other = Automation(Store(workspace))

    def submit(actual_job, actual_schedule):
        assert (actual_job, actual_schedule) == (job, row)
        # A second scheduler must not recover the live claim as abandoned.
        assert not other.due()
        assert other.fire(row["id"], lambda *_: pytest.fail()) is None
        with pytest.raises(Busy):
            other.toggle(row["id"], False)
        with pytest.raises(Busy):
            other.save_job(JOB, "v2", key=job["id"])
        # The normal run submission code can take SQLite's writer lock.
        with other.store.db() as db:
            db.execute("PRAGMA busy_timeout=0")
            db.execute("BEGIN IMMEDIATE")
        return "run-1"

    assert automation.fire(row["id"], submit) == "run-1"
    assert other.fire(row["id"], submit) is None
    result = other.schedule(row["id"])
    assert result["last_run_id"] == "run-1" and not result["last_error"]
    assert result["last_run"] == "2026-01-05T00:10:00.000+00:00"
    assert result["next_run"] == "2026-01-05T00:12:00.000+00:00"
    clock(2)
    assert other.due() == [result]

    def reject(*_):
        raise Problem("ツールが更新されました。", 409)

    assert automation.fire(row["id"], reject) is None
    failed = other.schedule(row["id"])
    assert not failed["enabled"] and failed["next_run"] is None
    assert failed["last_run_id"] == "run-1" and "ツール" in failed["last_error"]


def test_interrupted_dispatch_requires_review(automation, clock, workspace):
    _, row = recurring(automation)
    clock(3)

    def interrupted(*_):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        automation.fire(row["id"], interrupted)
    restarted = Automation(Store(workspace))
    assert restarted.due() == []
    paused = restarted.schedule(row["id"])
    assert not paused["enabled"] and "中断" in paused["last_error"]
    assert restarted.fire(row["id"], lambda *_: pytest.fail()) is None
    restarted.toggle(row["id"], True)
    assert not restarted.due()
    clock(3)
    assert restarted.fire(row["id"], lambda *_: "run-2") == "run-2"
