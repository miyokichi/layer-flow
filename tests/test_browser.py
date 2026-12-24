"""Optional repeatable browser tests. Set LAYERFLOW_BROWSER_TEST=1 to include them."""

import os
import shutil
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from layerflow.web import create_app

pytestmark = pytest.mark.skipif(
    os.getenv("LAYERFLOW_BROWSER_TEST") != "1", reason="opt-in headless Chromium tests"
)


@pytest.fixture
def url(engine):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(create_app(engine), port=port, log_level="error", access_log=False)
    )
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    assert server.started
    try:
        yield f"http://127.0.0.1:{port}/"
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()


@pytest.fixture
def page(url, tmp_path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=shutil.which("chromium"))
        view = browser.new_page(locale="ja-JP", viewport={"width": 1280, "height": 840})
        errors = []
        view.on("pageerror", lambda e: errors.append(str(e)))
        view.set_default_timeout(7000)
        view.goto(url)
        view.wait_for_selector("h1")
        try:
            yield view
        finally:
            view.screenshot(path=str(tmp_path / "last.png"))
            browser.close()
        assert not errors


def action(page, key, suffix=""):
    return page.locator(f'[data-action="{key}"]{suffix}').first


def completed(page):
    page.locator("#dialog-title").get_by_text("実行結果", exact=True).wait_for(timeout=15000)
    assert "失敗" not in page.locator("#modal .plan-title").inner_text()


def close(page):
    page.locator("#modal .modal-head button").click()
    page.wait_for_selector("#modal", state="hidden")


def test_full_flow(engine, page, tmp_path):
    from playwright.sync_api import expect

    page.locator("#sidebar nav a[href='#layerflow']").click()
    # A folder upload preserves paths, and selecting it twice never replaces the original.
    folder = tmp_path / "関西部門"
    (folder / "週報").mkdir(parents=True)
    filename = "関西部門/週報/今週のメモ.txt"
    input_file = tmp_path / filename
    original = "お知らせ\nTODO：出張精算を提出\nTODO: 詳細を報告\n"
    input_file.write_text(original, encoding="utf-8")
    (folder / "下書き.txt").write_text("部内限定", encoding="utf-8")
    action(page, "upload").click()
    page.locator("#choose-folder").set_input_files(str(folder))
    expect(page.locator(".queue-list .item")).to_have_count(2)
    action(page, "send-files").click()
    expect(page.locator("#modal")).to_contain_text("2 件追加しました")
    assert (engine.ws.bronze / filename).read_text("utf-8") == original
    action(page, "upload-run").click()
    expect(page.locator(".plan-summary")).to_contain_text("新規・更新 2 件")
    action(page, "confirm-run").click()
    completed(page)
    expect(page.locator(".result")).to_have_count(2)
    close(page)
    input_file.write_text("変更後", encoding="utf-8")
    action(page, "upload").click()
    page.locator("#upload-path").fill("関西部門/週報")
    page.locator("#choose-files").set_input_files(str(input_file))
    action(page, "send-files").click()
    expect(page.locator("#modal")).to_contain_text("同名の原本")
    assert (engine.ws.bronze / filename).read_text("utf-8") == original
    close(page)

    # The global search navigates to a Silver file, source metadata, and a download.
    page.keyboard.press("Control+k")
    page.locator("#global-query").fill("出張精算")
    page.locator(".search-hit").first.click()
    expect(page.locator("#config-code")).to_contain_text("出張精算を提出")
    with page.expect_download() as download:
        action(page, "download", '[data-layer="silver"]').click()
    assert download.value.path().read_text("utf-8") == original
    page.locator('#modal [data-action="open-bronze"]').click()
    expect(page.locator("#modal")).to_contain_text(filename)
    close(page)
    page.locator("#layer-nav a[href='#files']").click()
    page.locator("#file-query").fill("今週")
    expect(page.locator(".choose-file")).to_have_count(1)
    page.locator(".choose-file").check()
    action(page, "selected-run").click()
    expect(page.locator("#modal")).to_contain_text("変換済み 1 件")
    close(page)
    action(page, "layer", '[data-layer="silver"]').click()
    expect(page.locator(".file-table tbody tr")).to_have_count(2)

    # A trusted local file is discovered, explicitly registered, then used by a new rule.
    page.locator("#sidebar nav a[href='#scripts']").click()
    action(page, "register").click()
    shutil.copyfile(
        Path(__file__).parents[1] / "examples/meeting_notes.py", engine.ws.plugins / "my_tasks.py"
    )
    action(page, "rescan").click()
    page.locator('#candidates [data-action="approve-script"]').click()
    action(page, "confirm").click()
    expect(page.locator("#scripts-list")).to_contain_text("登録済み")
    action(page, "new-rule", '[data-script="meeting_tasks"]').click()
    form = page.locator("#rule-form")
    form.locator('[name="name"]').fill("TODO 抽出")
    form.locator('[name="folder"]').fill("関西部門")
    form.locator('[name="destination"]').fill("タスク")
    form.locator('[name="exclude"]').fill("*下書き*")
    expect(page.locator("#match-preview")).to_contain_text("1 件")
    action(page, "save-rule").click()
    page.wait_for_selector("#modal", state="hidden")
    page.locator("#sidebar nav a[href='#layerflow']").click()
    page.locator("#layer-nav a[href='#rules']").click()
    page.locator("#rule-query").fill("TODO")
    row = page.locator(".rules-table tbody tr")
    expect(row).to_have_count(1)
    row.locator('[data-action="toggle-rule"]').click()
    expect(row.locator('[data-action="run-rule"]')).to_be_disabled()
    row.locator('[data-action="toggle-rule"]').click()
    expect(row.locator('[data-action="run-rule"]')).to_be_enabled()
    row.locator('[data-action="run-rule"]').click()
    action(page, "confirm-run").click()
    completed(page)
    expect(page.locator(".result")).to_have_count(1)
    page.locator('#modal [data-action="open-silver"]').first.click()
    expect(page.locator("#config-code")).to_contain_text("- [ ] 出張精算を提出")
    close(page)
    row.locator('[data-action="rule-menu"]').click()
    page.locator('#menu [data-action="edit-rule"]').click()
    form.locator('[name="name"]').fill("TODO 追加")
    action(page, "save-rule").click()
    expect(row).to_contain_text("TODO 追加")
    row.locator('[data-action="rule-menu"]').click()
    action(page, "delete-rule").click()
    action(page, "confirm").click()
    expect(page.locator("#rules-list")).to_contain_text("該当するルールはありません")
    assert (engine.ws.silver / "タスク" / filename / "tasks.md").exists()

    # Settings, AI config, history, and real directory monitoring.
    page.locator("#sidebar nav a[href='#ai']").click()
    expect(page.locator("#config-code")).to_contain_text("mcpServers")
    expect(page.locator("#config-code")).not_to_contain_text("--allow-run")
    action(page, "ai-permission").click()
    expect(page.locator("#config-code")).to_contain_text("--allow-run")
    page.locator("#sidebar nav a[href='#layerflow']").click()
    page.locator("#layer-nav a[href='#settings']").click()
    page.locator("#interval").fill("3")
    action(page, "interval").click()
    expect(page.locator("#toasts")).to_contain_text("スキャン間隔")
    action(page, "watch").click()
    expect(page.locator("#main .switch")).to_have_attribute("aria-checked", "true")
    (engine.ws.bronze / "監視確認.txt").write_text("監視テスト", encoding="utf-8")
    for _ in range(110):
        page.wait_for_timeout(100)
        if any(r["origin"] == "watch" and r["status"] == "success" for r in engine.db.history()):
            break
    assert (engine.ws.silver / "テキスト/監視確認.txt/text.txt").is_file()
    action(page, "watch").click()
    page.locator("#sidebar nav a[href='#history']").click()
    expect(page.locator("#history-list")).to_contain_text("自動変換")
    page.locator(".history-table tbody tr").first.click()
    completed(page)
    expect(page.locator(".result-list")).to_contain_text("監視確認.txt")


def test_mobile_navigation_and_forms(engine, page, source):
    from playwright.sync_api import expect

    source("営業部/毎月の売上.xlsx", b"invalid")
    page.set_viewport_size({"width": 390, "height": 844})
    page.reload()
    expect(page.locator("h1")).to_contain_text("ホーム")
    expect(page.locator(".rules-table")).to_have_count(0)
    page.locator('#topbar [data-action="sidebar"]').click()
    page.locator('#sidebar nav a[href="#layerflow"]').click()
    expect(page.locator("h1")).to_contain_text("資料管理")
    assert page.locator(".rules-table .row-title").first.bounding_box()["height"] < 65
    assert not page.evaluate("document.documentElement.scrollWidth>innerWidth")
    action(page, "run").click()
    action(page, "confirm-run").click()
    expect(page.locator("#modal")).to_contain_text("変換できませんでした")
    close(page)
    for route in ["files", "settings", "rules"]:
        page.locator(f'#layer-nav a[href="#{route}"]').click()
        page.wait_for_selector(f'#main[data-page="{route}"] h1')
        assert not page.evaluate("document.documentElement.scrollWidth>innerWidth"), route
    for route in [
        "scripts",
        "jobs",
        "schedules",
        "history",
        "ai",
        "preferences",
        "dashboard",
        "layerflow",
    ]:
        page.locator('#topbar [data-action="sidebar"]').click()
        page.locator(f'#sidebar nav a[href="#{route}"]').click()
        page.wait_for_selector(f'#main[data-page="{route}"] h1')
        assert not page.evaluate("document.documentElement.scrollWidth>innerWidth"), route
    action(page, "new-rule").click()
    expect(page.locator("#rule-form")).to_be_visible()
    assert page.locator(".modal-body").evaluate("e=>e.scrollWidth<=e.clientWidth+1")


def test_select_only_one_file_in_rule_preview_and_retry_failed(page, engine, source):
    from playwright.sync_api import expect

    source("資料/01.txt", "有効")
    bad = source("資料/02.txt", b"\x00\x00")
    page.locator('#sidebar nav a[href="#layerflow"]').click()
    action(page, "run-rule", '[data-id="texts"]').click()
    files = page.locator(".plan-list input")
    expect(files).to_have_count(2)
    files.last.uncheck()
    expect(page.locator(".plan-title .pill")).to_have_text("対象 1 件")
    page.locator("#force").check()
    expect(page.locator(".plan-summary")).to_contain_text("再変換を含む 1 件")
    action(page, "confirm-run").click()
    completed(page)
    expect(page.locator(".result")).to_have_count(1)
    assert (engine.ws.silver / "テキスト/資料/01.txt/text.txt").is_file()
    close(page)
    action(page, "run").click()
    action(page, "confirm-run").click()
    expect(page.locator("#dialog-title")).to_have_text("実行結果")
    action(page, "filter-result").click()
    expect(page.locator(".result")).to_have_count(1)
    expect(page.locator(".result")).to_contain_text("資料/02.txt")
    bad.write_text("修正済み", encoding="utf-8")
    action(page, "retry-source").click()
    expect(page.locator(".plan-title .pill")).to_have_text("対象 1 件")
    action(page, "confirm-run").click()
    completed(page)
    assert (engine.ws.silver / "テキスト/資料/02.txt/text.txt").read_text("utf-8") == "修正済み"


def test_select_existing_network_folder_and_create_output_from_picker(page, engine, tmp_path):
    from playwright.sync_api import expect

    shared = tmp_path / "営業部 共有"
    shared.mkdir()
    file = shared / "業務.txt"
    file.write_text("書き込みせずに変換", encoding="utf-8")
    page.locator('#sidebar nav a[href="#layerflow"]').click()
    page.locator('#layer-nav a[href="#settings"]').click()
    bronze = page.locator("#bronze-path")
    silver = page.locator("#silver-path")
    expect(bronze).to_have_value(str(engine.ws.bronze))
    expect(silver).to_have_value(str(engine.ws.silver))
    # A typed path works; a nested output must fail without changing anything.
    bronze.fill(str(shared))
    expect(page.locator("#bronze-read-only")).to_be_checked()
    silver.fill(str(shared / "処理結果"))
    action(page, "save-locations").click()
    expect(page.locator("#location-message")).to_contain_text("親子")
    assert not (shared / "処理結果").exists()
    action(page, "undo-locations").click()
    expect(bronze).to_have_value(str(engine.ws.bronze))
    # The server-side picker actually traverses folders. Selecting a root never uploads files.
    action(page, "browse-location", '[data-layer="bronze"]').click()
    expect(page.locator("#picker-path")).to_have_value(str(engine.ws.bronze))
    action(page, "picker-up").click()
    expect(page.locator("#picker-path")).to_have_value(str(engine.ws.home))
    action(page, "picker-up").click()
    page.locator(".picker-row").filter(has_text=shared.name).click()
    action(page, "choose-location").click()
    expect(bronze).to_have_value(str(shared))
    expect(page.locator("#bronze-read-only")).to_be_checked()
    action(page, "browse-location", '[data-layer="silver"]').click()
    page.locator("#picker-path").fill(str(tmp_path))
    page.locator("#picker-path").press("Enter")
    expect(page.locator("#picker-path")).to_have_value(str(tmp_path))
    action(page, "picker-new").click()
    page.locator("#picker-name").fill("整理済み")
    action(page, "choose-location").click()
    target = tmp_path / "整理済み"
    expect(silver).to_have_value(str(target))
    action(page, "check-locations").click()
    expect(page.locator("#silver-status")).to_contain_text("新規作成")
    assert not target.exists()
    action(page, "save-locations").click()
    expect(page.locator("#modal")).to_contain_text("フォルダの変更を確認")
    close(page)
    assert not target.exists()
    action(page, "save-locations").click()
    action(page, "apply-locations").click()
    expect(page.locator("#toasts")).to_contain_text("フォルダ設定を保存")
    assert target.exists()
    page.reload()
    expect(bronze).to_have_value(str(shared))
    expect(silver).to_have_value(str(target))
    page.locator('#layer-nav a[href="#files"]').click()
    expect(page.locator(".path-bar")).to_contain_text("読み取り専用")
    expect(page.locator("#file-list")).to_contain_text(file.name)
    expect(page.locator('[data-action="upload"],[data-action="new-folder"]')).to_have_count(0)
    page.locator(".choose-file").check()
    action(page, "selected-run").click()
    action(page, "confirm-run").click()
    completed(page)
    close(page)
    assert (target / "テキスト" / file.name / "text.txt").read_text("utf-8") == file.read_text("utf-8")
    assert list(shared.iterdir()) == [file]
    page.locator('.path-bar [data-action="go"]').click()
    action(page, "default-locations").click()
    expect(bronze).to_have_value(str(engine.ws.bronze))
    action(page, "save-locations").click()
    action(page, "apply-locations").click()
    expect(page.locator("#modal")).not_to_be_visible()
    page.locator('#layer-nav a[href="#files"]').click()
    expect(page.locator("#file-list")).to_contain_text("まだありません")
    expect(page.locator('[data-action="new-folder"]')).to_be_visible()
    assert file.exists() and (target / "テキスト").exists()


def test_mobile_settings_paths_survive_watch_refresh_and_pause_on_switch(page, engine, tmp_path):
    from playwright.sync_api import expect

    shared = tmp_path / "組織共通領域" / "顧客ごとの参考資料"
    shared.mkdir(parents=True)
    target = tmp_path / "出力専用フォルダ"
    target.mkdir()
    page.set_viewport_size({"width": 360, "height": 760})
    page.goto(page.url.split("#")[0] + "#settings")
    page.locator("#bronze-path").fill(str(shared))
    page.locator("#silver-path").fill(str(target))
    page.locator('#main [data-action="watch"]').click()
    expect(page.locator('#main [data-action="watch"]')).to_have_attribute("aria-checked", "true")
    expect(page.locator("#bronze-path")).to_have_value(str(shared))
    action(page, "browse-location", '[data-layer="bronze"]').click()
    expect(page.locator(".picker-empty")).to_be_visible()
    assert page.locator(".modal-body").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
    close(page)
    action(page, "check-locations").click()
    expect(page.locator("#bronze-status")).to_contain_text("読み取り可")
    expect(page.locator("#silver-status")).to_contain_text("書き込み可")
    assert page.locator("#locations").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
    action(page, "save-locations").click()
    expect(page.locator(".review-body")).to_contain_text("フォルダ監視をオフ")
    action(page, "apply-locations").click()
    expect(page.locator('#main [data-action="watch"]')).to_have_attribute("aria-checked", "false")
    assert not engine.db.settings().watch
    assert not page.evaluate("document.documentElement.scrollWidth>innerWidth")
