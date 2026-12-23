"""FastAPI application factory."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.api.auth import OptionalAccountDep
from app.api.cloud_package import APP_VERSION
from app.api.deps import ensure_local_user
from app.api.http_guard import BodyLimit, add_security_headers
from app.api.routes import (
    auto,
    cloud,
    cloud_link,
    data,
    market,
    preferences,
    reports,
    sessions,
    strategy,
    trading,
    update,
)
from app.application import accounts
from app.application.auto import Worker
from app.application.errors import AppError
from app.application.market_data import MonthFetcher
from app.application.preferences import PreferenceStore
from app.application.sessions import complete_waiting, resume_waiting
from app.application.updates import Updater
from app.build_info import UPDATE_REPO
from app.config import Settings, get_settings
from app.infrastructure import cloud_client
from app.infrastructure.db.engine import make_engine, make_session_factory, run_migrations
from app.infrastructure.marketdata.reader import MarketDataStore
from app.paths import is_packaged


class AppUser(BaseModel):
    username: str
    role: str


class AppInfo(BaseModel):
    """What the web UI needs before anything else: which product it is showing."""

    mode: str
    version: str
    user: AppUser | None


#: An uploaded report package is a few hundred kB; nothing else the cloud accepts is large.
CLOUD_MAX_BODY_BYTES = 8 * 1024 * 1024


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title="Tactovyn API",
        version=APP_VERSION,
        docs_url=None if settings.is_cloud else "/api/docs",
        redoc_url=None,
        openapi_url=None if settings.is_cloud else "/api/openapi.json",
    )
    app.state.settings = settings

    database_url = settings.resolved_database_url
    run_migrations(database_url)
    app.state.session_factory = make_session_factory(make_engine(database_url))

    @app.exception_handler(AppError)
    def app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse({"code": exc.code, "message": exc.message}, status_code=exc.status)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    if settings.is_cloud:
        _cloud(app, settings)
    else:
        _desktop(app, settings)

    dist = settings.frontend_dist_dir
    if (dist / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            if path.startswith("api/"):
                raise HTTPException(404)
            candidate = (dist / path).resolve()
            if path and candidate.is_file() and dist.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")

    return app


def _desktop(app: FastAPI, settings: Settings) -> None:
    """Backtests on this computer, owned by its single local user."""
    app.state.market_store = MarketDataStore(settings.market_data_dir)
    app.state.cloud_transport = cloud_client.http_transport
    app.state.preferences = PreferenceStore(settings.data_dir)
    with app.state.session_factory() as db:
        ensure_local_user(db)
        db.commit()
    if settings.data_download:
        store, factory = app.state.market_store, app.state.session_factory
        app.state.month_fetcher = MonthFetcher(
            store,
            settings.market_data_dir,
            settings.data_dir / "raw" / "exness",
            on_month_ready=lambda _symbol, _month: complete_waiting(factory, store),
        )
        resume_waiting(factory, store, app.state.month_fetcher)
    if settings.auto_worker:
        app.state.auto_worker = Worker(app.state.session_factory, app.state.market_store)
        app.state.auto_worker.start()

    source = settings.update_url or (
        f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest" if UPDATE_REPO else ""
    )
    executable = Path(sys.executable)
    app.state.updater = Updater(
        data_dir=settings.data_dir,
        current=APP_VERSION,
        source_url=source if settings.update_check else "",
        # Only a packaged program can replace itself; from source there is nothing to swap.
        install_dir=executable.parent if is_packaged() else None,
        executable_name=executable.name,
    )
    app.state.updater.start()

    @app.get("/api/v1/app")
    def app_info() -> AppInfo:
        return AppInfo(
            mode="desktop", version=APP_VERSION, user=AppUser(username="local", role="LOCAL")
        )

    #: Set by a second launch of the program; the running copy brings its window forward.
    app.state.show_requested = threading.Event()

    @app.post("/api/v1/app/show", status_code=204)
    def show_window() -> None:
        app.state.show_requested.set()

    app.include_router(auto.router)
    app.include_router(cloud_link.router)
    app.include_router(data.router)
    app.include_router(market.router)
    app.include_router(preferences.router)
    app.include_router(reports.router)
    app.include_router(sessions.router)
    app.include_router(strategy.router)
    app.include_router(trading.router)
    app.include_router(update.router)


def _cloud(app: FastAPI, settings: Settings) -> None:
    """The report service: accounts and uploaded reports. No market data, no backtests,
    and none of the desktop routes, which act as the local user without signing in."""
    with app.state.session_factory() as db:
        try:
            accounts.ensure_admin(db, settings.admin_username, settings.admin_password)
        except AppError as error:
            raise RuntimeError(
                "TACTOVYN_ADMIN_USERNAME / TACTOVYN_ADMIN_PASSWORD cannot be used: the name "
                "needs 3-40 lower-case letters, digits or . _ - and the password at least "
                f"{accounts.MIN_PASSWORD_LENGTH} characters."
            ) from error
        db.commit()

    @app.get("/api/v1/app")
    def app_info(account: OptionalAccountDep) -> AppInfo:
        user = account.user if account else None
        return AppInfo(
            mode="cloud",
            version=APP_VERSION,
            user=AppUser(username=user.username, role=user.role) if user else None,
        )

    app.include_router(cloud.router)
    add_security_headers(app, https=settings.cookie_secure)
    app.add_middleware(BodyLimit, max_bytes=CLOUD_MAX_BODY_BYTES)


app = create_app()
