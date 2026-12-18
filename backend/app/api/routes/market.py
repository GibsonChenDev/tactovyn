from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.api.deps import StoreDep
from app.api.schemas import DatasetOut, InstrumentOut
from app.domain.market.instrument import SUPPORTED_SYMBOLS, list_instruments
from app.domain.strategy.registry import list_strategies

router = APIRouter(prefix="/api/v1")


class StrategyOut(BaseModel):
    id: str
    version: str
    display_name: str
    status: str
    summary: str
    rules_ref: str


@router.get("/instruments")
def instruments() -> list[InstrumentOut]:
    return [InstrumentOut.from_spec(spec) for spec in list_instruments()]


@router.get("/datasets")
def datasets(store: StoreDep, symbol: str | None = None) -> list[DatasetOut]:
    if symbol is not None and symbol not in SUPPORTED_SYMBOLS:
        raise HTTPException(422, f"unsupported symbol: {symbol}")
    return [DatasetOut.from_manifest(m) for m in store.list_datasets(symbol)]


@router.get("/strategies")
def strategies() -> list[StrategyOut]:
    return [
        StrategyOut(
            id=s.id,
            version=s.version,
            display_name=s.display_name,
            status=s.status,
            summary=s.summary,
            rules_ref=s.rules_ref,
        )
        for s in list_strategies()
    ]
