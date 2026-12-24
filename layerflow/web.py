"""The local single-user web app. Do not expose the control API on an untrusted network."""

from __future__ import annotations

import socket
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, File, Form, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, JsonValue
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__
from .activity import activity
from .ai import mcp_config
from .automation import JobSpec, ScheduleSpec
from .catalog import Catalog
from .demo import prepare_folder_demo
from .engine import Engine, Session, Watcher
from .locations import Folders
from .models import Approval, Browse, FolderPreset, Locations, Rule, Selection, Settings
from .models import Request as Model
from .paths import Problem, inside, linked, relative
from .platform import Platform, Scheduler

STATIC = Path(__file__).with_name("static")
RELEASE = Path(__file__).resolve().parents[1] / "dist" / "LayerFlow.zip"


class ToolRequest(Model):
    tool_id: str = Field(min_length=1, max_length=128)
    arguments: dict[str, JsonValue] = Field(default_factory=dict)


class Execute(ToolRequest):
    revision: str | None = None
    plan_token: str | None = None


class Confirm(Model):
    plan_token: str | None = None


class Toggle(Model):
    enabled: bool = Field(strict=True)


def create_app(engine: Engine, *, monitor: bool = True, preview_host: str = "") -> FastAPI:
    ws = engine.ws
    session = Session(engine)
    # A blocked network share must not delay the dashboard via the document
    # session's refresh lock. Both sessions check the same workspace revision.
    metadata = Session(engine, platform_only=True)
    watcher = Watcher(session)
    scheduler = Scheduler(session)
    is_demo = (ws.state / "demo").is_file()
    limited = bool(preview_host or is_demo)
    if is_demo:
        prepare_folder_demo(ws.home)

    def active(request: Request) -> Engine:
        current = session.current()
        revision = request.headers.get("X-LayerFlow-Revision")
        if revision and revision != current.ws.revision:
            raise Problem("保存先が変更されました。再読み込みして対象を確認してください。", 409)
        return current

    active_engine = Depends(active)

    def folders(current):
        return Folders(current.ws, current.db, limited=limited)

    def has_release():
        return bool(preview_host and is_demo and RELEASE.is_file() and not linked(RELEASE))

    @asynccontextmanager
    async def lifespan(app):
        if monitor:
            watcher.thread.start()
            scheduler.thread.start()
        try:
            yield
        finally:
            scheduler.close()
            watcher.close()

    app = FastAPI(
        title="LayerFlow",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    hosts = ["localhost", "127.0.0.1"]
    if preview_host:
        hosts.append(preview_host)
        try:
            hosts.extend(socket.gethostbyname_ex(socket.gethostname())[2])
        except OSError:
            pass
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Custom header + no CORS preflight permission protects local data against browser cross-origin reads.
        if request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            site = request.headers.get("sec-fetch-site")
            if (
                request.headers.get("X-LayerFlow") != "1"
                or site == "cross-site"
                or (
                    origin and urlsplit(origin).netloc not in {request.headers.get("host"), preview_host}
                )
            ):
                return JSONResponse({"detail": "同じ画面から操作してください。"}, status_code=403)
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "Content-Security-Policy": (
                    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                    "object-src 'none'; base-uri 'none'; form-action 'self'"
                ),
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
            }
        )
        if not preview_host:
            response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.exception_handler(Problem)
    async def problem_handler(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=exc.code)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        first = exc.errors()[0]
        return JSONResponse(
            {"detail": "入力を確認してください。" + first["msg"].removeprefix("Value error, ")},
            status_code=422,
        )

    @app.exception_handler(OSError)
    async def file_error(request, exc):
        return JSONResponse(
            {"detail": f"ファイルを開けませんでした。場所や権限を確認してください。({exc.strerror})"},
            status_code=409,
        )

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/healthz")
    def health():
        return {"name": "LayerFlow", "version": __version__}

    @app.get("/LayerFlow.zip")
    def download_app():
        # Only the pre-built application archive is downloadable from a hosted demo.
        if not has_release():
            raise Problem("この環境では配布ファイルを提供していません。", 404)
        return FileResponse(RELEASE, filename="LayerFlow.zip", media_type="application/zip")

    @app.get("/api/snapshot")
    def snapshot(settings_only: bool = False, platform_only: bool = False):
        current = (metadata if platform_only else session).current()
        platform = Platform(current)
        active_watch = watcher.revision == current.ws.revision
        if platform_only:
            # layerflow.convert exposes its enabled rule IDs and labels through
            # its input schema. No catalog, file or conversion history scan.
            details = {
                "plugin_errors": platform.plugin_errors,
                "settings": current.db.settings().model_dump(),
                "locations": {"revision": current.ws.revision},
                "paths": {"plugins": str(current.ws.plugins), "home": str(current.ws.home)},
            }
        else:
            details = Catalog(current).snapshot(allow_offline=True, settings_only=settings_only)
            details["locations"] = folders(current).info()
            details["paths"] = {
                name: str(getattr(current.ws, name)) for name in ("bronze", "silver", "plugins", "home")
            }
        usage = activity(current.db)
        return {
            **details,
            "platform_only": platform_only,
            "activity": usage,
            "history": usage["recent"][:8],
            "tools": platform.tools(),
            "jobs": platform.jobs(),
            "schedules": platform.schedules(),
            "scheduler": {"running": scheduler.thread.is_alive(), "error": scheduler.error},
            "settings_only": settings_only,
            "version": __version__,
            "demo": is_demo,
            "downloadable": has_release(),
            "watcher": {
                "last_scan": watcher.last_scan if active_watch else None,
                "error": watcher.error if active_watch else "",
                "running": monitor,
            },
            "cloud": bool(preview_host),
        }

    @app.post("/api/locations/browse")
    def browse(data: Browse, current: Engine = active_engine):
        return folders(current).browse(data)

    @app.post("/api/locations/check")
    def check_locations(data: Locations, current: Engine = active_engine):
        return folders(current).validate(data).public()

    @app.get("/api/locations/presets")
    def folder_presets(current: Engine = active_engine):
        return folders(current).presets()

    @app.post("/api/locations/presets", status_code=201)
    def add_preset(data: FolderPreset, current: Engine = active_engine):
        return folders(current).save_preset(data)

    @app.put("/api/locations/presets/{key}")
    def edit_preset(key: str, data: FolderPreset, etag: str, current: Engine = active_engine):
        return folders(current).save_preset(data, key, etag)

    @app.delete("/api/locations/presets/{key}")
    def remove_preset(key: str, etag: str, current: Engine = active_engine):
        return folders(current).delete_preset(key, etag)

    @app.put("/api/locations")
    def save_locations(data: Locations, current: Engine = active_engine):
        result = current.change_locations(data, limited=limited)
        watcher.wake.set()
        return result

    @app.put("/api/settings")
    def settings(config: Settings, current: Engine = active_engine):
        current.db.configure(config)
        watcher.wake.set()
        return config

    @app.get("/api/mcp")
    def mcp(
        allow_run: bool = False,
        allow_tools: bool = False,
        allow_schedule: bool = False,
        no_layerflow: bool = False,
    ):
        return mcp_config(
            ws.home,
            allow_run=allow_run,
            allow_tools=allow_tools,
            allow_schedule=allow_schedule,
            no_layerflow=no_layerflow,
        )

    @app.post("/api/plugins/{key}")
    def approval(key: str, request: Approval, current: Engine = active_engine):
        if preview_host:
            raise Problem("Python ファイルの登録はローカル版で行ってください。", 403)
        current.db.approve(key, request.checksum, request.registered)
        return {"id": key, "registered": request.registered}

    @app.get("/api/tools")
    def tools(current: Engine = active_engine):
        return Platform(current).tools()

    @app.post("/api/tools/preview")
    def preview_tool(data: ToolRequest, current: Engine = active_engine):
        return Platform(current).preview(data.tool_id, data.arguments)

    @app.post("/api/tools/run", status_code=202)
    def run_tool(data: Execute, current: Engine = active_engine):
        return {"id": Platform(current).run(**data.model_dump())}

    @app.get("/api/jobs")
    def jobs(current: Engine = active_engine):
        return Platform(current).jobs()

    @app.post("/api/jobs")
    def new_job(data: JobSpec, current: Engine = active_engine):
        return Platform(current).save_job(data)

    @app.put("/api/jobs/{key}")
    def edit_job(key: str, data: JobSpec, etag: str | None = None, current: Engine = active_engine):
        return Platform(current).save_job(data, key, etag)

    @app.delete("/api/jobs/{key}")
    def remove_job(key: str, etag: str | None = None, current: Engine = active_engine):
        return Platform(current).delete_job(key, etag)

    @app.post("/api/jobs/{key}/run", status_code=202)
    def run_job(
        key: str, data: Confirm | None = None, etag: str | None = None, current: Engine = active_engine
    ):
        return {"id": Platform(current).run_job(key, etag=etag, plan_token=data and data.plan_token)}

    @app.get("/api/schedules")
    def schedules(current: Engine = active_engine):
        return Platform(current).schedules()

    @app.post("/api/schedules/preview")
    def preview_schedule(data: ScheduleSpec, current: Engine = active_engine):
        return Platform(current).preview_schedule(data)

    @app.post("/api/schedules")
    def new_schedule(data: ScheduleSpec, job_etag: str | None = None, current: Engine = active_engine):
        return Platform(current).save_schedule(data, job_etag=job_etag)

    @app.put("/api/schedules/{key}")
    def edit_schedule(
        key: str,
        data: ScheduleSpec,
        etag: str | None = None,
        job_etag: str | None = None,
        current: Engine = active_engine,
    ):
        return Platform(current).save_schedule(data, key, etag, job_etag)

    @app.post("/api/schedules/{key}/enabled")
    def enable_schedule(
        key: str, data: Toggle, etag: str | None = None, current: Engine = active_engine
    ):
        return Platform(current).toggle(key, data.enabled, etag)

    @app.delete("/api/schedules/{key}")
    def remove_schedule(key: str, etag: str | None = None, current: Engine = active_engine):
        return Platform(current).delete_schedule(key, etag)

    @app.post("/api/rules")
    def add_rule(rule: Rule, current: Engine = active_engine):
        return {"id": current.db.save_rule(rule)}

    @app.put("/api/rules/{key}")
    def edit_rule(key: str, rule: Rule, current: Engine = active_engine):
        return {"id": current.db.save_rule(rule, key)}

    @app.delete("/api/rules/{key}")
    def remove_rule(key: str, current: Engine = active_engine):
        current.db.delete_rule(key)
        return {"id": key}

    @app.post("/api/preview")
    def preview(request: Selection, current: Engine = active_engine):
        return current.preview(request)

    @app.post("/api/runs", status_code=202)
    def run(request: Selection, current: Engine = active_engine):
        return {"id": current.submit(request)}

    @app.get("/api/runs")
    def runs(
        limit: int = Query(40, ge=1, le=200),
        offset: int = Query(0, ge=0),
        status: str = Query("", max_length=32),
        origin: str = Query("", max_length=32),
        group: str = Query("", pattern="^(|function|layerflow)$"),
        current: Engine = active_engine,
    ):
        return current.db.history(limit, offset, status=status, origin=origin, group=group)

    @app.get("/api/runs/{key}")
    def detail(
        key: str,
        limit: int = Query(100, ge=1, le=500),
        offset: int = Query(0, ge=0),
        failures_only: bool = False,
        current: Engine = active_engine,
    ):
        return current.db.run(key, limit, offset, failures_only)

    @app.post("/api/runs/{key}/cancel")
    def cancel(key: str, current: Engine = active_engine):
        current.db.cancel(key)
        return {"id": key}

    @app.post("/api/bronze")
    def upload(
        file: Annotated[UploadFile, File()],
        path: Annotated[str, Form()],
        current: Engine = active_engine,
    ):
        with current.exclusive():
            return current.ws.add(path, file.file)

    @app.post("/api/folders")
    def create_folder(path: str = Form(), current: Engine = active_engine):
        with current.exclusive():
            current.ws.require_additions()
            folder = inside(current.ws.bronze, relative(path, allow_empty=False), create_parents=True)
            if folder.exists():
                raise Problem("同じ名前のファイルまたはフォルダがあります。", 409)
            folder.mkdir()
        return {"path": path}

    @app.get("/api/download")
    def download(layer: str, path: str, current: Engine = active_engine):
        if layer == "bronze":
            current.ws.check_bronze()
            file = inside(current.ws.bronze, path)
            if not file.is_file() or linked(file):
                raise Problem("原本が見つかりません。", 404)
        elif layer == "silver":
            _, file = Catalog(current).artifact(path)
        else:
            raise Problem("レイヤーを選んでください。")
        return FileResponse(file, filename=file.name, media_type="application/octet-stream")

    @app.get("/api/read")
    def read(path: str, offset: int = 0, limit: int = 30000, current: Engine = active_engine):
        return Catalog(current).read(path, offset, limit, require_current=False)

    @app.get("/api/search")
    def search(query: str, limit: int = 30, offset: int = 0, current: Engine = active_engine):
        return Catalog(current).search(query, limit, offset=offset)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
