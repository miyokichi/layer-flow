import asyncio
import json
import subprocess
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from layerflow.ai import mcp_config
from layerflow.models import Locations, Selection

START = Path(__file__).parents[1] / "start.py"


def test_cli(engine, source):
    source(text="調査結果です")

    def cli(*args):
        res = subprocess.run(
            [sys.executable, str(START), "--home", str(engine.ws.home), *args],
            cwd=engine.ws.home.parent,
            capture_output=True,
            timeout=20,
            check=True,
        )
        return json.loads(res.stdout.decode("utf-8"))

    assert "texts" in cli("rules")
    assert cli("run", "--dry-run")["pending"] == 1
    assert not cli("history")
    assert cli("run", "--rule", "texts")["success"] == 1
    assert cli("search", "調査")[0]["source"] == "営業部/打ち合わせ.txt"
    assert cli("history")[0]["origin"] == "cli"


async def use_ai(engine, allow):
    options = mcp_config(engine.ws.home, allow_run=allow)["mcpServers"]["layerflow"]
    params = StdioServerParameters(**options, cwd=str(engine.ws.home.parent))
    async with (
        stdio_client(params) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        names = {tool.name for tool in (await session.list_tools()).tools}
        assert ("run_conversion" in names) == allow
        assert names - {"run_conversion"} == {
            "list_scripts",
            "list_rules",
            "list_files",
            "search_silver",
            "read_silver",
            "preview_conversion",
            "list_runs",
            "get_run",
        }

        async def call(name, **kw):
            result = await session.call_tool(name, kw)
            assert not result.isError, result.content
            if result.structuredContent is not None:
                data = result.structuredContent
                return data.get("result", data)
            if len(result.content) == 1:
                return json.loads(result.content[0].text)
            return [json.loads(block.text) for block in result.content]

        assert (await call("list_files", layer="bronze"))["total"] == 1
        assert (await call("preview_conversion"))["total"] == 1
        assert (await session.call_tool("read_silver", {"path": "../bronze/data.txt"})).isError
        if allow:
            plan = await call("preview_conversion", rule_id="texts")
            execution = await call("run_conversion", rule_id="texts", plan_token=plan["plan_token"])
            for _ in range(50):
                run = await call("get_run", run_id=execution["run_id"])
                if run["status"] != "running":
                    break
                await asyncio.sleep(0.1)
            assert run["status"] == "success"
            assert (await session.call_tool("run_conversion", {"rule_id": "missing"})).isError
        hits = await call("search_silver", query="出張")
        if isinstance(hits, dict):
            hits = [hits]
        assert hits[0]["source"] == "営業部/打ち合わせ.txt"
        body = await call("read_silver", path=hits[0]["path"])
        assert body["text"] == "明日から営業部は出張です。"


def test_real_mcp_protocol(engine, source):
    source(text="明日から営業部は出張です。")

    async def suite():
        await use_ai(engine, True)
        await use_ai(engine, False)

    asyncio.run(asyncio.wait_for(suite(), timeout=40))


def test_live_mcp_follows_gui_location_switch(engine, source, tmp_path):
    old = source("旧部門.txt", "切り替え前の文書")
    engine.submit(Selection(), background=False)
    bronze = tmp_path / "部門の原本"
    silver = tmp_path / "部門の出力"
    bronze.mkdir()
    silver.mkdir()
    (bronze / "新部門.txt").write_text("切り替え後の文書", encoding="utf-8")

    async def suite():
        options = mcp_config(engine.ws.home, allow_run=True)["mcpServers"]["layerflow"]
        params = StdioServerParameters(**options, cwd=str(tmp_path))
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()

            async def request(tool, **args):
                result = await session.call_tool(tool, args)
                assert not result.isError, result.content
                if result.structuredContent is not None:
                    obj = result.structuredContent
                    return obj.get("result", obj)
                return json.loads(result.content[0].text) if result.content else []

            before = await request("list_files", layer="silver")
            original = before["items"][0]["path"]
            assert before["items"][0]["source"] == old.name
            plan = await request("preview_conversion", rule_id="texts")
            engine.change_locations(
                Locations(bronze=str(bronze), silver=str(silver), revision=engine.ws.revision)
            )
            assert (await request("list_files", layer="bronze"))["items"][0]["path"] == "新部門.txt"
            assert not (await request("list_files", layer="silver"))["items"]
            assert (await session.call_tool("read_silver", {"path": original})).isError
            assert (
                await session.call_tool(
                    "run_conversion", {"rule_id": "texts", "plan_token": plan["plan_token"]}
                )
            ).isError
            current = await request("preview_conversion", rule_id="texts")
            key = (await request("run_conversion", rule_id="texts", plan_token=current["plan_token"]))[
                "run_id"
            ]
            for _ in range(80):
                run = await request("get_run", run_id=key)
                if run["status"] != "running":
                    break
                await asyncio.sleep(0.1)
            assert run["success"] == 1
            entry = run["items"][0]["files"][0]
            assert (await request("read_silver", path=entry))["text"] == "切り替え後の文書"
            assert (silver / entry).is_file() and (engine.ws.silver / original).is_file()

    asyncio.run(asyncio.wait_for(suite(), timeout=35))
