from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.api.deps import FetcherDep, StoreDep
from app.api.schemas import DatasetOut, InstrumentOut
from app.domain.market.instrument import SUPPORTED_SYMBOLS, list_instruments
from app.domain.strategy.registry import list_strategies

router = APIRouter(prefix="/api/v1")


class RuleSectionOut(BaseModel):
    title: str
    items: list[str]


class StrategyParameterOut(BaseModel):
    name: str
    value: str
    note: str


class StrategyOut(BaseModel):
    id: str
    version: str
    display_name: str
    status: str
    summary: str
    rules_ref: str
    original_text: list[str]
    rules: list[RuleSectionOut]
    parameters: list[StrategyParameterOut]
    engine_ready: bool


@router.get("/instruments")
def instruments(fetcher: FetcherDep) -> list[InstrumentOut]:
    today = fetcher.today() if fetcher else dt.datetime.now(dt.UTC).date()
    return [InstrumentOut.from_spec(spec, today) for spec in list_instruments()]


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
            original_text=list(s.original_text),
            rules=[RuleSectionOut(title=r.title, items=list(r.items)) for r in s.rules],
            parameters=[
                StrategyParameterOut(name=p.name, value=p.value, note=p.note) for p in s.parameters
            ],
            engine_ready=s.engine_ready,
        )
        for s in list_strategies()
    ]
