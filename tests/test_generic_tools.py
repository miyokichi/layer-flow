"""General tools work without documents. Only explicitly synthetic demos are seeded."""

import csv
import io
from datetime import date, datetime, timedelta, timezone

import pytest

from layerflow.automation import JobSpec, ScheduleSpec
from layerflow.builtin_tools import EXAMPLES, TOOLS, csv_columns, date_offset, format_json, unique_lines
from layerflow.demo import DEMO_RULES, load_demo, sample_jobs
from layerflow.paths import Problem
from layerflow.platform import Platform


def test_examples_run_via_the_platform_without_documents(engine):
    gui = Platform(engine, include_documents=False)
    ai = Platform(engine, "mcp", include_documents=False)
    assert set(EXAMPLES) == {func.__layerflow__.id for func in TOOLS}
    assert {info["id"] for info in ai.tools()} == set(EXAMPLES)
    for info in gui.tools():
        name = info["id"]
        assert info["allow_ai"] and info["schedulable"]
        assert info["example"] == EXAMPLES[name]
        call = ai.resolve(name, info["example"], recurring=True)
        run = engine.db.run(ai.run(name, call.arguments, background=False))
        assert run["status"] == "success" and run["result"]


def test_json_format_preserves_values_and_offers_compact_output():
    text = '\ufeff{"b": [1.5, true, null], "a":"東京"}'
    assert format_json(text, indent=0, sort_keys=True) == '{"a":"東京","b":[1.5,true,null]}'
    assert format_json('{"x":1}', indent=4) == '{\n    "x": 1\n}'
    with pytest.raises(Problem, match="2 行"):
        format_json('{"x":\n}')
    with pytest.raises(Problem, match="上限"):
        format_json("[[" + ",".join(["0"] * 30000) + "]]", indent=4)


@pytest.mark.parametrize(
    "invalid",
    [
        '{"name":"a", "name":"b"}',
        "[NaN]",
        "1e999",
        "1e-9999999999999999999999",
        "1.00000000000000000001",
        "[" * 35 + "0" + "]" * 35,
        r'"\ud800"',
    ],
)
def test_json_format_rejects_ambiguous_or_unsafe_input(invalid):
    with pytest.raises(Problem):
        format_json(invalid)


def test_unique_lines_preserves_first_spelling_and_order():
    source = "  Beta\r\nalpha\r\n　Beta　\r\n\r\nALPHA\r\nalpha"
    assert unique_lines(source) == "Beta\nalpha\nALPHA"
    assert unique_lines(source, ignore_case=True, skip_empty=False) == "Beta\nalpha\n"
    assert unique_lines(" a\na\n a", trim=False) == " a\na"
    assert unique_lines("\n　\n") == ""


def test_date_offset_uses_japan_time_and_handles_calendar_boundaries():
    jst = timezone(timedelta(hours=9))
    before = datetime.now(jst).date()
    today = date.fromisoformat(date_offset(0)["date"])
    assert before <= today <= datetime.now(jst).date()
    assert date_offset(1, "2024-02-28")["date"] == "2024-02-29"
    assert date_offset(1, "2024-03-01", True)["date"] == "2024-03-04"
    assert date_offset(-1, "2024-03-04", True)["date"] == "2024-03-01"
    assert date_offset(-1, "2024-03-03", True)["weekday"] == "金曜日"
    assert date_offset(0, "2024-03-03", True)["date"] == "2024-03-03"
    for days, start in [(1, "2023-02-29"), (1, "20240210"), (1, "9999-12-31"), (-36501, "")]:
        with pytest.raises(Problem):
            date_offset(days, start)


def test_csv_columns_reorders_quoted_data_and_protects_spreadsheet_users():
    text = '\ufeff数量;場所;備考\n-2;東京;"A;B"\n+5;大阪;"1\n2"\n1;大阪;=A1+1'
    output = csv_columns(text, ["備考", "数量"], delimiter=";")
    assert list(csv.reader(io.StringIO(output), delimiter=";")) == [
        ["備考", "数量"],
        ["A;B", "-2"],
        ["1\n2", "+5"],
        ["'=A1+1", "1"],
    ]
    for columns in ([], ["数量", " 数量"], ["不明"], [""]):
        with pytest.raises(Problem):
            csv_columns(text, columns, delimiter=";")
    for broken in ("", "a,a\n1,2", "a,b\n1", 'a\n"1'):
        with pytest.raises(Problem):
            csv_columns(broken, ["a"])


def _old_demo(engine):
    for key, rule in DEMO_RULES.items():
        engine.db.save_rule(rule, key)
    (engine.ws.state / "demo").write_bytes(b"synthetic")
    (engine.ws.state / "sample-jobs").write_bytes(b"synthetic")


def test_old_demo_upgrades_once_and_preserves_existing_jobs(engine):
    _old_demo(engine)
    old = Platform(engine, "demo")
    convert = old.save_job(
        JobSpec(name="月次売上の更新", tool_id="layerflow.convert", arguments={"rule_id": "sheets"})
    )
    old.save_schedule(ScheduleSpec(job_id=convert["id"], frequency="monthly", enabled=False))
    old.save_job(
        JobSpec(
            name="出張精算の関連資料を抽出", tool_id="layerflow.search", arguments={"query": "出張精算"}
        )
    )
    budget = old.save_job(
        JobSpec(name="部門別予算の合計", tool_id="csv_summary", arguments=EXAMPLES["csv_summary"])
    )
    load_demo(engine)
    load_demo(engine)
    assert old.job(budget["id"]) == budget
    assert len(old.jobs()) == 5
    assert [row["enabled"] for row in old.schedules()] == [False, False]
    history = engine.db.history()
    assert [row["tool_id"] for row in history] == ["date_offset", "unique_lines", "csv_summary"]
    assert all(row["status"] == "success" and row["origin"] == "demo" for row in history)


def test_upgrade_never_runs_an_edited_or_replaced_job(engine):
    _old_demo(engine)
    platform = Platform(engine)
    custom = platform.save_job(
        JobSpec(name="案内先の重複を整理", tool_id="text_stats", arguments={"text": "個別の設定"})
    )
    sample_jobs(engine)
    assert platform.job(custom["id"]) == custom
    assert [row["tool_id"] for row in engine.db.history()] == ["date_offset"]


def test_existing_workspace_is_not_seeded(engine):
    platform = Platform(engine)
    job = platform.save_job(JobSpec(name="日付", tool_id="date_offset", arguments={"days": 1}))
    with pytest.raises(Problem, match="専用フォルダ"):
        load_demo(engine)
    sample_jobs(engine)
    assert platform.job(job["id"]) == job
    assert not platform.schedules() and not engine.db.history()
    assert not (engine.ws.state / "demo").exists()
    assert not list(engine.ws.bronze.iterdir())


def test_plugin_workspace_and_unknown_marker_are_not_treated_as_demos(engine):
    (engine.ws.plugins / "sample.py").write_text("# existing plugin", encoding="utf-8")
    with pytest.raises(Problem, match="専用フォルダ"):
        load_demo(engine)
    (engine.ws.state / "demo").write_bytes(b"unknown")
    with pytest.raises(Problem, match="専用"):
        load_demo(engine)
    assert not Platform(engine).jobs()
    assert not list(engine.ws.bronze.iterdir())
