"""Single execution lane shared by GUI, CLI, MCP, watchers and schedules."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from filelock import FileLock, Timeout

from .automation import Busy
from .models import Selection
from .paths import Problem, Workspace, inside, linked
from .registry import Script, Tool
from .store import Store
from .tool_schema import MAX_RESULT, json_bytes


class Cancelled(Exception):
    pass


@dataclass
class Work:
    label: str
    perform: Callable[[str], object]
    total: int = 1
    selection: Selection | None = None
    binding: dict | None = None


class Runner:
    def __init__(self, workspace: Workspace):
        self.ws = workspace
        self.db = Store(workspace)
        # Keep the original lock name for compatibility with existing workspaces.
        self.lock_path = workspace.state / "conversion.lock"
        self.thread: threading.Thread | None = None

    def _lock(self):
        return FileLock(self.lock_path, thread_local=False)

    @contextmanager
    def exclusive(self):
        lock = self._lock()
        try:
            lock.acquire(timeout=0)
        except Timeout:
            raise Problem("処理が実行中です。完了してからもう一度お試しください。", 409) from None
        try:
            self.db.require_current()
            yield
        finally:
            lock.release()

    def dispatch(self, prepare: Callable[[], Work], *, origin: str, background: bool) -> str:
        # Keep the same cross-process lock from input validation through completion.
        lock = self._lock()
        try:
            lock.acquire(timeout=0)
        except Timeout:
            raise Busy() from None
        key = None
        try:
            self.db.require_current()
            self.db.interrupt_abandoned()
            work = prepare()
            key = self.db.start(work.label, origin, work.total, work.selection, work.binding)
            if background:
                self.thread = threading.Thread(
                    target=self._perform, args=(key, work, lock), name="layerflow-run", daemon=False
                )
                self.thread.start()
        except BaseException:
            lock.release()
            if key:
                self.db.finish(key, "実行を開始できませんでした。")
            raise
        if not background:
            self._perform(key, work, lock)
        return key

    def _perform(self, key: str, work: Work, lock: FileLock):
        failure, result = "", None
        try:
            if not self.db.stopping(key):
                result = work.perform(key)
                if work.selection is None:
                    json_bytes(result, MAX_RESULT, "実行結果")
        except Cancelled:
            pass
        except Exception as exc:  # noqa: BLE001 - record failures in the run for every client
            failure = str(exc) or type(exc).__name__
            result = None
        finally:
            try:
                self.db.finish(key, failure, single=work.selection is None, result=result)
            finally:
                lock.release()

    def function(self, key: str, tool: Tool, arguments: dict):
        with tempfile.TemporaryDirectory(dir=self.ws.state, prefix="function-") as temp:
            directory = Path(temp)
            self._process(
                key,
                tool,
                directory,
                {"kind": "function", "arguments": arguments},
                min(tool.timeout, self.ws.timeout),
            )
            path = directory / "result.json"
            if linked(path) or not path.is_file() or path.stat().st_size > MAX_RESULT:
                raise Problem("ツールの実行結果が不正です。")
            return json.loads(path.read_text("utf-8"))

    def _process(self, key: str, script: Script | Tool, directory: Path, payload: dict, timeout: int):
        plugin = ""
        if script.filename:
            current = self.db.scripts()[0].get(script.id)
            if not current or not current.registered or current.checksum != script.checksum:
                raise Problem("スクリプトが更新または登録解除されました。")
            plugin = str(inside(self.ws.plugins, script.filename))
        request = directory / "request.json"
        request.write_text(
            json.dumps(
                {
                    **payload,
                    "id": script.id,
                    "function": script.function,
                    "plugin": plugin,
                    "checksum": script.checksum,
                }
            ),
            encoding="utf-8",
        )
        cmd = [sys.executable, "-I", "-B", str(Path(__file__).with_name("worker.py")), str(request)]
        start = time.monotonic()
        with subprocess.Popen(
            cmd,
            cwd=directory,
            start_new_session=os.name == "posix",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as process:
            try:
                while process.poll() is None:
                    try:
                        process.wait(timeout=0.25)
                    except subprocess.TimeoutExpired:
                        if self.db.stopping(key):
                            raise Cancelled()
                        if time.monotonic() - start > timeout:
                            raise Problem(f"処理時間が上限の {timeout} 秒を超えました。")
            finally:
                if process.poll() is None:
                    if os.name == "posix":
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    else:
                        process.kill()
            if process.returncode != 0:
                error = directory / "error.txt"
                msg = f"終了コード {process.returncode}"
                if not linked(error) and error.is_file():
                    with error.open(encoding="utf-8", errors="replace") as stream:
                        msg = stream.read(1200)
                prefix = (
                    "実行できませんでした。" if isinstance(script, Tool) else "変換できませんでした。"
                )
                raise Problem(prefix + msg)
