"""The standalone MCP profile only exposes opted-in functions, including by direct ID."""

import asyncio
import json
from contextlib import asynccontextmanager

from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from layerflow.ai import mcp_config
from layerflow.automation import JobSpec, ScheduleSpec
from layerflow.models import Selection
from layerflow.platform import Platform
from layerflow.web import create_app

DOCUMENT_ENDPOINTS = {
    "list_files",
    "list_scripts",
    "list_rules",
    "search_silver",
    "read_silver",
    "preview_conversion",
    "run_conversion",
}


@asynccontextmanager
async def isolated(home, *, manage=False):
    options = mcp_config(home, no_layerflow=True, allow_schedule=manage)["mcpServers"]["layerflow"]
    assert options["args"].count("--allow-tools") == 1
    if not manage:
        # Starting the CLI by hand with just --no-layerflow must work too.
        options["args"].remove("--allow-tools")
    params = StdioServerParameters(**options, cwd=str(home.parent))
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        metadata = await session.initialize()
        assert metadata.serverInfo.name == "ToolDock"
        assert "search_silver" not in metadata.instructions
        names = {item.name for item in (await session.list_tools()).tools}
        assert names.isdisjoint(DOCUMENT_ENDPOINTS)

        async def call(method, *, reject=False, **args):
            response = await session.call_tool(method, args)
            assert bool(response.isError) == reject, (method, response.content)
            if reject:
                assert "非公開データ" not in str(response.content)
                return None
            data = response.structuredContent
            if data is not None:
                return data["result"] if set(data) == {"result"} else data
            values = [json.loads(block.text) for block in response.content]
            return values if method.startswith("list_") else values[0]

        yield names, call


def test_mcp_configuration_from_browser(engine):
    with TestClient(
        create_app(engine, monitor=False), base_url="http://localhost", headers={"X-LayerFlow": "1"}
    ) as client:
        original = client.get("/api/mcp").json()
        assert original == mcp_config(engine.ws.home)
        assert "--no-layerflow" not in original["mcpServers"]["layerflow"]["args"]
        config = client.get("/api/mcp?no_layerflow=true&allow_tools=true&allow_run=true").json()
        flags = config["mcpServers"]["layerflow"]["args"]
        assert "--no-layerflow" in flags and flags.count("--allow-tools") == 1
        assert "--allow-run" in flags and "--allow-schedule" not in flags


def test_mcp_without_documents_does_not_initialize_bronze_or_silver(tmp_path):
    home = tmp_path / "専用ツール"

    async def suite():
        async with isolated(home) as (names, call):
            assert names == {
                "list_tools",
                "preview_tool",
                "list_jobs",
                "list_schedules",
                "preview_schedule",
                "list_runs",
                "get_run",
            }
            tools = await call("list_tools")
            assert tools and all(t["kind"] == "function" and t["allow_ai"] for t in tools)
            assert await call("list_runs") == []
            await call("preview_tool", tool_id="layerflow.inventory", arguments={}, reject=True)

    asyncio.run(asyncio.wait_for(suite(), timeout=30))
    assert (home / "plugins").is_dir()
    assert not (home / "bronze").exists() and not (home / "silver").exists()


def test_mcp_without_documents_denies_history_and_indirect_dispatch(engine, source, register):
    source("非公開データ.txt")
    register(
        """from layerflow import tool
@tool(name="計算", allow_ai=True)
def calc(n: int) -> int:
    return n + 1
@tool(name="非公開データ", allow_ai=False)
def private() -> str:
    return "非公開データ"
""",
        "calc",
    )
    engine.db.approve("private", engine.db.scripts()[0]["private"].checksum, True)
    gui = Platform(engine)

    def prepare(tool_id, **args):
        job = gui.save_job(JobSpec(name=tool_id, tool_id=tool_id, arguments=args))
        timing = ScheduleSpec(job_id=job["id"], frequency="daily")
        schedule = gui.save_schedule(timing)
        run_id = gui.run_job(job["id"], background=False)
        assert engine.db.run(run_id)["status"] == "success"
        return job, schedule, run_id

    allowed, visible, public = prepare("calc", n=5)
    private, private_row, hidden = prepare("private")
    document, document_row, inventory = prepare("layerflow.inventory")
    legacy = engine.submit(Selection(rule_id="texts"), background=False)

    async def suite():
        async with isolated(engine.ws.home, manage=True) as (names, call):
            assert {"run_tool", "run_job", "create_job", "create_schedule"} <= names
            assert all(t["kind"] == "function" and t["allow_ai"] for t in await call("list_tools"))
            assert [job["id"] for job in await call("list_jobs")] == [allowed["id"]]
            assert await call("list_schedules") == [visible]
            assert [r["id"] for r in await call("list_runs", limit=1)] == [public]
            assert (await call("get_run", run_id=public))["result"] == 6
            for run in (inventory, legacy, hidden):
                await call("get_run", run_id=run, reject=True)
            for job, row in ((document, document_row), (private, private_row)):
                args = {"tool_id": job["tool_id"], "arguments": job["arguments"]}
                await call("preview_tool", **args, reject=True)
                await call("run_tool", **args, reject=True)
                await call("run_job", job_id=job["id"], reject=True)
                await call("create_job", name="禁止", **args, reject=True)
                await call(
                    "update_job",
                    job_id=allowed["id"],
                    etag=allowed["etag"],
                    name="変更",
                    **args,
                    reject=True,
                )
                schedule = {"job_id": job["id"], "frequency": "interval"}
                await call("preview_schedule", schedule=schedule, reject=True)
                await call("create_schedule", schedule=schedule, reject=True)
                await call(
                    "update_schedule",
                    schedule_id=visible["id"],
                    etag=visible["etag"],
                    schedule=schedule,
                    reject=True,
                )
                await call("pause_schedule", schedule_id=row["id"], etag=row["etag"], reject=True)
            assert engine.db.run(legacy)["success"] == 1 and len(engine.db.history()) == 4
            created = await call(
                "create_job", name="件数", tool_id="text_stats", arguments={"text": "abc"}
            )
            own = {"job_id": created["id"], "frequency": "weekly"}
            assert (await call("create_schedule", schedule=own))["job_id"] == created["id"]
            request = await call("run_job", job_id=created["id"], etag=created["etag"])
            for _ in range(80):
                run = await call("get_run", run_id=request["run_id"])
                if run["status"] != "running":
                    break
                await asyncio.sleep(0.1)
            assert run["result"]["characters"] == 3
            # Revoking a plugin removes its past runs from a live MCP session.
            engine.db.approve("calc", engine.db.scripts()[0]["calc"].checksum, False)
            await call("get_run", run_id=public, reject=True)
            assert [r["id"] for r in await call("list_runs")] == [request["run_id"]]
            assert [j["id"] for j in await call("list_jobs")] == [created["id"]]
            assert [s["job_id"] for s in await call("list_schedules")] == [created["id"]]

    asyncio.run(asyncio.wait_for(suite(), timeout=45))
    assert gui.automation.schedule(private_row["id"]) == private_row
    assert gui.automation.schedule(document_row["id"]) == document_row
