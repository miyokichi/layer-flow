"""Opt-in browser tests for registering and switching document roots without retyping paths."""

from pathlib import Path

import test_browser as browser
from test_browser import action, close, completed

from layerflow.engine import Session
from layerflow.locations import Folders
from layerflow.models import FolderPreset
from layerflow.paths import Workspace

pytestmark = browser.pytestmark
url = browser.url
page = browser.page


def open_form(view, kind, name, source=None, dest=None):
    from playwright.sync_api import expect

    view.locator(".add-preset").click()
    view.locator("#preset-kind").select_option(kind)
    view.locator("#preset-name").fill(name)
    if kind != "silver":
        if source:
            view.locator("#bronze-path").fill(str(source))
            expect(view.locator("#bronze-read-only")).to_be_checked()
    else:
        expect(view.locator("#bronze-path")).to_have_count(0)
    if kind != "bronze":
        if dest:
            view.locator("#silver-path").fill(str(dest))
    else:
        expect(view.locator("#silver-path")).to_have_count(0)


def save_form(view, name):
    from playwright.sync_api import expect

    action(view, "save-preset").click()
    expect(view.locator("#preset-fields")).to_have_count(0)
    expect(view.locator("#preset-rows")).to_contain_text(name)


def test_register_multiple_pairs_and_switch_without_losing_data(page, engine, tmp_path):
    from playwright.sync_api import expect

    root = engine.ws
    session = Session(engine)
    page.goto(page.url + "#settings")
    open_form(page, "pair", "本社")
    save_form(page, "本社")
    expect(page.locator(".folder-switcher")).to_contain_text("本社")
    other = tmp_path / "他部門"
    other.mkdir()
    (other / "議事録.txt").write_text("新しいセット", encoding="utf-8")
    new = tmp_path / "集計結果"
    open_form(page, "pair", "営業グループ", other, new)
    save_form(page, "営業グループ")
    assert not new.exists()
    assert Workspace.open(root.home) == root
    page.reload()
    expect(page.locator("#preset-rows .preset-row")).to_have_count(2)
    expect(page.locator("#bronze-path")).to_have_value(str(root.bronze))
    page.locator("#layer-nav a[href='#files']").click()
    action(page, "show-folder-sets").click()
    page.get_by_role("button", name="営業グループに切り替え", exact=True).click()
    expect(page.locator(".review-body")).to_contain_text(str(other))
    expect(page.locator(".review-body")).to_contain_text(str(new))
    close(page)
    assert not new.exists() and session.current().ws == root
    action(page, "show-folder-sets").click()
    page.get_by_role("button", name="営業グループに切り替え", exact=True).click()
    action(page, "apply-locations").click()
    expect(page.locator(".folder-switcher")).to_contain_text("営業グループ")
    expect(page.locator("#file-list")).to_contain_text("議事録.txt")
    expect(page.locator(".path-bar")).to_contain_text("読み取り専用")
    page.locator(".choose-file").check()
    action(page, "selected-run").click()
    action(page, "confirm-run").click()
    completed(page)
    close(page)
    result = new / "テキスト/議事録.txt/text.txt"
    assert result.read_text(encoding="utf-8") == "新しいセット"
    page.locator("#layer-nav a[href='#settings']").click()
    page.locator("#preset-rows").get_by_role("button", name="本社に切り替え").click()
    action(page, "apply-locations").click()
    expect(page.locator(".folder-switcher")).to_contain_text("本社")
    assert session.current().ws.bronze == root.bronze
    assert not session.current().db.history()
    assert result.exists()


def test_individual_saved_folders_edit_remove_and_reuse(page, engine, tmp_path):
    from playwright.sync_api import expect

    src = tmp_path / "支店 & 営業"
    src.mkdir()
    out = tmp_path / "提出用"
    out.mkdir()
    page.goto(page.url + "#settings")
    open_form(page, "bronze", "支店", src)
    save_form(page, "支店")
    open_form(page, "silver", "提出用", dest=out)
    save_form(page, "提出用")
    page.locator("#bronze-choices").select_option(label="支店")
    page.locator("#silver-choices").select_option(label="提出用")
    checked = page.locator("#bronze-read-only")
    expect(checked).to_be_checked()
    expect(page.locator("#bronze-path")).to_have_value(str(src))
    expect(page.locator("#silver-path")).to_have_value(str(out))
    # Reuse the two individual choices while building a new pair.
    open_form(page, "pair", "支店 <営業>")
    save_form(page, "支店 <営業>")
    assert Workspace.open(engine.ws.home) == engine.ws
    expect(page.locator("#bronze-path")).to_have_value(str(src))
    action(page, "save-locations").click()
    action(page, "apply-locations").click()
    expect(page.locator(".folder-switcher")).to_contain_text("支店 <営業>")
    page.locator('#preset-rows [data-action="edit-preset"]').first.click()
    page.locator("#preset-name").fill("支店の定例作業")
    save_form(page, "支店の定例作業")
    expect(page.locator(".folder-switcher")).to_contain_text("支店の定例作業")
    ws = Workspace.open(engine.ws.home)
    assert ws.bronze == src and ws.silver == out and ws.bronze_read_only
    page.locator('#preset-rows [data-action="delete-preset"]').first.click()
    expect(page.locator("#modal")).to_contain_text("そのまま残ります")
    action(page, "confirm").click()
    expect(page.locator("#preset-rows")).not_to_contain_text("支店の定例作業")
    expect(page.locator(".folder-switcher")).to_contain_text("個別指定")
    assert Workspace.open(engine.ws.home) == ws
    assert src.is_dir() and out.is_dir()
    action(page, "default-locations").click()
    action(page, "preset-tab", '[data-kind="bronze"]').click()
    action(page, "select-folder").click()
    expect(page.locator("#bronze-path")).to_have_value(str(src))
    expect(page.locator("#silver-path")).to_have_value(str(engine.ws.silver))


def test_mobile_registration_picker_search_and_failed_switch(page, engine, tmp_path):
    from playwright.sync_api import expect

    ws = engine.ws
    book = Folders(ws, engine.db, limited=False)
    for n in range(6):
        path = tmp_path / f"参考資料 {n}"
        path.mkdir()
        book.save_preset(
            FolderPreset(
                kind="pair", name="長い登録名" * 12 + str(n), bronze=str(path), silver=str(ws.silver)
            )
        )
    page.set_viewport_size({"width": 360, "height": 810})
    page.goto(page.url + "#settings")
    page.locator("#preset-query").fill("参考資料 5")
    expect(page.locator("#preset-rows .preset-row")).to_have_count(1)
    (tmp_path / "参考資料 5").rename(tmp_path / "一時退避")
    action(page, "switch-preset").click()
    expect(page.locator("#toasts")).to_contain_text("見つかりません")
    assert Workspace.open(ws.home) == ws
    open_form(page, "bronze", "保管先")
    action(page, "browse-location", '[data-layer="bronze"]').click()
    page.locator("#picker-path").fill(str(tmp_path / "参考資料 3"))
    action(page, "picker-go").click()
    action(page, "choose-location").click()
    expect(page.locator("#preset-name")).to_have_value("保管先")
    expect(page.locator("#bronze-path")).to_have_value(str(tmp_path / "参考資料 3"))
    save_form(page, "保管先")
    open_form(page, "bronze", "保管先")
    action(page, "save-preset").click()
    expect(page.locator("#location-message")).to_contain_text("すでに登録")
    page.locator("#preset-fields").get_by_role("button", name="キャンセル").click()
    action(page, "show-folder-sets").click()
    page.locator("#switch-query").fill("参考資料 3")
    expect(page.locator("#switch-rows .preset-row")).to_have_count(1)
    page.locator('#switch-rows [data-action="switch-preset"]').click()
    expect(page.locator(".review-body")).to_contain_text(str(tmp_path / "参考資料 3"))
    action(page, "apply-locations").click()
    expect(page.locator(".folder-switcher")).to_contain_text("登録名3")
    assert Path(Workspace.open(ws.home).bronze) == tmp_path / "参考資料 3"
    for width in [320, 360, 390, 740, 768, 960, 961, 1024, 1168, 1280]:
        page.set_viewport_size({"width": width, "height": 810})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), width
        for selector in ["#locations", "#preset-library", ".module-bar"]:
            assert page.locator(selector).evaluate("e=>e.scrollWidth<=e.clientWidth+1"), (
                selector,
                width,
            )
