"""Exercise the actual stdio client and CLI against a shared local workspace."""

import asyncio
import json
import subprocess
import sys
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from layerflow.ai import mcp_config
from layerflow.automation import JobSpec, ScheduleSpec
from layerflow.platform import Platform

START = Path(__file__).parents[1] / "start.py"


@asynccontextmanager
async def client(engine, **permission):
    config = mcp_config(engine.ws.home, **permission)["mcpServers"]["layerflow"]
    params = StdioServerParameters(**config, cwd=str(engine.ws.home.parent))
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        names = {tool.name for tool in (await session.list_tools()).tools}

        async def call(method, *, reject=False, **arguments):
            response = await session.call_tool(method, arguments)
            assert bool(response.isError) == reject, (method, response.content)
            if reject:
                return None
            data = response.structuredContent
            if data is not None:
                # Lists use an MCP envelope. A full run has its own 'result' field too.
                return data["result"] if set(data) == {"result"} else data
            items = [json.loads(block.text) for block in response.content]
            return items if method.startswith("list_") else items[0]

        yield names, call


async def completed(call, submission):
    assert submission["status"] == "submitted"
    for _ in range(100):
        run = await call("get_run", run_id=submission["run_id"])
        if run["status"] != "running":
            assert run["status"] == "success", run
            return run
        await asyncio.sleep(0.1)
    raise AssertionError("MCP execution did not finish")


def test_mcp_permissions_filter_tools_jobs_and_results(engine, register):
    register(
        """from layerflow import tool
@tool(name="個人処理", allow_ai=False)
def private_tool(text: str) -> str:
    return text
""",
        "private_tool",
    )
    gui = Platform(engine)
    private = gui.save_job(
        JobSpec(name="社内限定", tool_id="private_tool", arguments={"text": "非公開"})
    )
    schedule = gui.save_schedule(ScheduleSpec(job_id=private["id"], frequency="daily"))
    private_run = gui.run_job(private["id"], background=False)
    public_run = gui.run("text_stats", {"text": "公開"}, background=False)

    async def suite():
        async with client(engine, allow_run=True) as (names, call):
            assert "run_conversion" in names
            assert names.isdisjoint({"list_tools", "run_tool", "list_schedules", "create_job"})
            assert await call("list_runs") == []
            await call("get_run", run_id=public_run, reject=True)

        async with client(engine, allow_tools=True) as (names, call):
            assert {"list_tools", "list_jobs", "preview_schedule", "list_schedules"} <= names
            assert names.isdisjoint({"run_job", "run_tool", "run_conversion", "create_schedule"})
            tools = await call("list_tools")
            visible = {tool["id"] for tool in tools}
            assert {"text_stats", "layerflow.convert"} <= visible
            assert visible.isdisjoint({"private_tool", "normalize_text"})
            assert all({"function", "filename", "checksum"}.isdisjoint(tool) for tool in tools)
            assert await call("list_jobs") == []
            assert await call("list_schedules") == []
            assert [entry["id"] for entry in await call("list_runs")] == [public_run]
            await call("get_run", run_id=private_run, reject=True)
            await call("preview_tool", tool_id="private_tool", arguments={}, reject=True)

        async with client(engine, allow_tools=True, allow_run=True) as (names, call):
            assert {"run_job", "run_tool"} <= names
            assert names.isdisjoint({"create_job", "update_job", "pause_schedule", "delete_schedule"})
            await call("run_job", job_id=private["id"], reject=True)
            args = {"tool_id": "text_stats", "arguments": {"text": "ABC"}}
            preview = await call("preview_tool", **args)
            await call("run_tool", **args, revision="stale", reject=True)
            result = await completed(call, await call("run_tool", **args, revision=preview["revision"]))
            assert result["result"]["characters"] == 3

        async with client(engine, allow_schedule=True) as (_, call):
            await call("delete_job", job_id=private["id"], etag=private["etag"], reject=True)
            await call("pause_schedule", schedule_id=schedule["id"], etag=schedule["etag"], reject=True)
            await call("create_job", name="禁止", tool_id="private_tool", arguments={}, reject=True)

    asyncio.run(asyncio.wait_for(suite(), timeout=60))
    assert gui.schedules() == [schedule]
    assert len(engine.db.history()) == 3


def test_mcp_manages_job_and_schedule_for_registered_python_tool(engine, register):
    register(
        """from layerflow import tool
@tool(name="見積集計", allow_ai=True, schedulable=True)
def estimate(price: int, quantity: int = 1) -> int:
    return price * quantity
""",
        "estimate",
    )

    async def suite():
        async with client(engine, allow_schedule=True) as (names, call):
            assert {"create_job", "update_job", "delete_job", "run_job", "run_tool"} <= names
            tool = next(t for t in await call("list_tools") if t["id"] == "estimate")
            assert tool["input_schema"]["required"] == ["price"] and tool["schedulable"]
            job = await call("create_job", name="見積", tool_id="estimate", arguments={"price": 123})
            assert job["origin"] == "mcp" and job["arguments"]["quantity"] == 1
            timing = {"job_id": job["id"], "frequency": "weekly", "weekdays": [0, 2], "time": "08:30"}
            plan = await call("preview_schedule", schedule=timing)
            assert len(plan["next_runs"]) == 3
            row = await call("create_schedule", schedule=timing, job_etag=plan["job_etag"])
            assert row["origin"] == "mcp" and row["next_run"] == plan["next_runs"][0]
            assert row["timezone"] == "Asia/Tokyo"
            sid = row["id"]
            await call("delete_job", job_id=job["id"], etag=job["etag"], reject=True)
            paused = await call("pause_schedule", schedule_id=sid, etag=row["etag"])
            assert not paused["enabled"] and paused["next_run"] is None
            await call("resume_schedule", schedule_id=sid, etag=row["etag"], reject=True)
            resumed = await call("resume_schedule", schedule_id=sid, etag=paused["etag"])
            assert resumed["enabled"] and resumed["next_run"]
            updated = await call(
                "update_schedule",
                schedule_id=sid,
                etag=resumed["etag"],
                job_etag=job["etag"],
                schedule={**timing, "frequency": "daily", "timezone": "UTC", "time": "13:15"},
            )
            assert updated["frequency"] == "daily" and updated["timezone"] == "UTC"
            revised = await call(
                "update_job",
                job_id=job["id"],
                etag=job["etag"],
                name="見積改定",
                tool_id="estimate",
                arguments={"price": 123, "quantity": 4},
            )
            [changed] = await call("list_schedules")
            assert not changed["enabled"] and changed["last_error"]
            await call("run_job", job_id=job["id"], etag=job["etag"], reject=True)
            run = await completed(call, await call("run_job", job_id=job["id"], etag=revised["etag"]))
            assert run["origin"] == "mcp" and run["result"] == 492
            assert run["job_id"] == job["id"] and run["schedule_id"] is None
            await call("delete_schedule", schedule_id=sid, etag=changed["etag"])
            await call("delete_job", job_id=job["id"], etag=revised["etag"])
            assert await call("list_schedules") == await call("list_jobs") == []
            assert (await call("get_run", run_id=run["id"]))["result"] == 492

    asyncio.run(asyncio.wait_for(suite(), timeout=40))


def test_platform_cli_tools_jobs_and_scheduler(engine, monkeypatch):
    def cli(*args, expected=0):
        response = subprocess.run(
            [sys.executable, str(START), "--home", str(engine.ws.home), *args],
            cwd=engine.ws.home.parent,
            capture_output=True,
            check=False,
            timeout=20,
        )
        assert response.returncode == expected, response.stderr
        if not expected:
            return json.loads(response.stdout.decode("utf-8"))
        assert response.stderr and not response.stdout
        return None

    assert any(tool["id"] == "text_stats" for tool in cli("tools"))
    args = ("tool", "text_stats", "--args", '{"text":"出張予定","keyword":"出張"}')
    assert cli(*args, "--dry-run")["arguments"]["ignore_case"] is True
    cli("tool", "text_stats", "--args", "[]", expected=2)
    assert not engine.db.history()
    tool = cli(*args)
    assert tool["origin"] == "cli" and tool["result"]["keyword_matches"] == 1

    platform = Platform(engine)
    job = platform.save_job(JobSpec(name="資料集計", tool_id="layerflow.inventory"))
    assert cli("jobs")[0]["id"] == job["id"]
    assert cli("run-job", job["id"])["result"]["bronze"] == 0
    # Create an overdue schedule; the CLI process uses its own real clock.
    earlier = datetime.now(UTC) - timedelta(hours=6)
    monkeypatch.setattr("layerflow.automation._clock", lambda: earlier)
    timing = ScheduleSpec(job_id=job["id"], frequency="interval", interval_minutes=240)
    schedule = platform.save_schedule(timing)
    assert cli("schedules") == [schedule]
    with engine.exclusive():
        assert cli("scheduler", "--once") == {"runs": []}
    [key] = cli("scheduler", "--once")["runs"]
    run = engine.db.run(key)
    assert run["schedule_id"] == schedule["id"] and run["status"] == "success"
    assert cli("scheduler", "--once") == {"runs": []}
