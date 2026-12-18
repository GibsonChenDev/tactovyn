"""FastAPI application factory."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.deps import StoreDep, ensure_local_user
from app.api.routes import market, sessions
from app.api.schemas import BarOut, BarsPage
from app.application.errors import AppError
from app.config import Settings, get_settings
from app.domain.market.instrument import get_instrument
from app.domain.market.timeframe import Timeframe
from app.infrastructure.db.engine import make_engine, make_session_factory, run_migrations
from app.infrastructure.marketdata.reader import MarketDataStore

MAX_BARS_PER_REQUEST = 2000


def _poc_router() -> APIRouter:
    """M0 chart prototype only. Enabled by TACTOVYN_ENABLE_POC_API; see Settings."""
    router = APIRouter(prefix="/api/v1/poc", tags=["poc"])

    @router.get("/bars")
    def bars(
        store: StoreDep,
        dataset_id: str,
        timeframe: Timeframe,
        before: Annotated[int | None, Query(description="UTC ms; bars opening before")] = None,
        limit: Annotated[int, Query(ge=1, le=MAX_BARS_PER_REQUEST)] = 1000,
    ) -> BarsPage:
        manifest = store.get_dataset(dataset_id)
        if manifest is None:
            raise HTTPException(404, "dataset not found")
        spec = get_instrument(manifest.symbol, manifest.instrument_spec_version)
        rows = store.read_bars(dataset_id, timeframe, before_utc_ms=before, limit=limit + 1)
        has_more = len(rows) > limit
        rows = rows[-limit:]
        return BarsPage(
            dataset_id=dataset_id,
            timeframe=timeframe.value,
            bars=[BarOut.from_row(row, spec) for row in rows],
            has_more=has_more,
        )

    return router


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title="Tactovyn API", version="0.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json"
    )
    app.state.market_store = MarketDataStore(settings.market_data_dir)

    database_url = settings.resolved_database_url
    run_migrations(database_url)
    app.state.session_factory = make_session_factory(make_engine(database_url))
    with app.state.session_factory() as db:
        ensure_local_user(db)
        db.commit()

    @app.exception_handler(AppError)
    def app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse({"code": exc.code, "message": exc.message}, status_code=exc.status)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(market.router)
    app.include_router(sessions.router)
    if settings.enable_poc_api:
        app.include_router(_poc_router())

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
