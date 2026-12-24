"""Headless coverage of ToolDock quick runs, input examples and operator views."""

import re

import test_browser as browser
from test_browser import action, close, completed

from layerflow.automation import JobSpec, ScheduleSpec
from layerflow.builtin_tools import EXAMPLES
from layerflow.platform import Platform

pytestmark = browser.pytestmark
url = browser.url
dock_page = browser.page


def test_quick_run_and_example_overwrite_guard(dock_page):
    from playwright.sync_api import expect

    page = dock_page
    page.locator('#quick-tiles [data-tool="text_stats"]').click()
    expect(page.locator("#job-tool")).to_have_value("text_stats")
    text = page.locator('#tool-arguments [name="text"]')
    keyword = page.locator('#tool-arguments [name="keyword"]')
    flag = page.locator('#tool-arguments [name="ignore_case"]')
    example = EXAMPLES["text_stats"]
    action(page, "tool-example").click()
    expect(text).to_have_value(example["text"])
    expect(keyword).to_have_value(example["keyword"])
    expect(flag).to_be_checked()

    text.fill("私のメモ\n要確認")
    keyword.fill("確認")
    flag.uncheck()
    action(page, "tool-example").click()
    expect(page.locator("#confirm-example")).to_be_visible()
    action(page, "cancel-example").click()
    expect(text).to_have_value("私のメモ\n要確認")
    expect(keyword).to_have_value("確認")
    expect(flag).not_to_be_checked()

    action(page, "tool-example").click()
    action(page, "apply-example").click()
    expect(page.locator("#confirm-example")).to_be_hidden()
    expect(text).to_have_value(example["text"])
    expect(keyword).to_have_value(example["keyword"])
    expect(flag).to_be_checked()
    action(page, "preview-tool").click()
    action(page, "confirm-tool").click()
    completed(page)
    matches = example["text"].count(example["keyword"])
    expect(page.locator("#modal")).to_contain_text(re.compile(rf'"keyword_matches"\s*:\s*{matches}\b'))


def test_new_job_groups_and_layerflow_fields(dock_page, register):
    from playwright.sync_api import expect

    register(
        'from layerflow import tool\n@tool(name="部署名")\ndef department(name: str):\n    return name\n',
        key="department",
    )
    page = dock_page
    page.locator("#sidebar nav a[href='#jobs']").click()
    page.locator('#main[data-page="jobs"] .heading [data-action="new-job"]').click()
    selector = page.locator("#job-tool")
    expect(selector).to_have_value("department")
    expect(page.locator('#tool-arguments [name="name"]')).to_be_visible()
    expect(page.locator('#tool-arguments [data-action="tool-example"]')).to_have_count(0)
    expect(
        selector.locator('optgroup[label="LayerFlow"] option[value="layerflow.convert"]')
    ).to_have_count(1)
    selector.select_option("csv_summary")
    action(page, "tool-example").click()
    expect(page.locator('#tool-arguments [name="csv_text"]')).to_have_value(
        EXAMPLES["csv_summary"]["csv_text"]
    )

    # The platform snapshot has no document inventory, but relative folders are still editable.
    selector.select_option("normalize_text")
    folder = page.locator('#tool-arguments [name="folder"]')
    folder.fill("営業部/資料")
    page.locator("#job-name").fill("部署別の資料整理")
    action(page, "save-job").click()
    expect(page.locator("#jobs-rows")).to_contain_text("部署別の資料整理")
    action(page, "edit-job").click()
    expect(folder).to_have_value("営業部/資料")


def test_job_filters_recent_run_and_schedule_states(dock_page, engine):
    from playwright.sync_api import expect

    # Editing the saved search pauses its schedule and supplies a real attention state.
    platform = Platform(engine)
    report = platform.save_job(
        JobSpec(name="週報集計", tool_id="text_stats", arguments={"text": "週報"})
    )
    search = JobSpec(name="契約検索", tool_id="layerflow.search", arguments={"query": "契約"})
    document_job = platform.save_job(search)
    for job in [report, document_job]:
        platform.save_schedule(ScheduleSpec(job_id=job["id"], frequency="interval", interval_minutes=90))
    platform.save_job(search.model_copy(update={"arguments": {"query": "更新"}}), document_job["id"])

    page = dock_page
    page.locator("#sidebar nav a[href='#jobs']").click()
    rows = page.locator("#jobs-rows article:visible")
    query = page.locator("#jobs-query")
    filters = page.locator("#jobs-filter")
    expect(rows).to_have_count(2)
    filters.select_option("LayerFlow")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("契約検索")
    query.fill("週報")
    expect(page.locator("#jobs-missing")).to_be_visible()
    action(page, "clear-jobs").click()
    expect(rows).to_have_count(2)
    filters.select_option("テキスト")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("週報集計")
    expect(rows).to_contain_text("90 分ごと")
    rows.locator('[data-action="run-job"]').click()
    action(page, "confirm-tool").click()
    completed(page)
    close(page)
    report_row = rows.filter(has_text="週報集計")
    last = report_row.locator('[data-action="show-run"]')
    expect(last).to_contain_text("成功")
    last.click()
    completed(page)
    close(page)

    report_row.locator('[data-action="job-schedules"]').click()
    expect(query).to_have_attribute("data-page", "schedules")
    expect(query).to_have_value("週報集計")
    expect(rows).to_have_count(1)
    query.clear()
    expect(rows).to_have_count(2)
    filters.select_option("attention")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("契約検索")
    expect(rows.locator(".notice")).to_be_visible()
    filters.select_option("enabled")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("週報集計")
    rows.locator('[data-action="toggle-schedule"]').click()
    expect(rows).to_have_count(0)
    filters.select_option("paused")
    expect(rows).to_have_count(2)
    expect(page.locator("#jobs-count")).to_have_text("2")
    page.set_viewport_size({"width": 390, "height": 840})
    switch = report_row.locator('[data-action="toggle-schedule"]')
    switch.scroll_into_view_if_needed()
    expect(switch).to_be_in_viewport()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_keyboard_search_and_saved_quick_tools(dock_page):
    from playwright.sync_api import expect

    page = dock_page
    page.keyboard.press("Control+k")
    search = page.locator("#launch-input")
    search.fill("unique_lines")
    search.press("Enter")
    expect(page.locator("#job-tool")).to_have_value("unique_lines")
    close(page)

    action(page, "choose-pins").click()
    page.locator('#pin-items input[value="text_stats"]').uncheck()
    page.locator('#pin-items input[value="unique_lines"]').check()
    action(page, "save-pins").click()
    tile = page.locator('#quick-tiles [data-tool="unique_lines"]')
    expect(tile).to_be_visible()
    page.reload()
    expect(tile).to_be_visible()
    expect(page.locator('#quick-tiles [data-tool="text_stats"]')).to_have_count(0)


def test_ai_document_access_is_opt_in(dock_page):
    from playwright.sync_api import expect

    page = dock_page
    page.locator("#sidebar nav a[href='#ai']").click()
    config = page.locator("#config-code")
    expect(config).to_contain_text("--no-layerflow")
    expect(config).to_contain_text("--allow-tools")
    expect(config).not_to_contain_text("--allow-run")
    expect(page.locator("#ai-doc-list")).to_be_hidden()

    action(page, "ai-docs").click()
    expect(page.locator("#ai-doc-list")).to_be_visible()
    expect(config).not_to_contain_text("--no-layerflow")
    action(page, "ai-schedule").click()
    expect(config).to_contain_text("--allow-schedule")
    expect(page.locator("#allow-tool")).to_be_visible()

    action(page, "ai-docs").click()
    expect(config).to_contain_text("--no-layerflow")
    expect(config).not_to_contain_text("--allow-schedule")
    expect(config).not_to_contain_text("--allow-run")
    action(page, "ai-tools").click()
    expect(action(page, "ai-permission")).to_be_disabled()
    expect(action(page, "ai-schedule")).to_be_disabled()
    expect(action(page, "copy-code")).to_be_disabled()
