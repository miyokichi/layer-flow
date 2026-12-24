"""The same workspace can use an existing shared Bronze and a separate Silver."""

from __future__ import annotations

import io
import os
import shutil
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from layerflow.catalog import Catalog
from layerflow.engine import Engine, Session, Watcher
from layerflow.locations import DEMO_FOLDERS, DEMO_SHARE, Folders, valid_windows_path
from layerflow.models import Browse, Locations, Selection, Settings
from layerflow.paths import Problem, Workspace
from layerflow.web import create_app


def choose(engine, bronze=None, silver=None, **options):
    return Locations(
        bronze=str(bronze or engine.ws.bronze),
        silver=str(silver or engine.ws.silver),
        revision=engine.ws.revision,
        **options,
    )


@pytest.fixture
def pair(tmp_path):
    first = tmp_path / "共有 部門" / "営業・社内"
    second = tmp_path / "AI用" / "変換結果"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    (first / "議事録.txt").write_text("会議の要点", "utf-8")
    return first, second


def convert(engine):
    key = engine.submit(Selection(rule_id="texts"), background=False)
    return engine.db.run(key)


def test_windows_network_and_drive_path_syntax():
    for valid in (
        r"\\files\社内",
        r"\\server\共有\営業部\議事録",
        r"\\fileserver.example.invalid\shared$\第 2 部",
        "Z:\\",
        "Z:/共有/資料",
        r"C:\出力",
    ):
        assert valid_windows_path(valid), valid
    for invalid in (
        r"\\files",
        r"\営業部",
        r"\\?\C:\docs",
        r"\\.\GLOBALROOT\secret",
        r"\\server\..\folder",
        r"\\files\共有\..\資料",
        "C:relative",
        "smb://server/home",
        r"C:\NUL",
        r"C:\report.txt:stream",
        r"\\server\share\wrong.",
    ):
        assert not valid_windows_path(invalid), invalid


def test_existing_shared_folder_is_not_copied_or_written(engine, pair):
    bronze, silver = pair
    before = (bronze / "議事録.txt").stat()
    old = engine.ws
    shared = Session(engine)
    engine.db.configure(Settings(watch=True, interval=80))
    proposal = choose(engine, bronze, silver)
    assert Folders(old, engine.db, limited=False).validate(proposal).workspace.bronze == bronze
    assert not list(silver.iterdir())
    assert engine.change_locations(proposal)["paused"]
    current = shared.current()
    assert current.ws == Workspace.open(old.home)
    assert current.ws.bronze_read_only and current.ws.silver == silver
    assert not current.db.settings().watch and current.db.settings().interval == 80
    assert current.db.rules() == engine.db.rules()
    assert not list(old.bronze.iterdir())
    assert not (bronze / ".layerflow").exists()
    with pytest.raises(Problem, match="読み取り専用"):
        current.ws.add("禁止/資料.txt", io.BytesIO(b"new"))
    assert convert(current)["success"] == 1
    assert (silver / "テキスト/議事録.txt/text.txt").read_text("utf-8") == "会議の要点"
    assert [p.name for p in bronze.iterdir()] == ["議事録.txt"]
    assert before.st_mtime_ns == (bronze / "議事録.txt").stat().st_mtime_ns
    assert Catalog(current).search("要点")
    assert convert(Engine(Workspace.open(old.home)))["skipped"] == 1
    with pytest.raises(Problem, match="保存先が変更"):
        convert(engine)


def test_identical_relative_names_do_not_cross_folders(engine, source, pair):
    bronze, silver = pair
    session = Session(engine)
    original = source("議事録.txt", "初回の資料")
    # Same name, length and mtime in two roots is not a match.
    other = bronze / original.name
    shutil.copystat(original, other)
    assert original.stat().st_size == other.stat().st_size
    job = convert(engine)
    plan = engine.preview(Selection(rule_id="texts"))
    default_output = engine.ws.silver / job["items"][0]["files"][0]
    engine.change_locations(choose(engine, bronze))
    current = session.current()
    assert current.db.history() == []
    assert not Catalog(current).silver()
    assert not Catalog(current).search("資料")
    assert current.preview(Selection(rule_id="texts"))["pending"] == 1
    with pytest.raises(Problem, match="確認後"):
        current.submit(Selection(rule_id="texts", plan_token=plan["plan_token"]), background=False)
    with pytest.raises(Problem, match="見つかりません"):
        current.db.run(job["id"])
    collision = convert(current)
    assert collision["failed"] == 1 and "別の原本" in collision["items"][0]["message"]
    assert default_output.read_text("utf-8") == "初回の資料"
    # Change just Silver and verify both pairs still work on return.
    current.change_locations(choose(current, silver=silver))
    current = session.current()
    assert current.ws.bronze == bronze and current.ws.silver == silver
    assert convert(current)["success"] == 1
    assert Catalog(current).search("要点")
    current.change_locations(choose(current, engine.ws.bronze, engine.ws.silver, bronze_read_only=False))
    restored = session.current()
    assert not restored.ws.customized
    assert len(restored.db.history()) == 1
    assert restored.db.history()[0]["id"] == job["id"]
    assert convert(restored)["skipped"] == 1 and Catalog(restored).search("初回")
    restored.change_locations(choose(restored, bronze, silver))
    assert convert(session.current())["skipped"] == 1


def test_dont_switch_mid_job_or_replace_settings_from_a_stale_tab(engine, pair):
    proposal = choose(engine, *pair)
    original = engine.ws
    with engine._lock().acquire(timeout=0), pytest.raises(Problem, match="実行中"):
        engine.change_locations(proposal)
    assert Workspace.open(original.home) == original
    assert not list(pair[1].iterdir())
    engine.change_locations(proposal)
    with pytest.raises(Problem, match="保存先が変更"):
        engine.db.configure(Settings(watch=True))
    with pytest.raises(Problem):
        Session(engine).current().change_locations(proposal)
    assert not engine.db.settings().watch


def test_watch_resets_observation_and_does_not_write_old_roots(engine, pair, source):
    origin = source("議事録.txt", "初回の資料")
    shutil.copystat(origin, pair[0] / origin.name)
    watcher = Watcher(engine)
    assert not watcher.scan()
    engine.change_locations(choose(engine, *pair))
    assert not watcher.scan()
    key = watcher.scan()
    active = watcher.session.current()
    active.thread.join(timeout=10)
    assert active.db.run(key)["success"] == 1
    assert not (engine.ws.silver / "テキスト").exists()
    assert (pair[1] / "テキスト/議事録.txt/text.txt").is_file()


def test_unreachable_locations_overlap_and_aliases_are_rejected(engine, pair, tmp_path):
    bronze, silver = pair
    bad = tmp_path / "missing"
    for first, second in [
        (bronze, bronze),
        (bronze, bronze / "nested"),
        (silver, silver.parent),
        (bronze, engine.ws.plugins / "new"),
        (engine.ws.state, silver),
        (engine.ws.home, silver),
        (bad, silver),
        (bronze, engine.ws.bronze / "out"),
        (bronze, bronze / "議事録.txt"),
        (bronze, bad / "missing"),
        ("relative", silver),
        ("../back", silver),
        (bronze, "smb://files/share"),
        (bronze, Path(tmp_path.anchor)),
    ]:
        with pytest.raises(Problem):
            engine.change_locations(choose(engine, first, second, create_silver=True))
    assert not bad.exists()
    assert not (bronze / "nested").exists()
    assert not list(silver.iterdir())
    assert Workspace.open(engine.ws.home) == engine.ws
    if os.name != "nt":
        with pytest.raises(Problem, match="マウント"):
            engine.change_locations(choose(engine, r"\\files\shared\docs", silver))
        alias = tmp_path / "指し先"
        alias.symlink_to(bronze, target_is_directory=True)
        with pytest.raises(Problem):
            engine.change_locations(choose(engine, alias, silver))
        with pytest.raises(Problem):
            engine.change_locations(choose(engine, bronze, alias / "out", create_silver=True))
        assert not (bronze / "out").exists()


def test_silver_not_created_until_confirmed_and_permission_failure_keeps_old_pair(
    engine, pair, monkeypatch
):
    bronze, silver = pair
    fresh = silver / "新しい保存先"
    proposal = choose(engine, bronze, fresh)
    folders = Folders(engine.ws, engine.db, limited=False)
    assert folders.validate(proposal).create_silver and not fresh.exists()
    with pytest.raises(Problem, match="新規作成"):
        engine.change_locations(proposal)
    assert not fresh.exists()

    def forbid(**kw):
        raise PermissionError

    with monkeypatch.context() as patch:
        patch.setattr("layerflow.locations.tempfile.TemporaryDirectory", forbid)
        with pytest.raises(Problem, match="書き込めません"):
            engine.change_locations(choose(engine, bronze, silver))
    assert Workspace.open(engine.ws.home) == engine.ws
    assert not list(silver.iterdir())
    engine.change_locations(choose(engine, bronze, fresh, create_silver=True))
    assert fresh.is_dir() and (fresh / ".layerflow-work/workspace-id").is_file()
    assert Workspace.open(engine.ws.home).silver == fresh


def test_silver_owned_elsewhere_not_modified_and_config_preserved(engine, pair, tmp_path):
    other = Engine(Workspace.open(tmp_path / "別の作業領域"))
    marker = other.ws.silver / ".layerflow-work/workspace-id"
    before = marker.read_bytes()
    with pytest.raises(Problem, match="別のワークスペース"):
        engine.change_locations(choose(engine, pair[0], other.ws.silver))
    assert marker.read_bytes() == before
    assert not list(other.ws.silver.glob(".layerflow-check*"))
    assert Workspace.open(engine.ws.home) == engine.ws


def test_preserve_toml_and_workspace_relative_paths(engine, pair, tmp_path):
    settings = engine.ws.home / "layerflow.toml"
    content = "# custom\nbronze='原本集'\nsilver='変換済'\ntimeout_seconds=22\n"
    settings.write_text(content, "utf-8")
    custom = Engine(Workspace.open(engine.ws.home))
    custom.change_locations(choose(custom, *pair))
    active = Session(custom).current()
    assert active.ws.timeout == 22 and active.ws.bronze == pair[0]
    assert settings.read_text("utf-8") == content
    active.change_locations(choose(active, custom.ws.bronze, custom.ws.silver, bronze_read_only=False))
    restored = Session(active).current()
    assert restored.ws.silver == custom.ws.silver and not restored.ws.customized
    (restored.ws.bronze / "議事録.txt").write_text("資料", encoding="utf-8")
    assert convert(restored)["success"] == 1
    copy = tmp_path / "復元先"
    shutil.copytree(restored.ws.home, copy)
    assert convert(Engine(Workspace.open(copy)))["skipped"] == 1


def test_legacy_database_upgrade_keeps_current_outputs(engine, source, pair):
    source()
    job = convert(engine)
    # Reduce the two scoped tables to their actual v1 primary key and columns.
    with sqlite3.connect(engine.db.path) as db:
        db.executescript("""
            DROP INDEX idx_runs_activity;
            DROP INDEX idx_runs_scope;
            ALTER TABLE runs DROP COLUMN scope;
            ALTER TABLE bundles RENAME TO old_index;
            CREATE TABLE bundles(
                target TEXT PRIMARY KEY, source TEXT NOT NULL,size INTEGER NOT NULL,mtime_ns TEXT NOT NULL,
                sha256 TEXT NOT NULL,script_id TEXT NOT NULL,revision TEXT NOT NULL,run_id TEXT NOT NULL,
                updated TEXT NOT NULL,files TEXT NOT NULL);
            INSERT INTO bundles SELECT target,source,size,mtime_ns,sha256,script_id,revision,run_id,
                updated,files FROM old_index;
            DROP TABLE old_index;
        """)
    db.close()
    migrated = Engine(Workspace.open(engine.ws.home))
    with migrated.db.db() as db:
        assert [r["name"] for r in db.execute("PRAGMA index_info(idx_runs_activity)")] == [
            "scope",
            "started",
        ]
    assert migrated.db.run(job["id"])["status"] == "success"
    assert Catalog(migrated).search("最初")
    assert convert(migrated)["skipped"] == 1
    migrated.change_locations(choose(migrated, *pair))
    assert not Session(migrated).current().db.history()


def client_for(engine, preview_host=""):
    return TestClient(
        create_app(engine, monitor=False, preview_host=preview_host),
        base_url="http://127.0.0.1",
        headers={"X-LayerFlow": "1"},
    )


def test_gui_existing_shared_bronze_and_read_only_enforced_on_api(engine, pair):
    bronze, silver = pair
    with client_for(engine) as client:
        original = client.get("/api/snapshot").json()
        payload = choose(engine, bronze, silver).model_dump()
        selected = client.post(
            "/api/locations/browse", json={"layer": "bronze", "path": str(bronze.parent)}
        ).json()
        assert selected["directories"] == [{"name": bronze.name, "path": str(bronze)}]
        assert not list(silver.iterdir())
        assert client.post("/api/locations/check", json=payload).status_code == 200
        assert client.get("/api/snapshot").json()["paths"] == original["paths"]
        assert client.put("/api/locations", json=payload).status_code == 200
        stale = {"X-LayerFlow-Revision": original["locations"]["revision"]}
        data = client.get("/api/snapshot").json()
        assert data["locations"]["bronze_read_only"]
        assert data["paths"]["bronze"] == str(bronze)
        assert data["bronze"][0]["path"] == "議事録.txt"
        assert client.post("/api/folders", data={"path": "営業部"}).status_code == 403
        assert (
            client.post(
                "/api/bronze", data={"path": "新規.txt"}, files={"file": ("新規.txt", b"new")}
            ).status_code
            == 403
        )
        assert client.post("/api/preview", headers=stale, json={}).status_code == 409
        assert client.put("/api/locations", json=payload).status_code == 409
        assert (
            client.get("/api/download", params={"layer": "bronze", "path": "議事録.txt"}).content
            == "会議の要点".encode()
        )
        assert client.post("/api/preview", json={}).json()["total"] == 1
        payload.update(bronze_read_only=False, revision=data["locations"]["revision"])
        assert client.put("/api/locations", json=payload).status_code == 200
        assert client.post("/api/folders", data={"path": "追加可"}).status_code == 200
        assert (bronze / "追加可").is_dir()


def test_disconnected_storage_recoverable_from_settings(engine, pair, tmp_path):
    engine.change_locations(choose(engine, *pair))
    for i, folder in enumerate(pair):
        folder.rename(tmp_path / f"切断{i}")
    offline = Engine(Workspace.open(engine.ws.home), allow_offline=True)
    assert all(not folder.exists() for folder in pair)
    with client_for(offline) as client:
        data = client.get("/api/snapshot").json()
        assert set(data["location_errors"]) == {"bronze", "silver"}
        assert data["paths"]["bronze"] == str(pair[0])
        assert client.get("/api/snapshot?settings_only=true").json()["settings_only"]
        assert client.post("/api/runs", json={}).status_code != 202
        settings = {**data["locations"]["defaults"], "revision": data["locations"]["revision"]}
        assert client.put("/api/locations", json=settings).status_code == 200
        assert not client.get("/api/snapshot").json()["location_errors"]
        assert all(not folder.exists() for folder in pair)


def test_preview_picker_confined_to_demo_and_real_switch_works(engine, pair):
    (engine.ws.state / "demo").write_text("synthetic", "utf-8")
    with client_for(engine, "preview.example.invalid") as client:
        base = "/api/locations"
        folders = engine.ws.home / DEMO_SHARE
        sample_a = folders / DEMO_FOLDERS["bronze"]
        sample_b = folders / DEMO_FOLDERS["silver"]
        assert sample_a.is_dir() and sample_b.is_dir()
        entries = client.post(base + "/browse", json={"layer": "bronze"}).json()["directories"]
        assert {row["path"] for row in entries} == {str(sample_a), str(engine.ws.bronze)}
        forbidden = [
            engine.ws.home.parent,
            engine.ws.plugins,
            engine.ws.state,
            engine.ws.silver,
            pair[0],
        ]
        if os.name != "nt":
            linked = engine.ws.bronze / "escape"
            linked.symlink_to(pair[0], target_is_directory=True)
            forbidden.extend([linked, linked / "child"])
        for outside in forbidden:
            assert (
                client.post(base + "/browse", json={"layer": "bronze", "path": str(outside)}).status_code
                == 403
            )
            spec = choose(engine, outside, sample_b).model_dump()
            assert client.post(base + "/check", json=spec).status_code == 403
            assert client.put(base, json=spec).status_code == 403
        malicious = choose(engine, engine.ws.bronze, pair[1]).model_dump()
        assert client.put(base, json=malicious).status_code == 403 and not list(pair[1].iterdir())
        spec = choose(engine, sample_a, sample_b).model_dump()
        assert client.put(base, json=spec).status_code == 200
        now = client.get("/api/snapshot").json()
        assert len(now["bronze"]) == 2 and not now["silver"]
        assert now["locations"]["limited"]


def test_picker_pagination_and_nonfile_entries(engine, pair):
    root = pair[0]
    for i in range(155):
        (root / f"部門{i:03}").mkdir()
    (root / ".private").mkdir()
    local = Folders(engine.ws, engine.db, limited=False)
    page1 = local.browse(Browse(layer="bronze", path=str(root)))
    page2 = local.browse(Browse(layer="bronze", path=str(root), offset=len(page1["directories"])))
    assert len(page1["directories"]) == 150 and len(page2["directories"]) == 5
    assert page2["directories"][-1]["name"] == "部門154"
    assert page1["total"] == 155 and page1["parent"] == str(root.parent)


@pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits")
def test_os_read_only_bronze_still_converts_and_write_only_actions_fail(engine, pair):
    bronze, silver = pair
    raw = bronze / "議事録.txt"
    bronze.chmod(0o555)
    raw.chmod(0o444)
    silver.chmod(0o555)
    try:
        if os.access(bronze, os.W_OK):
            pytest.skip("test user bypasses POSIX mode bits")
        with pytest.raises(Problem, match="書き込めません"):
            engine.change_locations(choose(engine, bronze, silver))
        silver.chmod(0o755)
        with pytest.raises(Problem, match="読み取り専用"):
            engine.change_locations(choose(engine, bronze, silver, bronze_read_only=False))
        engine.change_locations(choose(engine, bronze, silver))
        assert convert(Session(engine).current())["success"] == 1
        assert list(bronze.iterdir()) == [raw] and raw.read_text("utf-8") == "会議の要点"
    finally:
        bronze.chmod(0o755)
        raw.chmod(0o644)
        silver.chmod(0o755)


def test_lost_silver_marker_requires_a_deliberate_reconnection(engine, pair, tmp_path):
    engine.change_locations(choose(engine, *pair))
    session = Session(engine)
    current = session.current()
    previous = tmp_path / "original_volume"
    pair[1].rename(previous)
    # An empty mountpoint left behind by a detached volume must not be populated.
    pair[1].mkdir()
    with pytest.raises(Problem, match="管理ファイル"):
        convert(current)
    offline = Engine(Workspace.open(engine.ws.home), allow_offline=True)
    assert "管理ファイル" in offline.startup_warning and not list(pair[1].iterdir())
    with client_for(offline) as client:
        spec = choose(offline, *pair).model_dump()
        assert client.post("/api/locations/check", json=spec).json()["repair_silver"]
        assert not list(pair[1].iterdir())
        assert client.put("/api/locations", json=spec).status_code == 409
        assert not list(pair[1].iterdir())
        spec["repair_silver"] = True
        assert client.put("/api/locations", json=spec).status_code == 200
    assert convert(session.current())["success"] == 1
    assert (previous / ".layerflow-work/workspace-id").is_file()


@pytest.mark.skipif(os.name == "nt", reason="POSIX directory symlinks")
def test_parent_changed_to_symlink_blocks_following_bronze_and_silver(engine, pair, tmp_path):
    engine.change_locations(choose(engine, *pair, bronze_read_only=False))
    current = Session(engine).current()
    parents = [path.parent for path in pair]
    for index, parent in enumerate(parents):
        moved = tmp_path / f"移動{index}"
        parent.rename(moved)
        parent.symlink_to(moved, target_is_directory=True)
        try:
            with pytest.raises(Problem, match="場所が変わりました"):
                convert(current)
            if index == 0:
                with pytest.raises(Problem):
                    current.ws.add("禁止.txt", io.BytesIO(b"no"))
        finally:
            parent.unlink()
            moved.rename(parent)
    assert convert(current)["success"] == 1


def test_settings_and_single_result_do_not_walk_entire_share(engine, pair, monkeypatch):
    engine.change_locations(choose(engine, *pair))
    current = Session(engine).current()
    result = convert(current)["items"][0]["files"][0]

    def fail_scan(_):
        pytest.fail("A direct read should never scan all of Bronze")

    monkeypatch.setattr(Workspace, "inventory", fail_scan)
    with client_for(current) as client:
        assert client.get("/api/snapshot?settings_only=true").status_code == 200
        assert client.get("/api/read", params={"path": result}).json()["text"] == "会議の要点"
        assert client.get("/api/read", params={"path": result + "x"}).status_code == 404
    assert Catalog(current).read(result)["text"] == "会議の要点"
    (pair[0] / "議事録.txt").write_text("更新された内容", encoding="utf-8")
    with pytest.raises(Problem, match="古い結果"):
        Catalog(current).read(result)


@pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits")
def test_silver_work_area_must_allow_staging_even_when_root_is_writable(engine, pair):
    work = engine.publisher.work
    work.chmod(0o555)
    try:
        if os.access(work, os.W_OK):
            pytest.skip("test user bypasses POSIX mode bits")
        assert os.access(engine.ws.silver, os.W_OK)
        with pytest.raises(Problem, match="作業用フォルダ"):
            engine.change_locations(choose(engine, bronze=pair[0]))
        assert engine.db.current() and Workspace.open(engine.ws.home) == engine.ws
    finally:
        work.chmod(0o755)
