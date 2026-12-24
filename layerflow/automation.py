"""Workspace-scoped jobs and durable, single-dispatch recurring schedules."""

from __future__ import annotations

import json
import sqlite3
from calendar import monthrange
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, time, timedelta, timezone
from typing import TYPE_CHECKING, Literal, Self
from uuid import uuid4

from filelock import FileLock, Timeout
from pydantic import Field, JsonValue, StrictInt, field_validator, model_validator

from .models import Request
from .paths import Problem

if TYPE_CHECKING:
    from .store import Store

# Japan has no seasonal clock changes. These two zones work on Windows without tzdata.
ZONES = {"Asia/Tokyo": timezone(timedelta(hours=9), "Asia/Tokyo"), "UTC": UTC}


class Busy(Problem):
    """The caller knows no execution was accepted. Retry the original occurrence."""

    def __init__(self, message: str = "別の処理を実行中です。完了後にもう一度お試しください。"):
        super().__init__(message, 409)


class JobSpec(Request):
    name: str = Field(min_length=1, max_length=80)
    tool_id: str = Field(min_length=1, max_length=128)
    arguments: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("name", "tool_id")
    @classmethod
    def nonempty(cls, value: str) -> str:
        value = value.strip()
        if not value or not value.replace("　", " ").isprintable():
            raise ValueError("ジョブ名とツール ID は空欄にせず、1 行で指定してください。")
        return value

    @field_validator("arguments")
    @classmethod
    def json_values(cls, args):
        try:
            json.dumps(args, allow_nan=False)
        except (TypeError, ValueError, RecursionError):
            raise ValueError("引数には JSON 形式の値を指定してください。") from None
        return args


class ScheduleSpec(Request):
    job_id: str = Field(min_length=1, max_length=128, pattern=r"^\S+$")
    frequency: Literal["interval", "daily", "weekly", "monthly"]
    interval_minutes: StrictInt = Field(default=60, ge=1, le=525600)
    time: str = Field(default="09:00", pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    weekdays: list[StrictInt] = Field(default_factory=lambda: [0], max_length=7)
    day: StrictInt = Field(default=1, ge=1, le=31)
    timezone: Literal["Asia/Tokyo", "UTC"] = "Asia/Tokyo"
    enabled: bool = Field(default=True, strict=True)

    @model_validator(mode="after")
    def weekly_days(self) -> Self:
        if self.frequency == "weekly" and not self.weekdays:
            raise ValueError("実行する曜日を 1 つ以上選んでください。")
        if any(day < 0 or day > 6 for day in self.weekdays):
            raise ValueError("曜日は月曜日の 0 から日曜日の 6 までで指定してください。")
        self.weekdays = sorted(set(self.weekdays))
        return self

    def cadence(self) -> str:
        """Compare effective timings even if unused form fields differ."""
        if self.frequency == "interval":
            return f"interval/{self.interval_minutes}"
        extra = {"daily": "", "weekly": self.weekdays, "monthly": self.day}[self.frequency]
        return f"{self.frequency}/{self.timezone}/{self.time}/{extra}"


def _clock() -> datetime:
    return datetime.now(UTC)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds")


def _next(spec: ScheduleSpec, after: datetime, anchor: datetime | None = None) -> datetime:
    """First occurrence strictly after the given instant. Preserve interval phase on restart."""
    if spec.frequency == "interval":
        step = timedelta(minutes=spec.interval_minutes)
        if anchor is None:
            return after + step
        return anchor + ((after - anchor) // step + 1) * step
    zone = ZONES[spec.timezone]
    local = after.astimezone(zone)
    candidate = datetime.combine(local.date(), time.fromisoformat(spec.time), zone)
    if spec.frequency == "monthly":
        year, month = local.year, local.month
        while True:
            if spec.day <= monthrange(year, month)[1]:
                scheduled = candidate.replace(year=year, month=month, day=spec.day)
                if scheduled > local:
                    return scheduled.astimezone(UTC)
            year, month = year + int(month == 12), month % 12 + 1
    if candidate <= local:
        candidate += timedelta(days=1)
    if spec.frequency == "weekly":
        candidate += timedelta(days=min((d - candidate.weekday()) % 7 for d in spec.weekdays))
    return candidate.astimezone(UTC)


def next_runs(spec: ScheduleSpec, count: int = 3) -> list[str]:
    """Preview future instants in UTC, including when previewing a paused definition."""
    cursor = _clock()
    result = []
    for _ in range(count):
        cursor = _next(spec, cursor)
        result.append(_iso(cursor))
    return result


def install(db: sqlite3.Connection):
    """Run during Store setup, before opening any explicit migration transaction."""
    db.executescript("""
        CREATE TABLE IF NOT EXISTS jobs(
            id TEXT PRIMARY KEY, scope TEXT NOT NULL, name TEXT NOT NULL, tool_id TEXT NOT NULL,
            arguments TEXT NOT NULL, revision TEXT NOT NULL, origin TEXT NOT NULL,
            updated TEXT NOT NULL, etag TEXT NOT NULL, UNIQUE(scope, name), UNIQUE(scope, id)
        );
        CREATE TABLE IF NOT EXISTS schedules(
            id TEXT PRIMARY KEY, scope TEXT NOT NULL, job_id TEXT NOT NULL, spec TEXT NOT NULL,
            cadence TEXT NOT NULL, enabled INTEGER NOT NULL, next_run TEXT,
            origin TEXT NOT NULL, updated TEXT NOT NULL, etag TEXT NOT NULL,
            last_run TEXT, last_run_id TEXT, last_error TEXT NOT NULL DEFAULT '',
            UNIQUE(scope, job_id, cadence),
            FOREIGN KEY(scope, job_id) REFERENCES jobs(scope, id)
        );
        CREATE INDEX IF NOT EXISTS idx_schedules_due ON schedules(scope, enabled, next_run);
    """)


def _pause(db: sqlite3.Connection, scope: str, reason: str, job_id: str | None = None) -> int:
    return db.execute(
        """UPDATE schedules SET enabled=0, next_run=NULL, last_error=?, updated=?, etag=lower(hex(randomblob(16)))
        WHERE scope=? AND enabled=1 AND (? IS NULL OR job_id=?)""",
        (reason, _iso(_clock()), scope, job_id, job_id),
    ).rowcount


def pause_for_switch(db: sqlite3.Connection, scope: str) -> int:
    """Participate in the existing location switch transaction, without acquiring any locks."""
    return _pause(db, scope, "フォルダ設定が変更されました。対象を確認してから再開してください。")


def _job(row: sqlite3.Row | None, expected: str | None = None) -> dict:
    if row is None:
        raise Problem("ジョブが見つかりません。", 404)
    if expected is not None and row["etag"] != expected:
        raise Problem("ジョブが変更されました。再読み込みして内容を確認してください。", 409)
    job = dict(row)
    del job["scope"]
    job["arguments"] = json.loads(job["arguments"])
    return job


def _schedule(row: sqlite3.Row | None, expected: str | None = None) -> dict:
    if row is None:
        raise Problem("スケジュールが見つかりません。", 404)
    if expected is not None and row["etag"] != expected:
        raise Problem("スケジュールが変更されました。再読み込みして内容を確認してください。", 409)
    schedule = dict(row)
    del schedule["scope"], schedule["cadence"]
    schedule.update(json.loads(schedule.pop("spec")))
    schedule["enabled"] = bool(schedule["enabled"])
    return schedule


def _timing(schedule: dict, **changes) -> ScheduleSpec:
    values = {k: schedule[k] for k in ScheduleSpec.model_fields}
    return ScheduleSpec.model_validate(values | changes)


class Automation:
    def __init__(self, store: Store):
        self.store = store
        self.scope = store.scope

    @contextmanager
    def _connection(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            self.store.require_current(db)
            yield db

    @contextmanager
    def _gate(self):
        # Only held while changing a definition or *submitting* a run. Non-blocking
        # acquisition avoids lock inversion with the independent conversion lock.
        lock = FileLock(self.store.path.with_name("schedule.lock"))
        try:
            lock.acquire(timeout=0)
        except Timeout:
            raise Busy("スケジュールを処理中です。少し待ってからもう一度お試しください。") from None
        try:
            yield
        finally:
            lock.release()

    def _get_job(self, db, key: str, expected: str | None = None) -> dict:
        row = db.execute("SELECT * FROM jobs WHERE scope=? AND id=?", (self.scope, key)).fetchone()
        return _job(row, expected)

    def _get_schedule(self, db, key: str, expected: str | None = None) -> dict:
        row = db.execute("SELECT * FROM schedules WHERE scope=? AND id=?", (self.scope, key)).fetchone()
        return _schedule(row, expected)

    def jobs(self) -> list[dict]:
        with self._connection() as db:
            return [
                _job(row)
                for row in db.execute(
                    "SELECT * FROM jobs WHERE scope=? ORDER BY updated DESC,rowid DESC", (self.scope,)
                )
            ]

    def job(self, key: str) -> dict:
        with self._connection() as db:
            return self._get_job(db, key)

    def save_job(
        self,
        spec: JobSpec,
        revision: str,
        *,
        key: str | None = None,
        origin: str = "gui",
        expected_job: str | None = None,
    ) -> dict:
        args = json.dumps(spec.arguments, ensure_ascii=False, sort_keys=True, allow_nan=False)
        fields = (spec.name, spec.tool_id, args, revision, origin, _iso(_clock()), uuid4().hex)
        with self._gate(), self._connection(write=True) as db:
            try:
                if key is None:
                    key = uuid4().hex
                    db.execute(
                        """INSERT INTO jobs
                    (name,tool_id,arguments,revision,origin,updated,etag,scope,id)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
                        (*fields, self.scope, key),
                    )
                else:
                    before = self._get_job(db, key, expected_job)
                    old_args = json.dumps(before["arguments"], ensure_ascii=False, sort_keys=True)
                    if (before["tool_id"], old_args, before["revision"]) != (
                        spec.tool_id,
                        args,
                        revision,
                    ):
                        _pause(
                            db,
                            self.scope,
                            "ジョブの処理内容が変更されました。確認してから再開してください。",
                            key,
                        )
                    db.execute(
                        """UPDATE jobs SET name=?,tool_id=?,arguments=?,revision=?,origin=?,updated=?,etag=?
                     WHERE scope=? AND id=?""",
                        (*fields, self.scope, key),
                    )
            except sqlite3.IntegrityError:
                raise Problem("同名のジョブがあります。別の名前を入力してください。", 409) from None
            return self._get_job(db, key)

    def delete_job(self, key: str, *, expected_job: str | None = None):
        with self._gate(), self._connection(write=True) as db:
            self._get_job(db, key, expected_job)
            try:
                db.execute("DELETE FROM jobs WHERE scope=? AND id=?", (self.scope, key))
            except sqlite3.IntegrityError:
                raise Problem("このジョブのスケジュールを先に削除してください。", 409) from None

    def schedules(self) -> list[dict]:
        with self._connection() as db:
            return [
                _schedule(row)
                for row in db.execute(
                    """SELECT * FROM schedules WHERE scope=?
                ORDER BY enabled DESC,next_run,updated DESC,rowid DESC""",
                    (self.scope,),
                )
            ]

    def schedule(self, key: str) -> dict:
        with self._connection() as db:
            return self._get_schedule(db, key)

    def save_schedule(
        self,
        spec: ScheduleSpec,
        *,
        key: str | None = None,
        origin: str = "gui",
        expected_job: str | None = None,
        expected_schedule: str | None = None,
    ) -> dict:
        with self._gate(), self._connection(write=True) as db:
            self._get_job(db, spec.job_id, expected_job)
            existing = self._get_schedule(db, key, expected_schedule) if key is not None else None
            return self._save(db, spec, origin, existing)

    def _save(self, db, spec: ScheduleSpec, origin: str, existing: dict | None) -> dict:
        instant = _clock()
        next_run = _iso(_next(spec, instant)) if spec.enabled else None
        if (
            existing
            and spec.enabled
            and existing["enabled"]
            and existing["next_run"]
            and existing["job_id"] == spec.job_id
            and _timing(existing).cadence() == spec.cadence()
        ):
            next_run = existing["next_run"]
        key = existing["id"] if existing else uuid4().hex
        fields = (
            spec.job_id,
            spec.model_dump_json(exclude={"job_id", "enabled"}),
            spec.cadence(),
            spec.enabled,
            next_run,
            origin,
            _iso(instant),
            uuid4().hex,
            self.scope,
            key,
        )
        try:
            if existing:
                db.execute(
                    """UPDATE schedules SET last_run=CASE WHEN job_id=? THEN last_run END,
                    last_run_id=CASE WHEN job_id=? THEN last_run_id END,last_error='',
                    job_id=?,spec=?,cadence=?,enabled=?,next_run=?,origin=?,updated=?,etag=?
                    WHERE scope=? AND id=?""",
                    (spec.job_id, spec.job_id, *fields),
                )
            else:
                db.execute(
                    """INSERT INTO schedules
                    (job_id,spec,cadence,enabled,next_run,origin,updated,etag,scope,id)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    fields,
                )
        except sqlite3.IntegrityError:
            raise Problem("同じジョブの同じ実行予定が既に登録されています。", 409) from None
        return self._get_schedule(db, key)

    def toggle(
        self,
        key: str,
        enabled: bool,
        *,
        origin: str = "gui",
        expected_job: str | None = None,
        expected_schedule: str | None = None,
    ) -> dict:
        with self._gate(), self._connection(write=True) as db:
            existing = self._get_schedule(db, key, expected_schedule)
            self._get_job(db, existing["job_id"], expected_job)
            spec = _timing(existing, enabled=enabled)
            return self._save(db, spec, origin, existing)

    def delete_schedule(self, key: str, *, expected_schedule: str | None = None):
        with self._gate(), self._connection(write=True) as db:
            self._get_schedule(db, key, expected_schedule)
            db.execute("DELETE FROM schedules WHERE scope=? AND id=?", (self.scope, key))

    def due(self) -> list[dict]:
        with self._connection() as db:
            rows = db.execute(
                """SELECT * FROM schedules
                WHERE scope=? AND enabled=1 AND (next_run IS NULL OR next_run<=?)
                ORDER BY next_run,rowid""",
                (self.scope, _iso(_clock())),
            ).fetchall()
        if any(row["next_run"] is None for row in rows):
            # An enabled row with no next_run is a committed dispatch claim.
            # A live dispatcher holds the gate across the callback. If we can
            # acquire it, the owner disappeared before confirming acceptance.
            try:
                with self._gate(), self._connection(write=True) as db:
                    db.execute(
                        """UPDATE schedules SET enabled=0, last_error=?,
                        etag=lower(hex(randomblob(16))),updated=?
                        WHERE scope=? AND enabled=1 AND next_run IS NULL""",
                        (
                            "前回の開始処理が中断されました。二重実行を防ぐため、履歴を確認してから再開してください。",
                            _iso(_clock()),
                            self.scope,
                        ),
                    )
            except Busy:
                return []
        return [_schedule(row) for row in rows if row["next_run"] is not None]

    def fire(self, schedule_id: str, callback: Callable[[dict, dict], str]) -> str | None:
        """Claim once, dispatch outside SQLite, then record the outcome under the same gate."""
        try:
            with self._gate():
                with self._connection(write=True) as db:
                    instant = _clock()
                    row = db.execute(
                        """SELECT * FROM schedules WHERE scope=? AND id=?
                        AND enabled=1 AND next_run<=?""",
                        (self.scope, schedule_id, _iso(instant)),
                    ).fetchone()
                    if not row:
                        return None
                    schedule = _schedule(row)
                    job = self._get_job(db, schedule["job_id"])
                    spec = _timing(schedule)
                    db.execute(
                        "UPDATE schedules SET next_run=NULL WHERE scope=? AND id=?",
                        (self.scope, schedule_id),
                    )
                # Even if the application crashes here, the old slot will not
                # be replayed. Only Busy guarantees there was no submission.
                next_run = schedule["next_run"]
                error, run_id = "", None
                try:
                    run_id = callback(job, schedule)
                    if not isinstance(run_id, str) or not run_id:
                        raise Problem("定期実行の開始を確認できません。実行履歴を確認してください。")
                except Busy:
                    run_id = None
                except Exception as exc:  # noqa: BLE001 - an unknown dispatch failure is unsafe to replay
                    error = (
                        str(exc)[:1200]
                        if isinstance(exc, Problem) and str(exc)
                        else "定期実行を開始できませんでした。実行履歴を確認してください。"
                    )
                    run_id, next_run = None, None
                else:
                    next_run = _iso(
                        _next(spec, max(instant, _clock()), datetime.fromisoformat(next_run))
                    )
                with self.store.db() as db:
                    # A concurrent folder switch may have already paused this row.
                    db.execute(
                        """UPDATE schedules SET enabled=?,next_run=?,last_error=?,
                        last_run=COALESCE(?,last_run),last_run_id=COALESCE(?,last_run_id),
                        etag=CASE WHEN ? THEN lower(hex(randomblob(16))) ELSE etag END
                        WHERE scope=? AND id=? AND enabled=1 AND next_run IS NULL""",
                        (
                            not error,
                            next_run,
                            error,
                            _iso(instant) if run_id else None,
                            run_id,
                            bool(error),
                            self.scope,
                            schedule_id,
                        ),
                    )
                return run_id
        except Busy:
            return None
