"""Application service shared by the browser, MCP, CLI and recurring scheduler."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from functools import cached_property

from .adapters import Documents, converter
from .automation import Automation, JobSpec, ScheduleSpec, next_runs
from .engine import Engine, Session
from .execution import Work
from .models import Selection
from .paths import Problem
from .registry import Tool


@dataclass
class Call:
    tool: dict
    arguments: dict
    revision: str
    selection: Selection | None = None

    def public(self):
        return {
            "tool_id": self.tool["id"],
            "name": self.tool["name"],
            "revision": self.revision,
            "arguments": self.arguments,
        }


class Platform:
    """One caller, one request, one immutable view of tool definitions."""

    def __init__(self, engine: Engine, origin="gui", *, include_documents: bool = True):
        self.engine = engine
        self.origin = origin
        self.include_documents = include_documents
        self.automation = Automation(engine.db)

    def _refresh(self):
        return Platform(self.engine, self.origin, include_documents=self.include_documents)

    @cached_property
    def _discovery(self):
        return self.engine.db.scripts()

    @property
    def scripts(self):
        return self._discovery[0]

    @property
    def plugin_errors(self):
        return self._discovery[1]

    @cached_property
    def documents(self):
        return Documents(self.engine, self.scripts)

    @cached_property
    def registry(self):
        if not self.include_documents:
            return {
                key: script.public() for key, script in self.scripts.items() if isinstance(script, Tool)
            }
        native = self.documents.tools()
        scripts = [s.public() if isinstance(s, Tool) else converter(s) for s in self.scripts.values()]
        return {tool["id"]: tool for tool in [*native, *scripts]}

    def tools(self):
        if self.origin == "gui":
            from .builtin_tools import EXAMPLES

            return [
                {**tool, "example": EXAMPLES[key]} if key in EXAMPLES else tool
                for key, tool in self.registry.items()
            ]
        return [
            tool
            for tool in self.registry.values()
            if self.origin != "mcp" or (tool["allow_ai"] and tool["registered"])
        ]

    def resolve(self, tool_id, arguments, *, revision=None, recurring=False) -> Call:
        tool = self.registry.get(tool_id)
        if not tool or not tool["registered"] or (self.origin == "mcp" and not tool["allow_ai"]):
            raise Problem("このツールは未登録、または利用できません。", 404)
        if recurring and not tool["schedulable"]:
            raise Problem("このツールは定期実行を許可していません。", 403)
        if tool["kind"] == "function":
            call = Call(tool, self.scripts[tool_id].validate(arguments), tool["revision"])
        else:
            call = Call(tool, *self.documents.resolve(tool, arguments))
        if revision is not None and call.revision != revision:
            raise Problem(
                "ツールまたは変換ルールが変更されました。内容を確認し、ジョブを保存し直してください。",
                409,
            )
        return call

    def preview(self, tool_id, arguments):
        call = self.resolve(tool_id, arguments)
        data = call.public()
        if call.selection:
            data["plan"] = self.engine.preview(call.selection)
        return data

    def _visible(self, job):
        if not self.include_documents and job["tool_id"] not in self.registry:
            return False
        if self.origin != "mcp":
            return True
        try:
            self.resolve(job["tool_id"], job["arguments"], revision=job["revision"])
        except Problem:
            return False
        return True

    def jobs(self):
        jobs = []
        for job in self.automation.jobs():
            if not self.include_documents and job["tool_id"] not in self.registry:
                continue
            try:
                self.resolve(job["tool_id"], job["arguments"], revision=job["revision"])
                job["problem"] = ""
            except Problem as exc:
                if self.origin == "mcp":
                    continue
                job["problem"] = str(exc)
            jobs.append(job)
        return jobs

    def schedules(self):
        rows = self.automation.schedules()
        if self.origin == "mcp" or not self.include_documents:
            allowed = {job["id"] for job in self.jobs()}
            rows = [row for row in rows if row["job_id"] in allowed]
        return rows

    def job(self, key, etag=None):
        job = self.automation.job(key)
        if not self._visible(job):
            raise Problem("ジョブが見つかりません。", 404)
        if etag is not None and job["etag"] != etag:
            raise Problem("ジョブが変更されました。一覧を更新してください。", 409)
        return job

    def save_job(self, spec: JobSpec, key=None, etag=None):
        before = self.job(key, etag) if key else None
        call = self.resolve(spec.tool_id, spec.arguments)
        return self.automation.save_job(
            spec.model_copy(update={"arguments": call.arguments}),
            call.revision,
            key=key,
            origin=self.origin,
            expected_job=before["etag"] if before else None,
        )

    def delete_job(self, key, etag=None):
        self.automation.delete_job(key, expected_job=self.job(key, etag)["etag"])
        return {"id": key}

    def _schedule(self, key, etag):
        row = self.automation.schedule(key)
        self.job(row["job_id"])
        if etag is not None and row["etag"] != etag:
            raise Problem("スケジュールが変更されました。一覧を更新してください。", 409)
        return row

    def _recurring(self, key):
        job = self.job(key)
        self.resolve(job["tool_id"], job["arguments"], revision=job["revision"], recurring=True)
        return job

    def preview_schedule(self, spec: ScheduleSpec):
        job = self._recurring(spec.job_id)
        return {"next_runs": next_runs(spec), "job_etag": job["etag"]}

    def save_schedule(self, spec: ScheduleSpec, key=None, etag=None, job_etag=None):
        before = self._schedule(key, etag) if key else None
        job = self._recurring(spec.job_id)
        return self.automation.save_schedule(
            spec,
            key=key,
            origin=self.origin,
            expected_job=job_etag if job_etag is not None else job["etag"],
            expected_schedule=before["etag"] if before else None,
        )

    def toggle(self, key, enabled, etag=None):
        row = self._schedule(key, etag)
        job = (self._recurring if enabled else self.job)(row["job_id"])
        return self.automation.toggle(
            key, enabled, origin=self.origin, expected_job=job["etag"], expected_schedule=row["etag"]
        )

    def delete_schedule(self, key, etag=None):
        self.automation.delete_schedule(key, expected_schedule=self._schedule(key, etag)["etag"])
        return {"id": key}

    def _work(self, call: Call, plan_token, job=None, schedule=None):
        tool = call.tool
        args = call.arguments
        key = tool["id"]
        label = job["name"] if job else tool["name"]
        binding = {
            **call.public(),
            "kind": tool["kind"],
            "allow_ai": tool["allow_ai"],
            "job_id": job and job["id"],
            "schedule_id": schedule and schedule["id"],
        }
        if call.selection:
            call.selection.plan_token = plan_token
            work = self.engine.conversion_work(
                call.selection, binding=binding, allow_empty=bool(schedule)
            )
            # The planner reads the registry and rules from disk. Reject a change during scanning.
            self._refresh().resolve(key, args, revision=call.revision, recurring=bool(schedule))
            if job:
                work.label = label
            return work
        if plan_token:
            raise Problem("ファイル変換以外に変換プランは指定できません。")

        def perform(run_id):
            if tool["kind"] == "function":
                return self.engine.function(run_id, self.scripts[key], args)
            return self.documents.execute(key, args)

        return Work(label, perform, binding=binding)

    def run(self, tool_id, arguments, *, revision=None, plan_token=None, background=True):
        def prepare():
            current = self._refresh()
            return current._work(current.resolve(tool_id, arguments, revision=revision), plan_token)

        return self.engine.dispatch(prepare, origin=self.origin, background=background)

    def run_job(self, key, *, etag=None, plan_token=None, schedule=None, background=True):
        def prepare():
            current = self._refresh()
            job = current.job(key, etag)
            call = current.resolve(
                job["tool_id"], job["arguments"], revision=job["revision"], recurring=bool(schedule)
            )
            if schedule and "mcp" in {job["origin"], schedule["origin"]} and not call.tool["allow_ai"]:
                raise Problem("AI からの定期実行は許可されていません。", 403)
            return current._work(call, plan_token, job, schedule)

        return self.engine.dispatch(prepare, origin=self.origin, background=background)


class Scheduler:
    def __init__(self, session: Session):
        self.session = session
        self.error = ""
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.loop, name="layerflow-scheduler", daemon=True)

    def tick(self, *, background=True):
        platform = Platform(self.session.current(), "schedule")

        def submit(job, schedule):
            return platform.run_job(
                job["id"], etag=job["etag"], schedule=schedule, background=background
            )

        runs = []
        for row in platform.automation.due():
            if self.stop.is_set():
                break
            key = platform.automation.fire(row["id"], submit)
            if key:
                runs.append(key)
                if background:
                    break
        return runs

    def loop(self):
        while not self.stop.is_set():
            try:
                self.tick()
                self.error = ""
            except Exception as exc:  # noqa: BLE001 - recover on next poll after a transient storage failure
                self.error = str(exc)[:500]
            self.stop.wait(3)

    def close(self):
        self.stop.set()
        if self.thread.is_alive():
            self.thread.join(timeout=5)
