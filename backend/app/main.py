"""FastAPI application factory."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.deps import ensure_local_user
from app.api.routes import auto, data, market, reports, sessions, strategy, trading
from app.application.auto import Worker
from app.application.errors import AppError
from app.application.market_data import DownloadManager
from app.config import Settings, get_settings
from app.infrastructure.db.engine import make_engine, make_session_factory, run_migrations
from app.infrastructure.marketdata.reader import MarketDataStore


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title="Tactovyn API", version="0.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json"
    )
    app.state.market_store = MarketDataStore(settings.market_data_dir)

    if settings.data_download:
        app.state.download_manager = DownloadManager(
            app.state.market_store,
            settings.market_data_dir,
            settings.data_dir / "raw" / "exness",
        )

    database_url = settings.resolved_database_url
    run_migrations(database_url)
    app.state.session_factory = make_session_factory(make_engine(database_url))
    with app.state.session_factory() as db:
        ensure_local_user(db)
        db.commit()
    if settings.auto_worker:
        app.state.auto_worker = Worker(app.state.session_factory, app.state.market_store)
        app.state.auto_worker.start()

    @app.exception_handler(AppError)
    def app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse({"code": exc.code, "message": exc.message}, status_code=exc.status)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auto.router)
    app.include_router(data.router)
    app.include_router(market.router)
    app.include_router(reports.router)
    app.include_router(sessions.router)
    app.include_router(strategy.router)
    app.include_router(trading.router)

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


app = create_app()
