"""Run summaries for the dashboard. All date boundaries use Japan time."""

from datetime import UTC, datetime, time, timedelta

from .automation import ZONES
from .store import Store

JST = ZONES["Asia/Tokyo"]


def activity(store: Store) -> dict:
    today = datetime.now(JST).date()
    midnight = datetime.combine(today, time.min, JST).astimezone(UTC)

    # The store persists UTC ISO timestamps. Bound the scan by the indexed
    # column first, then convert only the matching dates for the chart.
    def boundary(offset: int) -> str:
        return (midnight + timedelta(days=offset)).isoformat(timespec="milliseconds")

    with store.db() as db:
        db.execute("BEGIN")
        store.require_current(db)
        counts = {
            row["date"]: dict(row)
            for row in db.execute(
                """SELECT date(started, '+9 hours') AS date, COUNT(*) AS total,
                       SUM(status IN ('success', 'skipped')) AS success,
                       SUM(status IN ('failed', 'partial', 'interrupted')) AS failed
                   FROM runs WHERE scope=? AND started>=? AND started<?
                   GROUP BY date""",
                (store.scope, boundary(-13), boundary(1)),
            )
        }
        tools = [
            dict(row)
            for row in db.execute(
                """SELECT i.tool_id, COUNT(*) AS count, MAX(r.started) AS last_run
                   FROM runs r JOIN invocations i ON i.run_id=r.id
                   WHERE r.scope=? AND r.started>=? AND r.started<?
                   GROUP BY i.tool_id ORDER BY count DESC, last_run DESC, i.tool_id""",
                (store.scope, boundary(-29), boundary(1)),
            )
        ]
    days = []
    for offset in range(-13, 1):
        day = (today + timedelta(days=offset)).isoformat()
        days.append(counts.get(day, {"date": day, "total": 0, "success": 0, "failed": 0}))
    return {"days": days, "recent": store.history(30), "tools": tools}
