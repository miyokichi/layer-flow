"""The global dashboard uses only the local registry and run history."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from layerflow import __version__
from layerflow.activity import JST
from layerflow.automation import JobSpec, ScheduleSpec
from layerflow.builtin_tools import EXAMPLES
from layerflow.catalog import Catalog
from layerflow.engine import Engine
from layerflow.locations import Folders
from layerflow.paths import Problem, Workspace
from layerflow.platform import Platform
from layerflow.publish import Publisher
from layerflow.store import Store
from layerflow.web import create_app

FAST = "/api/snapshot?platform_only=true"


@pytest.fixture
def client(engine):
    with TestClient(
        create_app(engine, monitor=False), base_url="http://localhost", headers={"X-LayerFlow": "1"}
    ) as api:
        yield api


def forbidden(*args, **kwargs):
    raise AssertionError("a platform request accessed LayerFlow document storage")


def test_standalone_startup_leaves_document_directories_uninitialized(tmp_path):
    home = tmp_path / "tools"
    workspace = Workspace.open(home, platform_only=True)
    engine = Engine(workspace, platform_only=True)
    tools = Platform(engine, include_documents=False).tools()
    assert any(tool["id"] == "text_stats" for tool in tools)
    assert workspace.plugins.is_dir() and engine.db.path.is_file()
    assert not workspace.bronze.exists() and not workspace.silver.exists()
    full = Engine(Workspace.open(home))
    assert full.ws.bronze.is_dir() and full.ws.silver.is_dir()


def test_platform_snapshot_skips_documents_and_scans_plugins_once(engine, client, source, monkeypatch):
    source("社員名簿.txt", "ダッシュボードに含めない")
    (engine.ws.plugins / "broken.py").write_text("def", encoding="utf-8")
    platform = Platform(engine)
    job = platform.save_job(
        JobSpec(name="定期変換", tool_id="layerflow.convert", arguments={"rule_id": "texts"})
    )
    schedule = platform.save_schedule(ScheduleSpec(job_id=job["id"], frequency="daily"))
    calls = []
    discover = engine.db.scripts

    def scripts():
        calls.append(True)
        return discover()

    monkeypatch.setattr(engine.db, "scripts", scripts)
    monkeypatch.setattr(Catalog, "snapshot", forbidden)
    monkeypatch.setattr(Workspace, "inventory", forbidden)
    monkeypatch.setattr(Publisher, "check_owner", forbidden)
    monkeypatch.setattr(Folders, "info", forbidden)
    monkeypatch.setattr(Store, "bundles", forbidden)
    monkeypatch.setattr(Store, "last_items", forbidden)
    response = client.get(FAST)
    assert response.status_code == 200 and "社員名簿.txt" not in response.text
    assert len(calls) == 1
    data = response.json()
    assert data["platform_only"] and not data["settings_only"]
    assert data["version"] == __version__ and not data["demo"] and not data["cloud"]
    assert not data["downloadable"] and data["scheduler"] == {"running": False, "error": ""}
    assert data["paths"]["plugins"] == str(engine.ws.plugins)
    assert data["locations"]["revision"] == engine.ws.revision
    assert data["settings"] == engine.db.settings().model_dump()
    assert data["plugin_errors"] and "broken.py" in data["plugin_errors"][0]
    assert data["jobs"][0]["id"] == job["id"] and data["schedules"] == [schedule]
    tools = {tool["id"]: tool for tool in data["tools"]}
    assert tools["normalize_text"]["kind"] == "converter"
    rule = tools["layerflow.convert"]["input_schema"]["properties"]["rule_id"]
    assert rule["enumNames"][rule["enum"].index("texts")] == engine.db.rules()["texts"].name
    assert tools["text_stats"]["example"] == EXAMPLES["text_stats"]
    assert data["history"] == data["activity"]["tools"] == data["activity"]["recent"] == []
    assert len(data["activity"]["days"]) == 14
    assert all(row["total"] == row["success"] == row["failed"] == 0 for row in data["activity"]["days"])


def test_metadata_refresh_after_scope_change_without_recovering_shares(engine, client, monkeypatch):
    old = client.get(FAST).json()["locations"]["revision"]
    Platform(engine).save_job(JobSpec(name="元のジョブ", tool_id="layerflow.inventory"))
    remote = replace(
        engine.ws,
        bronze=engine.ws.home.parent / "未接続原本",
        silver=engine.ws.home.parent / "未接続出力",
        revision="new",
        customized=True,
    )
    engine.db.save_locations(remote)
    with monkeypatch.context() as patch:
        patch.setattr(Workspace, "check_bronze", forbidden)
        patch.setattr(Publisher, "check_owner", forbidden)
        patch.setattr(Publisher, "recover", forbidden)
        patch.setattr("layerflow.paths.drive_root", forbidden)
        result = client.get(FAST).json()
    assert result["locations"]["revision"] == "new" and not result["jobs"]
    assert not remote.bronze.exists() and not remote.silver.exists()
    stale = {"X-LayerFlow-Revision": old}
    assert client.delete("/api/rules/texts", headers=stale).status_code == 409
    assert (
        client.post(
            "/api/jobs", headers=stale, json={"name": "無効", "tool_id": "text_stats"}
        ).status_code
        == 409
    )
    full = client.get("/api/snapshot").json()
    assert full["locations"]["revision"] == "new"
    assert set(full["location_errors"]) == {"bronze", "silver"}
    assert any(rule["id"] == "texts" for rule in full["rules"])


def test_activity_includes_legacy_runs_jst_midnight_and_only_current_scope(engine, client):
    midnight = datetime.now(JST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)

    def record(delta, status, tool=None, *, scope=None):
        started = (midnight + delta).isoformat(timespec="milliseconds")
        binding = None
        if tool:
            binding = {
                "tool_id": tool,
                "kind": "function",
                "arguments": {},
                "revision": "1",
                "allow_ai": True,
            }
        key = engine.db.start("実行", "gui", 1, binding=binding)
        with engine.db.db() as db:
            db.execute(
                "UPDATE runs SET started=?,status=?,scope=? WHERE id=?",
                (started, status, scope or engine.ws.scope, key),
            )
        return key, started

    record(timedelta(days=-30), "success", "old")
    record(timedelta(days=-29), "success", "csv_summary")
    record(timedelta(days=-14), "success", "text_stats")
    record(timedelta(days=-13), "skipped", "text_stats")
    record(timedelta(milliseconds=-1), "failed", "text_stats")
    legacy, _ = record(timedelta(), "success")
    latest, timestamp = record(timedelta(), "partial", "text_stats")
    record(timedelta(), "success", "other", scope="other-scope")
    fast = client.get(FAST).json()
    activity = fast["activity"]
    days = activity["days"]
    today = midnight.astimezone(JST).date()
    assert [row["date"] for row in days] == [
        (today - timedelta(days=i)).isoformat() for i in range(13, -1, -1)
    ]
    assert days[0]["success"] == 1 and days[-2]["failed"] == 1
    assert days[-1] == {"date": today.isoformat(), "total": 2, "success": 1, "failed": 1}
    assert sum(row["total"] for row in days) == 4
    assert [entry["id"] for entry in activity["recent"][:2]] == [latest, legacy]
    assert len(activity["recent"]) == 7 and fast["history"] == activity["recent"]
    assert activity["tools"][0] == {"tool_id": "text_stats", "count": 4, "last_run": timestamp}
    assert [row["tool_id"] for row in activity["tools"]] == ["text_stats", "csv_summary"]
    for url in ("/api/snapshot", "/api/snapshot?settings_only=true"):
        data = client.get(url).json()
        assert data["activity"] == activity and not data["platform_only"]
        assert data["settings_only"] == ("?" in url) and "rules" in data and "bronze" in data
    for _ in range(31):
        record(timedelta(), "success")
    summary = client.get(FAST).json()
    assert len(summary["history"]) == 8 and len(summary["activity"]["recent"]) == 30
    assert summary["activity"]["days"][-1]["total"] == 33


def test_function_only_registry_hides_document_jobs_even_after_refresh(engine, monkeypatch):
    full = Platform(engine)
    job = full.save_job(JobSpec(name="資料", tool_id="layerflow.inventory"))
    full.save_schedule(ScheduleSpec(job_id=job["id"], frequency="weekly"))
    monkeypatch.setattr(Store, "rules", forbidden)
    monkeypatch.setattr("layerflow.adapters.Documents.tools", forbidden)
    for origin in ("gui", "cli", "mcp"):
        service = Platform(engine, origin, include_documents=False)
        assert service.jobs() == service.schedules() == []
        tools = service.tools()
        assert tools and all(tool["kind"] == "function" for tool in tools)
        if origin != "gui":
            assert all("example" not in tool for tool in tools)
        with pytest.raises(Problem):
            service.preview("layerflow.inventory", {})
        with pytest.raises(Problem):
            service.run("layerflow.inventory", {}, background=False)
        with pytest.raises(Problem):
            service.run_job(job["id"], background=False)
        with pytest.raises(Problem):
            service.delete_job(job["id"], job["etag"])
    assert not engine.db.history()
    service = Platform(engine, "mcp", include_documents=False)
    key = service.run("text_stats", {"text": "abc"}, background=False)
    assert engine.db.run(key)["result"]["characters"] == 3


def test_run_filters_apply_within_scope_before_pagination(engine, client):
    def record(kind, origin="mcp", *, failed=False, store=engine.db):
        binding = None
        if kind:
            tool = {
                "function": "text_stats",
                "converter": "normalize_text",
                "layerflow": "layerflow.inventory",
            }
            binding = {
                "tool_id": tool[kind],
                "kind": kind,
                "arguments": {},
                "revision": "1",
                "allow_ai": kind != "converter",
            }
        key = store.start("処理", origin, 1, binding=binding)
        store.finish(key, "エラー" if failed else "", single=kind == "function")
        return key

    first = record("function")
    legacy = record(None, "watch")
    second = record("function")
    failed = record("function", failed=True)
    direct = record("converter", "gui")
    third = record("function")
    scheduled = record("function", "schedule")
    native = record("layerflow")
    other = Store(replace(engine.ws, bronze=engine.ws.home / "別の原本"))
    record("function", store=other)

    def ids(**filters):
        response = client.get("/api/runs", params=filters)
        assert response.status_code == 200
        return [row["id"] for row in response.json()]

    assert (
        ids(group="", origin="", status="")
        == ids()
        == [
            native,
            scheduled,
            third,
            direct,
            failed,
            second,
            legacy,
            first,
        ]
    )
    assert ids(group="layerflow") == [native, direct, legacy]
    assert ids(group="function") == [scheduled, third, failed, second, first]
    assert ids(status="failed") == [failed]
    assert ids(origin="schedule") == [scheduled]
    assert ids(group="layerflow", origin="watch") == [legacy]
    assert ids(group="layerflow", status="failed") == []
    filters = {"group": "function", "status": "success", "origin": "mcp", "limit": 2}
    assert ids(**filters, offset=0) == [third, second]
    assert ids(**filters, offset=2) == [first]
    assert ids(**filters, offset=3) == []
    assert engine.db.history(visibility="functions", group="layerflow") == []
    assert engine.db.history(visibility="legacy", group="function") == []


def test_run_filters_validate_query_bounds(client):
    for invalid in (
        {"group": "converter"},
        {"status": "x" * 33},
        {"origin": "x" * 33},
        {"offset": -1},
        {"limit": 0},
        {"limit": 201},
    ):
        assert client.get("/api/runs", params=invalid).status_code == 422
