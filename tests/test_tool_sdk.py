"""Contract tests for static discovery, validation and the short-lived worker."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Annotated, Literal, Optional

import pytest

from layerflow import tool
from layerflow.builtin_tools import csv_summary
from layerflow.paths import Problem
from layerflow.registry import Script, Tool, builtin_scripts, definitions, discover
from layerflow.tool_schema import MAX_ARGUMENTS, MAX_RESULT

ROOT = Path(__file__).resolve().parents[1]


def run_worker(tmp_path, info: Tool, arguments: dict, *, fails=False):
    request = tmp_path / "request.json"
    payload = {
        "kind": "function",
        "id": info.id,
        "function": info.function,
        "checksum": info.checksum,
        "plugin": str(tmp_path / info.filename) if info.filename else "",
        "arguments": arguments,
    }
    request.write_text(json.dumps(payload), encoding="utf-8")
    process = subprocess.run(
        [sys.executable, "-I", "-B", str(ROOT / "layerflow" / "worker.py"), str(request)],
        check=False,
        cwd=tmp_path,
        capture_output=True,
        timeout=15,
    )
    result = tmp_path / "result.json"
    error = tmp_path / "error.txt"
    if fails:
        assert process.returncode == 1 and not result.exists(), process.stderr
        return error.read_text(encoding="utf-8")
    assert process.returncode == 0, (
        error.read_text(encoding="utf-8") if error.exists() else process.stderr
    )
    return json.loads(result.read_text(encoding="utf-8"))


def test_discovery_approves_common_checksum_without_import(tmp_path):
    marker = tmp_path / "imported"
    plugin = tmp_path / "both.py"
    plugin.write_text(
        f"""from pathlib import Path
import layerflow
Path({str(marker)!r}).touch()

@layerflow.converter(name="文書", extensions=["txt"], output="md")
def convert(source, output_dir):
    pass

@layerflow.tool(name="確認", category="事務", id="check_records", version="2", timeout=60)
def check(*, rows: list[dict[str, int]], limit: int = 5):
    return len(rows) < limit
""",
        encoding="utf-8",
    )
    scripts, errors = discover(tmp_path, {})
    assert not errors and not marker.exists()
    converter, info = scripts["convert"], scripts["check_records"]
    assert isinstance(converter, Script) and isinstance(info, Tool)
    assert converter.checksum == info.checksum
    assert not info.registered and not converter.registered
    assert not info.allow_ai and info.schedulable
    public = info.public()
    assert not public["builtin"] and public["kind"] == "function"
    assert public["revision"] == f"2:{info.checksum}"
    assert public["category"] == "事務" and public["timeout"] == 60
    assert public["input_schema"]["required"] == ["rows"]
    assert info.validate({"rows": [{"id": 123}]}) == {"rows": [{"id": 123}], "limit": 5}
    with pytest.raises(Problem, match=r"rows\[0\]"):
        info.validate({"rows": [{"id": False}]})

    approved = {info.id: info.checksum}
    assert discover(tmp_path, approved)[0][info.id].registered
    with plugin.open("a", encoding="utf-8") as stream:
        stream.write("# edited\n")
    assert not discover(tmp_path, approved)[0][info.id].registered
    assert "再登録" in run_worker(tmp_path, info, {"rows": []}, fails=True)
    assert not marker.exists()


def test_ids_are_unique_across_tool_and_converter(tmp_path):
    (tmp_path / "tools.py").write_text(
        '@tool(name="A")\ndef same(): pass\n@tool(name="B")\ndef text_stats(): pass\n',
        encoding="utf-8",
    )
    (tmp_path / "files.py").write_text(
        '@converter(name="C", extensions=["txt"], output="md")\ndef same(a, b): pass',
        encoding="utf-8",
    )
    scripts, errors = discover(tmp_path, {})
    assert len(errors) == 2 and "same" not in scripts
    assert scripts["text_stats"].public()["builtin"]


def test_decorator_input_schema_and_defaults():
    @tool(name="確認", allow_ai=True, schedulable=False)
    def choose(
        key: Annotated[str, "対象キー"],
        *,
        data: Optional[list[float]] = None,  # noqa: UP045 - exercise typing.Optional
        mode: Literal["sum", "max"] = "sum",
        options: dict[str, bool] = {},  # noqa: B006 - verify per-call default isolation
    ):
        return key

    info = choose.__layerflow__
    assert info.allow_ai and not info.schedulable
    assert info.input_schema["properties"]["key"] == {"type": "string", "description": "対象キー"}
    assert info.input_schema["properties"]["mode"]["enum"] == ["sum", "max"]
    args = info.validate({"key": "a"})
    assert args == {"key": "a", "data": None, "mode": "sum", "options": {}}
    args["options"]["anything"] = True
    assert info.validate({"key": "b"})["options"] == {}
    assert info.validate({"key": "c", "data": [2, 3.5]})["data"] == [2.0, 3.5]
    for bad in (
        [],
        {},
        {"unexpected": 1},
        {"key": 1},
        {"key": "a", "mode": "min"},
        {"key": "a", "options": {"abc": 1}},
        {"key": "a", "data": [True]},
        {"key": "a", "data": [float("inf")]},
        {"key": "a" * MAX_ARGUMENTS},
    ):
        with pytest.raises(Problem):
            info.validate(bad)


@pytest.mark.parametrize(
    "source",
    [
        '@tool(name="a", allow_ai="false")\ndef bad(): pass',
        '@tool(name="a", timeout=True)\ndef bad(): pass',
        '@tool(name="a")\nasync def bad(): pass',
        '@tool(name="a")\ndef bad(): yield 1',
        '@tool(name="a")\n@tool(name="b")\ndef bad(): pass',
        '@tool(name="a")\ndef bad(): pass\ndef bad(): pass',
        '@tool(name="a")\ndef bad(*values: str): pass',
        '@tool(name="a")\ndef bad(**values: str): pass',
        '@tool(name="a")\ndef bad(v: str, /): pass',
        '@tool(name="a")\ndef bad(v): pass',
        '@tool(name="a")\ndef bad(v: int=False): pass',
        '@tool(name="a")\ndef bad(v: dict[int, str]): pass',
        '@tool(name="a")\ndef bad(v: str=execute()): pass',
        '@tool(name="a")\ndef bad(v: execute()): pass',
        "@tool(name=execute())\ndef bad(): pass",
    ],
)
def test_discovery_rejects_unsafe_or_invalid_signatures(tmp_path, source):
    (tmp_path / "bad.py").write_text(source, encoding="utf-8")
    scripts, errors = discover(tmp_path, {})
    assert "bad" not in scripts and len(errors) == 1


def test_worker_builtin(tmp_path):
    info = builtin_scripts()["text_stats"]
    assert info.allow_ai and info.schedulable
    assert run_worker(tmp_path, info, {"text": "AI ai\n日本語", "keyword": "ai"}) == {
        "characters": 9,
        "non_whitespace": 7,
        "lines": 2,
        "keyword_matches": 2,
    }


def test_worker_plugin(tmp_path):
    plugin = tmp_path / "sales_summary.py"
    plugin.write_bytes((ROOT / "examples" / plugin.name).read_bytes())
    (info,) = definitions(plugin)
    assert run_worker(tmp_path, info, {"amounts": [2000, 3000]}) == {
        "count": 2,
        "subtotal": 5000.0,
        "total_with_tax": 5500.0,
    }


@pytest.mark.parametrize("output", [f'"a" * {MAX_RESULT + 1}', "float('nan')", "{1: 2}", "(1, 2)"])
def test_worker_rejects_invalid_output(tmp_path, output):
    plugin = tmp_path / "bad.py"
    plugin.write_text(
        f'from layerflow import tool\n@tool(name="a")\ndef bad(): return {output}',
        encoding="utf-8",
    )
    (info,) = definitions(plugin)
    assert "実行結果" in run_worker(tmp_path, info, {}, fails=True)


def test_csv_summary():
    assert csv_summary('\ufeff商品;単価\n"特別\n商品";4\nB;\nC;8', "単価", ";") == {
        "rows": 3,
        "columns": 2,
        "column": "単価",
        "count": 2,
        "sum": 12.0,
        "average": 6.0,
        "min": 4.0,
        "max": 8.0,
    }
    for invalid in ("", "a,a\n1,2", "a\nx", "a\nNaN", "a\n1,2", 'a\n"1'):
        with pytest.raises(Problem):
            csv_summary(invalid, "a")
