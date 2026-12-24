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
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__
from .ai import mcp_config
from .catalog import Catalog
from .demo import prepare_folder_demo
from .engine import Engine, Session, Watcher
from .locations import Folders
from .models import Approval, Browse, Locations, Rule, Selection, Settings
from .paths import Problem, inside, linked, relative

STATIC = Path(__file__).with_name("static")
RELEASE = Path(__file__).resolve().parents[1] / "dist" / "LayerFlow.zip"


def create_app(engine: Engine, *, monitor: bool = True, preview_host: str = "") -> FastAPI:
    db = engine.db
    ws = engine.ws
    session = Session(engine)
    watcher = Watcher(session)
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
        yield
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
    def snapshot(settings_only: bool = False):
        current = session.current()
        active_watch = watcher.revision == current.ws.revision
        return {
            **Catalog(current).snapshot(allow_offline=True, settings_only=settings_only),
            "settings_only": settings_only,
            "version": __version__,
            "demo": is_demo,
            "downloadable": has_release(),
            "paths": {
                name: str(getattr(current.ws, name)) for name in ("bronze", "silver", "plugins", "home")
            },
            "locations": folders(current).info(),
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
    def mcp(allow_run: bool = False):
        return mcp_config(ws.home, allow_run=allow_run)

    @app.post("/api/plugins/{key}")
    def approval(key: str, request: Approval):
        db.approve(key, request.checksum, request.registered)
        return {"id": key, "registered": request.registered}

    @app.post("/api/rules")
    def add_rule(rule: Rule):
        return {"id": db.save_rule(rule)}

    @app.put("/api/rules/{key}")
    def edit_rule(key: str, rule: Rule):
        return {"id": db.save_rule(rule, key)}

    @app.delete("/api/rules/{key}")
    def remove_rule(key: str):
        db.delete_rule(key)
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
        current: Engine = active_engine,
    ):
        return current.db.history(limit, offset)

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
