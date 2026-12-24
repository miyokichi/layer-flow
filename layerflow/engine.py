"""Match, plan and run conversions consistently for all entry points."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from filelock import Timeout

from .execution import Cancelled, Runner, Work
from .locations import Folders
from .models import Locations, Rule, Selection, folded
from .paths import MAX_INPUT, Problem, Workspace, digest, file_info, inside, linked, now
from .publish import Publisher
from .registry import Script


@dataclass(frozen=True)
class Task:
    rule_id: str | None
    rule: Rule
    script: Script
    info: dict

    @property
    def path(self) -> str:
        return self.info["path"]

    @property
    def target(self) -> str:
        return self.rule.target(self.path)

    def current(self, bundle: dict | None) -> bool:
        return bool(
            bundle
            and bundle["source"] == self.path
            and bundle["script_id"] == self.script.id
            and bundle["revision"] == self.script.revision
            and bundle["size"] == self.info["size"]
            and bundle["mtime_ns"] == self.info["mtime_ns"]
        )

    @property
    def signature(self):
        return self.path, self.info["mtime_ns"], self.info["size"], self.target, self.script.revision


@dataclass
class Plan:
    label: str
    tasks: list[Task]
    warnings: list[str]
    revision: str

    def token(self) -> str:
        payload = [self.revision, [(t.rule_id, t.script.id, *t.signature) for t in self.tasks]]
        return hashlib.sha256(json.dumps(payload).encode("utf-8")).hexdigest()

    def public(self, bundles: dict, force: bool, limit: int = 100) -> dict:
        matched = len(self.tasks)
        existing = sum(task.current(bundles.get(task.target)) for task in self.tasks)
        return {
            "label": self.label,
            "plan_token": self.token(),
            "total": matched,
            "pending": matched if force else matched - existing,
            "unchanged": 0 if force else existing,
            "warnings": self.warnings,
            "items": [
                {
                    "source": t.path,
                    "rule_name": t.rule.name,
                    "rule_id": t.rule_id,
                    "script_id": t.script.id,
                    "target": t.target,
                    "unchanged": not force and t.current(bundles.get(t.target)),
                }
                for t in self.tasks[:limit]
            ],
        }


class Engine(Runner):
    def __init__(
        self, workspace: Workspace, *, allow_offline: bool = False, platform_only: bool = False
    ):
        super().__init__(workspace)
        self.publisher = Publisher(workspace.silver, self.db, canonical=workspace.customized)
        self.input_prefix = f"source-{self.db.identity}-"
        self.startup_warning = ""
        if platform_only:
            return
        try:
            with self._lock().acquire(timeout=0):
                self._recover()
        except Timeout:
            pass
        except (OSError, Problem) as exc:
            if not allow_offline:
                raise
            self.startup_warning = str(exc)

    def change_locations(self, data: Locations, *, limited: bool = False) -> dict:
        with self.exclusive():
            proposal = Folders(self.ws, self.db, limited=limited).validate(data, apply=True)
            paused = self.db.save_locations(
                proposal.workspace,
                reconnect=proposal.repair_silver or proposal.create_silver,
                preset_versions=data.preset_versions,
            )
            return {**proposal.public(), "paused": paused, "revision": proposal.workspace.revision}

    def _recover(self):
        self.db.require_current()
        if self.ws.revision != "initial":
            self.publisher.check_owner(required=True)
        self.publisher.recover()
        self.startup_warning = ""
        self.db.interrupt_abandoned()
        # The global lock guarantees these input copies have no active conversion owner.
        for temp in self.ws.state.glob(self.input_prefix + "*"):
            if temp.is_dir() and not linked(temp):
                shutil.rmtree(temp)

    def plan(self, selection: Selection, *, inventory=None) -> Plan:
        self.db.require_current()
        self.publisher.check_owner(required=True)
        scripts, errors = self.db.converters()
        rules = self.db.rules()
        warnings = list(errors)
        if selection.draft is not None:
            rule = selection.draft
            rule.validate_script(scripts.get(rule.script_id))
            pairs, label = [(None, rule)], rule.name
        elif selection.script_id is not None:
            script = scripts.get(selection.script_id)
            if not script or not script.registered:
                raise Problem("スクリプトが登録されていません。", 404)
            pairs = [(None, Rule(name=script.name, script_id=script.id))]
            label = script.name
        elif selection.rule_id is not None:
            key = selection.rule_id
            if key not in rules:
                raise Problem("ルールが見つかりません。", 404)
            rule = rules[key]
            if not rule.enabled:
                raise Problem("このルールは無効です。有効にしてから実行してください。", 409)
            rule.validate_script(scripts.get(rule.script_id))
            pairs, label = [(key, rule)], rule.name
        else:
            pairs = [(key, rule) for key, rule in rules.items() if rule.enabled]
            label = "選択したファイルの変換" if selection.files else "一括変換"

        files, _, ignored = inventory if inventory is not None else self.ws.inventory()
        warnings.extend(ignored)
        if selection.files:
            names = set(selection.files)
            files = [f for f in files if f["path"] in names]
            if len(files) != len(names):
                raise Problem("選択した原本が移動または削除されました。再読み込みしてください。", 409)
        tasks, seen = [], {}
        parent_targets = set()
        for key, rule in pairs:
            script = scripts.get(rule.script_id)
            try:
                rule.validate_script(script)
            except Problem:
                warnings.append(f"「{rule.name}」はスクリプトの登録内容を確認してください。")
                continue
            for info in files:
                if not rule.matches(info["path"], script):
                    continue
                task = Task(key, rule, script, info)
                marker = folded(task.target)
                if marker in seen:
                    other = seen[marker]
                    if (
                        other.script.id != task.script.id
                        or other.path != task.path
                        or other.target != task.target
                    ):
                        raise Problem(
                            f"出力先が重複しています。変換ルールを確認してください。{task.target}", 409
                        )
                    continue
                parents = {p.as_posix() for p in Path(marker).parents}
                if marker in parent_targets or any(p in seen for p in parents):
                    raise Problem(
                        f"別の出力フォルダと重なっています。出力先を変更してください。{task.target}", 409
                    )
                parent_targets.update(parents)
                seen[marker] = task
                tasks.append(task)
        if selection.files:
            unmatched = names.difference(t.path for t in tasks)
            if unmatched:
                warnings.append(
                    f"選択した原本のうち {len(unmatched)} 件は条件に一致しないため処理しません。"
                )
        return Plan(label, tasks, warnings, self.ws.scope + self.ws.revision)

    def complete_bundles(self):
        return {target: b for target, b in self.db.bundles().items() if self.publisher.complete(b)}

    def preview(self, selection: Selection) -> dict:
        return self.plan(selection).public(self.complete_bundles(), selection.force)

    def submit(
        self,
        selection: Selection,
        *,
        origin: str = "gui",
        background: bool = True,
        restrict: set | None = None,
    ) -> str:
        if selection.draft is not None:
            raise Problem("未保存のルールでは実行できません。")
        return self.dispatch(
            lambda: self.conversion_work(selection, restrict=restrict),
            origin=origin,
            background=background,
        )

    def conversion_work(
        self, selection: Selection, *, restrict=None, binding=None, allow_empty=False
    ) -> Work:
        self._recover()
        plan = self.plan(selection)
        if selection.plan_token and plan.token() != selection.plan_token:
            raise Problem(
                "確認後に原本やルールが変更されました。画面を更新し、もう一度対象を確認してください。",
                409,
            )
        if restrict is not None:
            plan.tasks = [task for task in plan.tasks if task.signature in restrict]
            plan.label = "自動変換"
        if not plan.tasks and not allow_empty:
            raise Problem(
                "変換対象のファイルがありません。条件を確認してください。" + " ".join(plan.warnings[:2]),
                422,
            )
        return Work(
            plan.label,
            lambda key: self._execute(key, plan, selection.force),
            len(plan.tasks),
            selection,
            binding,
        )

    def _execute(self, key: str, plan: Plan, force: bool):
        for task in plan.tasks:
            if self.db.stopping(key):
                break
            item_id = self.db.start_item(key, task)
            try:
                status, message, files = self._convert(key, task, force)
            except Cancelled:
                status, message, files = "cancelled", "中止しました。", []
            except Exception as exc:  # noqa: BLE001 - record per-file and background errors without losing the batch
                status, message, files = "failed", str(exc) or type(exc).__name__, []
            self.db.finish_item(key, item_id, status, message, files)

    def _convert(self, key: str, task: Task, force: bool):
        self.ws.check_bronze()
        source = inside(self.ws.bronze, task.path)
        if not source.is_file():
            raise Problem("原本が見つかりません。")
        before = file_info(source, self.ws.bronze)
        if before["mtime_ns"] != task.info["mtime_ns"] or before["size"] != task.info["size"]:
            raise Problem("実行待ちの間に原本が変更されました。もう一度実行してください。")
        if before["size"] > MAX_INPUT:
            raise Problem("原本が 128 MiB を超えています。分割してお試しください。")
        previous = self.db.bundles(task.target).get(task.target)
        if previous and (previous["script_id"] != task.script.id or previous["source"] != task.path):
            raise Problem("別の変換結果があるため、出力先を変更してください。")
        intact = self.publisher.check(task.target, previous)
        if (
            not force
            and intact
            and previous["revision"] == task.script.revision
            and previous["sha256"] == digest(source)
        ):
            # An unchanged original doesn't need a working copy. Refresh timestamps after a
            # backup restore or a sync client touching the output without changing its contents.
            self._check_source(source, before)
            if previous["mtime_ns"] != before["mtime_ns"] or previous["files"] != intact:
                self.db.publish({**previous, "mtime_ns": before["mtime_ns"], "files": intact})
            return (
                "skipped",
                "変換済みで変更はありません。",
                [task.target + "/" + f["path"] for f in intact],
            )
        with tempfile.TemporaryDirectory(dir=self.ws.state, prefix=self.input_prefix) as temp:
            temp_path = Path(temp)
            copy = temp_path / "input" / source.name
            copy.parent.mkdir()
            shutil.copyfile(source, copy)
            checksum = digest(copy)
            self._check_source(source, before)
            stage = self.publisher.stage()
            try:
                output = stage / "output"
                output.mkdir()
                self._worker(key, task.script, copy, output, temp_path)
                self._check_source(source, before)
                if digest(source) != checksum:
                    raise Problem("変換中に原本が変更されました。もう一度実行してください。")
                if self.db.stopping(key):
                    raise Cancelled()
                bundle = {
                    "source": task.path,
                    "target": task.target,
                    "size": before["size"],
                    "mtime_ns": before["mtime_ns"],
                    "sha256": checksum,
                    "run_id": key,
                    "script_id": task.script.id,
                    "revision": task.script.revision,
                    "updated": now(),
                }
                self.publisher.replace(stage, bundle, previous)
                return "success", "", [task.target + "/" + f["path"] for f in bundle["files"]]
            finally:
                if not (stage / "publish.json").exists():
                    shutil.rmtree(stage, ignore_errors=True)

    def _check_source(self, source: Path, before: dict):
        if (
            inside(self.ws.bronze, before["path"]) != source
            or file_info(source, self.ws.bronze) != before
        ):
            raise Problem("変換中に原本が移動または更新されました。もう一度実行してください。")

    def _worker(self, key: str, script: Script, source: Path, output: Path, directory: Path):
        self._process(
            key, script, directory, {"source": str(source), "output": str(output)}, self.ws.timeout
        )


class Session:
    """Take one immutable pair of roots per request, including for long-running MCP clients."""

    def __init__(self, engine: Engine, *, platform_only: bool = False):
        self._engine = engine
        self._platform_only = platform_only
        self._mutex = threading.Lock()

    def current(self) -> Engine:
        with self._mutex:
            if not self._engine.db.current():
                workspace = Workspace.open(self._engine.ws.home, platform_only=self._platform_only)
                self._engine = Engine(workspace, allow_offline=True, platform_only=self._platform_only)
            return self._engine


class Watcher:
    """Only run work that has been stable for two polls. Do not loop on bad files."""

    def __init__(self, engine: Engine | Session):
        self.session = engine if isinstance(engine, Session) else Session(engine)
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.observed: set = set()
        self.attempted: set = set()
        self.last_scan: str | None = None
        self.revision: str | None = None
        self.error = ""
        self.thread = threading.Thread(target=self._loop, name="layerflow-watch", daemon=True)

    def scan(self, engine=None) -> str | None:
        engine = engine or self.session.current()
        if self.revision != engine.ws.revision:
            self.observed.clear()
            self.attempted.clear()
            self.revision = engine.ws.revision
            self.last_scan = None
            self.error = ""
        plan = engine.plan(Selection())
        bundles = engine.complete_bundles()
        pending = {t.signature for t in plan.tasks if not t.current(bundles.get(t.target))}
        self.attempted.intersection_update(pending)
        ready = (self.observed & pending) - self.attempted
        self.observed = pending
        self.last_scan = now()
        self.error = " ".join(plan.warnings[:2])
        if not ready:
            return None
        try:
            key = engine.submit(Selection(), origin="watch", restrict=ready)
        except Problem as exc:
            if exc.code == 409:
                return None
            raise
        self.attempted.update(ready)
        return key

    def _loop(self):
        while not self.stop.is_set():
            seconds = 15
            try:
                engine = self.session.current()
                config = engine.db.settings()
                seconds = config.interval
                if config.watch:
                    self.scan(engine)
                else:
                    self.observed.clear()
                    self.attempted.clear()
                    self.error = ""
            except Exception as exc:  # noqa: BLE001 - record per-file and background errors without losing the batch
                self.error = str(exc)
            self.wake.wait(seconds)
            self.wake.clear()

    def close(self):
        self.stop.set()
        self.wake.set()
        if self.thread.is_alive():
            self.thread.join(timeout=5)
