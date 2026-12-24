"""Tool arguments, reusable jobs and scheduled execution in a fresh local workspace."""

import re

import test_browser as browser
from test_browser import action, close, completed

pytestmark = browser.pytestmark
url = browser.url
job_page = browser.page


def test_job_and_schedule_flow(job_page):
    from playwright.sync_api import expect

    page = job_page
    text = "共有フォルダ <重要>\nTODO と todo"
    job_name = "週報の TODO 集計"
    page.locator("#sidebar nav a[href='#scripts']").click()
    action(page, "invoke-tool", '[data-tool="text_stats"]').click()
    arguments = page.locator("#tool-arguments")
    arguments.locator('[name="text"]').fill(text)
    arguments.locator('[name="keyword"]').fill("TODO")
    expect(arguments.locator('[name="ignore_case"]')).to_be_checked()
    action(page, "preview-tool").click()
    expect(page.locator(".job-inputs")).to_contain_text("<重要>")
    action(page, "save-as-job").click()
    expect(arguments.locator('[name="text"]')).to_have_value(text)
    page.locator("#job-name").fill(job_name)
    action(page, "save-job").click()
    expect(page.locator("#jobs-rows")).to_contain_text(job_name)

    # The saved job keeps its arguments across a reload. Preview precedes execution.
    page.reload()
    action(page, "run-job").click()
    expect(page.locator(".job-inputs")).to_contain_text("TODO")
    action(page, "confirm-tool").click()
    completed(page)
    expect(page.locator("#modal")).to_contain_text(re.compile(r'"keyword_matches"\s*:\s*2'))
    close(page)

    action(page, "new-schedule").click()
    form = page.locator("#schedule-form")
    form.locator('[name="frequency"]').select_option("weekly")
    form.locator('[name="weekdays"][value="0"]').uncheck()
    expect(action(page, "save-schedule")).to_be_disabled()
    form.locator('[name="weekdays"][value="2"]').check()
    form.locator('[name="time"]').fill("11:45")
    form.locator('[name="timezone"]').select_option("UTC")
    expect(page.locator("#schedule-preview")).to_contain_text("UTC")
    expect(page.locator(".schedule-dates span")).to_have_count(3)
    expect(page.locator(".schedule-dates span").first).to_contain_text("11:45")
    action(page, "save-schedule").click()
    row = page.locator(".schedule-row")
    expect(row).to_contain_text("毎週水曜 11:45")
    expect(row).to_contain_text("UTC")

    action(page, "edit-schedule").click()
    form.locator('[name="frequency"]').select_option("interval")
    form.locator('[name="interval_minutes"]').fill("90")
    action(page, "save-schedule").click()
    expect(row).to_contain_text("90 分ごと")
    for enabled in ("false", "true"):
        action(page, "toggle-schedule").click()
        expect(action(page, "toggle-schedule")).to_have_attribute("aria-checked", enabled)
    action(page, "delete-schedule").click()
    action(page, "confirm").click()
    expect(row).to_have_count(0)

    page.locator("#sidebar nav a[href='#jobs']").click()
    action(page, "edit-job").click()
    page.locator("#job-name").fill(job_name + " 改訂版")
    action(page, "save-job").click()
    expect(page.locator("#jobs-rows")).to_contain_text("改訂版")
    action(page, "delete-job").click()
    action(page, "confirm").click()
    expect(page.locator("#jobs-rows")).to_have_count(0)

    # Completed output remains accessible after deleting the job and its schedule.
    page.locator("#sidebar nav a[href='#history']").click()
    expect(page.locator("#history-list")).to_contain_text(job_name)
    action(page, "show-run").click()
    completed(page)
    expect(page.locator("#modal")).to_contain_text("keyword_matches")


def test_custom_tool_inputs(register, job_page):
    from playwright.sync_api import expect

    register(
        """from typing import Literal
from layerflow import tool

@tool(name="経費集計")
def expenses(rows: list[int], factor: float = 1.0, mode: Literal["sum", "max"] = "sum",
             adjustments: dict[str, int] | None = None):
    base = sum(rows) if mode == "sum" else max(rows)
    return {"total": base * factor + sum((adjustments or {}).values())}
""",
        key="expenses",
    )
    page = job_page
    page.locator("#sidebar nav a[href='#scripts']").click()
    action(page, "invoke-tool", '[data-tool="expenses"]').click()
    args = page.locator("#tool-arguments")
    expect(args.locator('[name="adjustments"]')).to_be_disabled()
    args.locator('[name="rows"]').fill("[1,")
    action(page, "preview-tool").click()
    expect(page.locator("#modal .feedback")).to_contain_text("JSON")
    args.locator('[name="rows"]').fill("[100, 200]")
    args.locator('[name="factor"]').fill("1.5")
    args.locator('[name="mode"]').select_option("max")
    args.locator("[data-null]").uncheck()
    args.locator('[name="adjustments"]').fill('{"割引": -50}')
    action(page, "preview-tool").click()
    expect(page.locator(".job-inputs")).to_contain_text("割引")
    action(page, "confirm-tool").click()
    completed(page)
    expect(page.locator("#modal")).to_contain_text(re.compile(r'"total"\s*:\s*250'))


def test_rule_as_job_and_mcp_settings(job_page, source):
    from playwright.sync_api import expect

    page = job_page
    original = source()
    page.locator('#sidebar nav a[href="#layerflow"]').click()
    page.locator('#layer-nav a[href="#rules"]').click()
    action(page, "rule-menu", '[data-id="texts"]').click()
    page.locator('#menu [data-action="new-job"]').click()
    expect(page.locator("#job-tool")).to_have_value("layerflow.convert")
    expect(page.locator('#tool-arguments [name="rule_id"]')).to_have_value("texts")
    page.locator("#job-name").fill("文字コードの変換")
    action(page, "save-job").click()
    action(page, "run-job").click()
    expect(page.locator("#modal")).to_contain_text(original.name)
    action(page, "confirm-tool").click()
    completed(page)
    expect(page.locator("#modal")).to_contain_text(original.name)
    close(page)
    page.locator('#sidebar nav a[href="#ai"]').click()
    action(page, "ai-schedule").click()
    for flag in ["--allow-tools", "--allow-run", "--allow-schedule"]:
        expect(page.locator("#config-code")).to_contain_text(flag)
    action(page, "ai-permission").click()
    expect(page.locator("#config-code")).not_to_contain_text("--allow-schedule")
    expect(page.locator("#config-code")).to_contain_text("--allow-tools")
