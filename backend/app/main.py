"""FastAPI application factory."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.schemas import BarOut, BarsPage, DatasetOut, InstrumentOut
from app.config import Settings, get_settings
from app.domain.market.instrument import SUPPORTED_SYMBOLS, get_instrument, list_instruments
from app.domain.market.timeframe import Timeframe
from app.infrastructure.marketdata.reader import MarketDataStore

MAX_BARS_PER_REQUEST = 2000


def get_store(request: Request) -> MarketDataStore:
    store: MarketDataStore = request.app.state.market_store
    return store


StoreDep = Annotated[MarketDataStore, Depends(get_store)]


def _core_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/instruments")
    def instruments() -> list[InstrumentOut]:
        return [InstrumentOut.from_spec(spec) for spec in list_instruments()]

    @router.get("/datasets")
    def datasets(store: StoreDep, symbol: str | None = None) -> list[DatasetOut]:
        if symbol is not None and symbol not in SUPPORTED_SYMBOLS:
            raise HTTPException(422, f"unsupported symbol: {symbol}")
        return [DatasetOut.from_manifest(m) for m in store.list_datasets(symbol)]

    return router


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

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(_core_router())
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
