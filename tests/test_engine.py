import io
import os

import pytest
from pydantic import ValidationError

from layerflow.catalog import Catalog
from layerflow.engine import Engine, Watcher
from layerflow.models import Rule, Selection
from layerflow.paths import Problem, Workspace, digest, relative
from layerflow.store import encode


def run(engine, **kwargs):
    key = engine.submit(Selection(**kwargs), background=False)
    return engine.db.run(key)


def test_folder_glob_extension_and_exclusion(engine, source):
    chosen = "事業部/営業/首都圏/12月_月報.XLSX"
    for path in [
        chosen,
        "事業部/営業/11月_月報.xls",
        "事業部/営業/12月_月報_下書き.xlsx",
        "事業部/営業2/08月_月報.xlsx",
        "事業部/営業/12月_報告.xlsx",
        "事業部/営業/月報.xlsm",
        "事業部/営業/12月_月報.csv",
        "事業部/営業/~$12月_月報.xlsx",
        ".tmp/月報.xlsx",
    ]:
        source(path)
    rule = Rule(
        name="営業月報",
        script_id="excel_to_csv",
        folder="事業部/営業",
        pattern="*月報*",
        exclude="*下書き*",
        extensions=["XLSX"],
        destination="売上/営業",
    )
    key = engine.db.save_rule(rule)
    data = engine.preview(Selection(rule_id=key))
    assert data["total"] == 1
    assert data["items"][0]["source"] == chosen
    assert data["items"][0]["target"] == "売上/営業/" + chosen
    assert engine.preview(Selection(draft=rule))["total"] == 1
    assert not engine.db.history()
    rule.recursive = False
    engine.db.save_rule(rule, key)
    assert engine.preview(Selection(rule_id=key))["total"] == 0
    rule.enabled = False
    engine.db.save_rule(rule, key)
    with pytest.raises(Problem, match="無効"):
        run(engine, rule_id=key)
    engine.db.delete_rule(key)
    assert key not in engine.db.rules()


def test_rule_guardrails(engine):
    with pytest.raises(Problem):
        engine.db.save_rule(Rule(name="abc", script_id="absent"))
    with pytest.raises(Problem):
        engine.db.save_rule(Rule(name="abc", script_id="excel_to_csv", extensions=["txt"]))
    with pytest.raises(Problem):
        engine.db.save_rule(next(iter(engine.db.rules().values())))
    with pytest.raises(ValidationError):
        Rule(name="a", folder="../", script_id="normalize_text")
    with pytest.raises(ValidationError):
        Rule(name=" ", script_id="normalize_text")
    with pytest.raises(ValidationError):
        Selection(files=[])
    with pytest.raises(ValidationError):
        Selection(script_id="normalize_text", rule_id="texts")
    with pytest.raises(Problem):
        engine.submit(Selection(draft=Rule(name="test", script_id="normalize_text")))
    with pytest.raises(Problem):
        run(engine, files=["absent.txt"])
    with pytest.raises(Problem):
        run(engine)


def test_source_preserved_incremental_and_force(engine, source):
    input_file = source()
    info = input_file.stat()
    first = run(engine)
    assert first["success"] == first["total"] == 1
    output = engine.ws.silver / first["items"][0]["files"][0]
    assert output.read_text("utf-8") == "最初の議事録"
    assert input_file.stat().st_mtime_ns == info.st_mtime_ns
    assert run(engine)["skipped"] == 1
    assert run(engine, force=True)["success"] == 1
    input_file.touch()
    assert run(engine)["skipped"] == 1
    # Same size and timestamp, still compare SHA-256 when executing.
    info = input_file.stat()
    input_file.write_text("次回の議事録", encoding="utf-8")
    os.utime(input_file, ns=(info.st_atime_ns, info.st_mtime_ns))
    assert not Catalog(engine).search("最初の議事録")
    with pytest.raises(Problem):
        Catalog(engine).read(first["items"][0]["files"][0])
    assert run(engine)["success"] == 1
    assert output.read_text("utf-8") == "次回の議事録"
    output.unlink()
    assert Catalog(engine).snapshot()["bronze"][0]["status"] == "pending"
    assert run(engine)["success"] == 1
    assert output.is_file()
    assert (engine.ws.bronze / "営業部/打ち合わせ.txt").exists()
    assert Engine(engine.ws).db.history()[0]["success"] == 1


def test_conflicts_and_external_changes_are_protected(engine, source):
    source()
    planned = engine.preview(Selection())
    target = engine.ws.silver / planned["items"][0]["target"]
    target.mkdir(parents=True)
    extra = target / "other.txt"
    extra.write_text("利用者の追記", encoding="utf-8")
    assert run(engine, force=True)["failed"] == 1
    assert extra.read_text("utf-8") == "利用者の追記"
    extra.unlink()
    target.rmdir()
    one = run(engine)
    out = engine.ws.silver / one["items"][0]["files"][0]
    out.write_text("手作業", encoding="utf-8")
    assert run(engine, force=True)["failed"] == 1
    assert out.read_text("utf-8") == "手作業"
    assert not Catalog(engine).search("手作業")


def test_partial_batch_preserves_prior_output(engine, source):
    original = source()
    first = run(engine)
    result = engine.ws.silver / first["items"][0]["files"][0]
    backup = result.read_bytes()
    original.write_bytes(b"\x00\x00\x00x")
    source("整理/正常.txt", "正常です。")
    retry = run(engine)
    assert (retry["status"], retry["failed"], retry["success"]) == ("partial", 1, 1)
    assert result.read_bytes() == backup
    assert not Catalog(engine).search("最初の議事録")
    assert Catalog(engine).search("正常")[0]["source"] == "整理/正常.txt"


@pytest.mark.parametrize(
    "bad",
    [
        "../a",
        "a/../b",
        "/etc/passwd",
        "a\\b",
        ".hidden",
        "a//b",
        "a/.",
        "~$原本",
        "CON.txt",
        "lpt2",
        "a.",
        "a ",
        "C:/work",
        "\x00",
        "a.b/../abc",
        "a:b",
    ],
)
def test_unsafe_names(bad):
    with pytest.raises(Problem):
        relative(bad)


def test_no_overwrite_or_link_escape(engine, tmp_path):
    payload = "議事録".encode()
    engine.ws.add("2026/04/資料.txt", io.BytesIO(payload))
    with pytest.raises(Problem):
        engine.ws.add("2026/04/資料.txt", io.BytesIO(b"changed"))
    assert (engine.ws.bronze / "2026/04/資料.txt").read_bytes() == payload
    try:
        (engine.ws.bronze / "bad").symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(Problem):
        engine.ws.add("bad/test.txt", io.BytesIO(b"changed"))
    assert not (tmp_path / "test.txt").exists()
    (engine.ws.silver / "テキスト").symlink_to(tmp_path, target_is_directory=True)
    assert run(engine)["failed"] == 1
    assert len(engine.ws.inventory()[0]) == 1
    assert not (tmp_path / "2026").exists()


def test_external_folders(tmp_path):
    (tmp_path / "layerflow.toml").write_text(
        "bronze='原本集'\nsilver='出力集'\ntimeout_seconds=20\n", "utf-8"
    )
    ws = Workspace.open(tmp_path)
    assert ws.bronze == tmp_path / "原本集" and ws.timeout == 20
    (tmp_path / "layerflow.toml").write_text("bronze='原本集'\nsilver='原本集/silver'\n", "utf-8")
    with pytest.raises(Problem):
        Workspace.open(tmp_path)


PLUGIN = """from layerflow import converter
@converter(extensions=["txt"], output="TXT", name="登録テスト")
def to_text(source, output_dir):
    source.write_text("copy", encoding="utf-8")
    (output_dir / "result.txt").write_text("test value", encoding="utf-8")
"""


def test_plugin_approval_and_code_change(engine, source, register):
    file = source()
    plugin = engine.ws.plugins / "example.py"
    marker = plugin.parent / "executed"
    code = f"from pathlib import Path\nPath({str(marker)!r}).touch()\n" + PLUGIN
    plugin.write_text(code, encoding="utf-8")
    scripts, issues = engine.db.scripts()
    candidate = scripts["to_text"]
    assert not issues and not candidate.registered and not marker.exists()
    with pytest.raises(Problem):
        run(engine, script_id="to_text")
    register(code)
    assert not marker.exists()
    assert run(engine, script_id="to_text")["success"] == 1
    assert marker.exists() and file.read_text("utf-8") == "最初の議事録"
    assert run(engine, script_id="to_text")["skipped"] == 1
    plugin.write_text(code.replace("test value", "new content"), encoding="utf-8")
    assert not engine.db.scripts()[0]["to_text"].registered
    with pytest.raises(Problem):
        engine.db.approve("to_text", candidate.checksum, True)
    register(plugin.read_text("utf-8"))
    assert run(engine, script_id="to_text")["success"] == 1
    assert Catalog(engine).search("new content")
    engine.db.approve("to_text", digest(plugin), False)
    with pytest.raises(Problem):
        run(engine, script_id="to_text")


def test_invalid_plugins_isolated_and_duplicate_ids_rejected(engine, source):
    source()
    (engine.ws.plugins / "bad.py").write_text("def oops(", encoding="utf-8")
    (engine.ws.plugins / "duplicate.py").write_text(
        PLUGIN.replace("to_text", "normalize_text"), encoding="utf-8"
    )
    (engine.ws.plugins / "one.py").write_text(PLUGIN, encoding="utf-8")
    (engine.ws.plugins / "two.py").write_text(PLUGIN, encoding="utf-8")
    scripts, issues = engine.db.scripts()
    assert len(issues) == 3 and "to_text" not in scripts
    assert run(engine)["success"] == 1


def test_duplicate_outputs_dedup_and_collision(engine, source, register):
    source()
    register(PLUGIN)
    engine.db.save_rule(Rule(name="同じ動作", script_id="normalize_text", destination="テキスト"))
    assert run(engine)["total"] == 1
    engine.db.save_rule(Rule(name="その他", script_id="to_text", destination="テキスト"))
    with pytest.raises(Problem, match="重複"):
        run(engine)


def test_parallel_engine_and_stop(engine, source, register):
    source()
    register(
        PLUGIN.replace('source.write_text("copy", encoding="utf-8")', "import time\n    time.sleep(20)")
    )
    first = engine.submit(Selection(script_id="to_text"))
    second = Engine(engine.ws)
    assert second.db.run(first)["status"] == "running"
    with pytest.raises(Problem, match="実行中"):
        second.submit(Selection())
    second.db.cancel(first)
    engine.thread.join(timeout=5)
    assert not engine.thread.is_alive()
    assert engine.db.run(first)["status"] == "cancelled"
    assert not list(engine.ws.silver.rglob("result.txt"))
    assert run(second)["success"] == 1


def test_watch_settling_no_repeated_failures_and_updates(engine, source):
    watcher = Watcher(engine)
    path = source()
    assert not watcher.scan()
    path.write_text("まだ編集中", encoding="utf-8")
    assert not watcher.scan()
    key = watcher.scan()
    engine.thread.join(5)
    assert engine.db.run(key)["success"] == 1
    assert not watcher.scan()
    path.write_bytes(b"\x00\x00")
    assert not watcher.scan()
    key = watcher.scan()
    engine.thread.join(5)
    assert engine.db.run(key)["failed"] == 1
    assert not watcher.scan() and not watcher.scan()
    path.write_text("有効", encoding="utf-8")
    assert not watcher.scan()
    key = watcher.scan()
    engine.thread.join(5)
    assert engine.db.run(key)["success"] == 1


def test_search_pagination_and_provenance(engine, source):
    body = "先" * 65534 + "日本語の検索対象" + "後" * 200
    original = source(text=body)
    source("他部署/オフィス.txt", "日本語の検索対象 B")
    first = run(engine)
    catalog = Catalog(engine)
    assert len(catalog.search("日本語の検索対象")) == 2
    assert len(catalog.search("日本語の検索対象", offset=1)) == 1
    result = catalog.search("日本語の検索対象", folder="営業部")[0]
    assert result["offset"] == 65534 and result["run_id"] == first["id"]
    page = catalog.read(result["path"], result["offset"], 3)
    assert page["text"] == "日本語"
    assert catalog.read(result["path"], page["next_offset"], 5)["text"] == "の検索対象"
    assert page["source_sha256"] == digest(original)
    original.unlink()
    assert not catalog.search("日本語", folder="営業部")
    with pytest.raises(Problem):
        catalog.read(result["path"])
    assert catalog.read(result["path"], require_current=False)["status"] == "orphan"


def test_rollback_and_recovery(engine, source, monkeypatch):
    file = source()
    task = engine.plan(Selection()).tasks[0]
    run(engine)
    dest = engine.ws.silver / task.target
    original = (dest / "text.txt").read_bytes()
    file.write_text("次の変換", encoding="utf-8")

    def fail(_):
        raise RuntimeError("commit failed")

    with monkeypatch.context() as patch:
        patch.setattr(engine.db, "publish", fail)
        assert run(engine)["failed"] == 1
    assert (dest / "text.txt").read_bytes() == original
    stage = engine.publisher.stage()
    (stage / "output").mkdir()
    (stage / "publish.json").write_text(encode(engine.db.bundles()[task.target]), encoding="utf-8")
    dest.rename(stage / "previous")
    recovered = Engine(engine.ws)
    assert (dest / "text.txt").read_bytes() == original
    assert run(recovered)["success"] == 1


def test_confirmed_batch_refuses_plan_drift(engine, source):
    source("部内/今月.txt")
    preview = engine.preview(Selection())
    selection = Selection(plan_token=preview["plan_token"])
    source("部内/後から追加.txt")
    with pytest.raises(Problem, match="変更"):
        engine.submit(selection, background=False)
    assert not engine.db.history()


def test_deleted_output_reenters_plan(engine, source):
    source("部内/テスト.txt")
    entry = run(engine)["items"][0]
    (engine.ws.silver / entry["files"][0]).unlink()
    preview = engine.preview(Selection())
    assert preview["pending"] == 1
    watcher = Watcher(engine)
    assert not watcher.scan()
    key = watcher.scan()
    engine.thread.join(timeout=5)
    assert engine.db.run(key)["success"] == 1


def test_failures_in_middle_of_rule_not_masked(engine, source):
    source("1.txt", b"\x00\x00")
    source("2.txt", "有効")
    key = run(engine)["id"]
    failed = engine.db.run(key, failures_only=True)
    assert failed["item_count"] == 1
    assert failed["items"][0]["source"] == "1.txt"
    assert engine.db.last_items("rule_id")["texts"]["status"] == "failed"


def test_do_not_remove_unrelated_work_directories(engine, tmp_path):
    stray = engine.publisher.work / "job-unrelated"
    stray.mkdir()
    (stray / "manual.txt").write_text("other", encoding="utf-8")
    Engine(engine.ws)
    assert (stray / "manual.txt").is_file()
    new_home = tmp_path / "別環境"
    new_home.mkdir()
    (new_home / "layerflow.toml").write_text(f"silver='{engine.ws.silver.as_posix()}'", encoding="utf-8")
    with pytest.raises(Problem, match="別のワークスペース"):
        Engine(Workspace.open(new_home))


def test_recheck_touched_output_and_do_not_copy_unchanged_files(engine, source, monkeypatch):
    source()
    first = run(engine)
    path = engine.ws.silver / first["items"][0]["files"][0]
    stamp = path.stat().st_mtime_ns + 1000000000
    os.utime(path, ns=(stamp, stamp))
    assert Catalog(engine).silver()[0]["status"] == "edited"

    def unexpected_copy(*args, **kwargs):
        pytest.fail("Unnecessary copy of an unchanged input")

    monkeypatch.setattr("layerflow.engine.shutil.copyfile", unexpected_copy)
    assert run(engine)["skipped"] == 1
    assert Catalog(engine).silver()[0]["status"] == "current"
    assert Catalog(engine).search("最初の議事録")


def test_temporaries_recovered_only_for_current_workspace(engine):
    other = engine.ws.state / "source-unknown"
    other.mkdir()
    temp = engine.ws.state / (engine.input_prefix + "stale")
    temp.mkdir()
    (temp / "snapshot.txt").write_text("private", encoding="utf-8")
    Engine(engine.ws)
    assert not temp.exists()
    assert other.is_dir()
