"""Saved inputs, outputs and named pairs are local bookmarks, independent of activation."""

import os
import shutil
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from layerflow.automation import JobSpec, ScheduleSpec
from layerflow.catalog import Catalog
from layerflow.engine import Engine, Session
from layerflow.locations import DEMO_FOLDERS, DEMO_SHARE, Folders
from layerflow.models import FolderPreset, Selection, Settings
from layerflow.paths import Workspace
from layerflow.platform import Platform
from layerflow.web import create_app

BASE = "/api/locations/presets"
ACTIVE = "/api/locations"
SNAPSHOT = "/api/snapshot?settings_only=true"


def client_for(engine):
    return TestClient(
        create_app(engine, monitor=False), base_url="http://localhost", headers={"X-LayerFlow": "1"}
    )


def entry(name, source=None, dest=None, *, read_only=True):
    return {
        "name": name,
        "kind": "pair" if source and dest else "bronze" if source else "silver",
        "bronze": str(source) if source else None,
        "silver": str(dest) if dest else None,
        "bronze_read_only": read_only,
    }


def add(client, spec):
    key = client.post(BASE, json=spec).raise_for_status().json()["id"]
    return next(p for p in client.get(BASE).json() if p["id"] == key)


def choose(client, *presets):
    config = client.get(SNAPSHOT).json()
    values = {"revision": config["locations"]["revision"], "preset_versions": {}}
    for p in presets:
        values["preset_versions"][p["id"]] = p["etag"]
        if p["bronze"]:
            values.update(bronze=p["bronze"], bronze_read_only=p["bronze_read_only"])
        if p["silver"]:
            values.update(silver=p["silver"])
    return values


def apply(client, *presets):
    spec = choose(client, *presets)
    check = client.post(ACTIVE + "/check", json=spec).raise_for_status().json()
    return client.put(ACTIVE, json={**spec, **check}).raise_for_status().json()


def edit_url(row):
    return f"{BASE}/{row['id']}?etag={row['etag']}"


def test_mix_inputs_and_outputs_keep_activity_separate_across_restarts(engine, tmp_path):
    ws = engine.ws
    session = Session(engine)
    platform = Platform(engine)
    job = platform.save_job(JobSpec(name="集計", tool_id="text_stats", arguments={"text": "見積"}))
    platform.save_schedule(ScheduleSpec(job_id=job["id"], frequency="daily", enabled=True))
    engine.db.configure(Settings(watch=True, interval=60))
    inputs = [tmp_path / name for name in ("営業", "経理")]
    outputs = [tmp_path / name for name in ("会議用", "決算用")]
    for root in inputs:
        root.mkdir()
        (root / "報告.txt").write_text(root.name, encoding="utf-8")
    outputs[0].mkdir()
    with client_for(engine) as client:
        assert client.get(BASE).json() == []
        initial = add(client, entry("最初", ws.bronze, ws.silver, read_only=False))
        a, b = [add(client, entry(x.name, source=x)) for x in inputs]
        x, y = [add(client, entry(x.name, dest=x)) for x in outputs]
        pair = add(client, entry("営業分", inputs[0], outputs[0]))
        assert not list(outputs[0].iterdir()) and not outputs[1].exists()
        assert engine.db.settings().watch and platform.schedules()[0]["enabled"]
        assert Workspace.open(ws.home) == ws
        assert len(client.get(SNAPSHOT).json()["locations"]["presets"]) == 6
        assert "presets" not in client.get("/api/snapshot?platform_only=true").json()["locations"]
        assert apply(client, a, x)["paused"]
        first = session.current()
        assert (
            first.ws.bronze == inputs[0] and first.ws.silver == outputs[0] and first.ws.bronze_read_only
        )
        assert not first.db.settings().watch and not Platform(first).jobs()
        run_id = first.submit(Selection(rule_id="texts"), background=False)
        assert first.db.run(run_id)["status"] == "success"
        pending = choose(client, b, y)
        assert client.post(ACTIVE + "/check", json=pending).json()["create_silver"]
        assert client.put(ACTIVE, json=pending).status_code == 409
        assert not outputs[1].exists() and session.current().ws == first.ws
        apply(client, b, y)
        second = session.current()
        assert not second.db.history() and not Catalog(second).search("営業")
        second.submit(Selection(rule_id="texts"), background=False)
        assert Catalog(second).search("経理")
        apply(client, pair)
        assert session.current().db.history()[0]["id"] == run_id
        assert Catalog(session.current()).search("営業")
        assert not Catalog(session.current()).search("経理")
    fresh = Engine(Workspace.open(ws.home))
    with client_for(fresh) as client:
        assert len(client.get(BASE).json()) == 6
        assert client.delete(edit_url(pair)).is_success
        assert Workspace.open(ws.home) == fresh.ws
        assert Catalog(fresh).search("営業") and (inputs[0] / "報告.txt").is_file()
        apply(client, initial)
        assert not Platform(session.current()).schedules()[0]["enabled"]
        assert session.current().ws.bronze == ws.bronze
        assert not session.current().ws.bronze_read_only
    assert {p.read_text("utf-8") for path in outputs for p in path.rglob("text.txt")} == {"営業", "経理"}


def test_validate_names_kinds_and_recheck_stale_bookmarks(engine, tmp_path):
    ws = engine.ws
    spec = entry(" 報告 ", ws.bronze, ws.silver)
    with client_for(engine) as client:
        for invalid in (
            {"name": "  "},
            {"name": "a" * 81},
            {"name": "a\nb"},
            {"kind": "other"},
            {"kind": "bronze"},
            {"bronze": None},
            {"silver": ""},
            {"revision": "x"},
            {"bronze_read_only": "false"},
        ):
            assert client.post(BASE, json={**spec, **invalid}).status_code == 422
        row = add(client, spec)
        assert row["name"] == "報告"
        assert client.post(BASE, json={**spec, "name": "報告"}).status_code == 409
        duplicate = client.post(BASE, json={**spec, "name": "別名"})
        assert duplicate.status_code == 409 and "報告" in duplicate.json()["detail"]
        # The input and output lists have distinct names, independent from pairs.
        add(client, entry("報告", source=ws.bronze))
        add(client, entry("報告", dest=ws.silver))
        preview = choose(client, row)
        assert client.post(ACTIVE + "/check", json=preview).is_success
        new = {**spec, "name": "Sales", "silver": str(tmp_path / "new")}
        assert client.put(edit_url(row), json=new).is_success
        assert client.post(BASE, json={**spec, "name": "sales"}).status_code == 409
        assert client.put(edit_url(row), json=new).status_code == 409
        assert client.delete(edit_url(row)).status_code == 409
        assert client.put(ACTIVE, json=preview).status_code == 409
        assert Workspace.open(ws.home) == ws
        latest = next(p for p in client.get(BASE).json() if p["name"] == "Sales")
        assert latest["id"] == row["id"] and latest["etag"] != row["etag"]
        waiting = choose(client, latest)
        assert client.delete(edit_url(latest)).is_success
        assert client.put(ACTIVE, json={**waiting, "create_silver": True}).status_code == 409
        assert not (tmp_path / "new").exists()
        assert client.delete(edit_url(latest)).status_code == 404


def test_disconnected_registration_does_not_block_others(engine, tmp_path, monkeypatch):
    ext = tmp_path / "切断"
    ext.mkdir()
    spec = entry("共有", ext, tmp_path / "予定")
    with client_for(engine) as client:
        row = add(client, spec)
        ext.rename(tmp_path / "一時退避")

        def fail_scan(*args):
            pytest.fail("unused folders were contacted")

        with monkeypatch.context() as patch:
            patch.setattr(Workspace, "inventory", fail_scan)
            patch.setattr("layerflow.locations._readable", fail_scan)
            assert client.get(SNAPSHOT).json()["locations"]["presets"] == [row]
            assert client.put(edit_url(row), json={**spec, "name": "社内"}).is_success
        renamed = client.get(BASE).json()[0]
        assert client.post(ACTIVE + "/check", json=choose(client, renamed)).status_code == 503
        assert not (tmp_path / "予定").exists()
        valid = add(client, entry("代替", engine.ws.bronze, tmp_path / "代替"))
        apply(client, valid)
        assert Workspace.open(engine.ws.home).silver == tmp_path / "代替"
        assert client.delete(edit_url(renamed)).is_success


def test_no_write_into_registered_input_and_protect_private_paths(engine, tmp_path, monkeypatch):
    ws = engine.ws
    shared = tmp_path / "社外秘"
    shared.mkdir()
    external = Engine(Workspace.open(tmp_path / "別ワークスペース"))
    with client_for(engine) as client:
        add(client, entry("原本", source=shared))
        block = [
            entry("相対", source="relative"),
            entry("なし", source=tmp_path / "不存在"),
            entry("親子", shared, shared / "出力"),
            entry("内部", dest=ws.state / "new"),
            entry("全体", source=Path(tmp_path.anchor)),
            entry("プラグイン", source=ws.plugins),
            entry("上書き", dest=shared),
            entry("別", dest=external.ws.silver),
        ]
        if os.name != "nt":
            alias = tmp_path / "リンク"
            alias.symlink_to(shared, target_is_directory=True)
            block.append(entry("リンク", source=alias))
        monkeypatch.setattr("layerflow.locations._probe", lambda *_: pytest.fail("unexpected probe"))
        for bad in block:
            assert client.post(BASE, json=bad).status_code in (400, 403, 503), bad
        choice = {
            "bronze": str(ws.bronze),
            "silver": str(shared / "結果"),
            "revision": ws.revision,
            "create_silver": True,
        }
        assert client.put(ACTIVE, json=choice).status_code == 400
        assert not list(shared.iterdir())
        assert len(client.get(BASE).json()) == 1


def test_folder_library_upgrades_existing_workspace_and_moves_with_it(engine, tmp_path):
    home = engine.ws.home
    with sqlite3.connect(engine.db.path) as db:
        db.execute("DROP TABLE folder_presets")
    db.close()
    again = Engine(Workspace.open(home))
    assert again.ws == engine.ws and again.db.rules() == engine.db.rules()
    spec = FolderPreset(**entry("標準", again.ws.bronze, again.ws.silver))
    Folders(again.ws, again.db, limited=False).save_preset(spec)
    copy = tmp_path / "移転先"
    shutil.copytree(home, copy)
    moved = Engine(Workspace.open(copy))
    row = Folders(moved.ws, moved.db, limited=False).presets()[0]
    assert Path(row["bronze"]) == copy / "bronze" and Path(row["silver"]) == copy / "silver"


def test_preview_confines_registration_and_listing_to_demo_paths(engine, tmp_path):
    ws = engine.ws
    outside = tmp_path / "手元"
    outside.mkdir()
    with client_for(engine) as client:
        private = add(client, entry("手元", source=outside))
    (ws.state / "demo").write_text("synthetic", encoding="utf-8")
    with client_for(engine) as client:
        assert not client.get(BASE).json()
        assert client.delete(edit_url(private)).status_code == 404
        for spec in (
            entry("原本", source=outside),
            entry("出力", dest=outside),
            entry("社内", outside, ws.silver),
        ):
            assert client.post(BASE, json=spec).status_code == 403
        shared = ws.home / DEMO_SHARE
        demo = add(
            client, entry("サンプル", shared / DEMO_FOLDERS["bronze"], shared / DEMO_FOLDERS["silver"])
        )
        apply(client, demo)
        assert len(client.get("/api/snapshot").json()["bronze"]) == 2
        assert str(outside) not in client.get(SNAPSHOT).text
