from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import DbDep, StoreDep, UserDep
from app.api.schemas import BarOut, BarsPage
from app.application import replay
from app.application import sessions as use_cases
from app.domain.backtesting.config import SessionConfig, SessionRequest
from app.domain.market.instrument import get_instrument
from app.domain.market.timeframe import Timeframe
from app.infrastructure.db.models import BacktestSession
from app.infrastructure.marketdata.reader import MarketDataStore

router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])

MAX_BARS_PER_REQUEST = 2000


class CreateSessionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    request: SessionRequest


class NoticeOut(BaseModel):
    code: str
    detail: dict[str, Any]


class SessionOut(BaseModel):
    id: str
    name: str
    mode: str
    symbol: str
    dataset_id: str
    state: str
    cursor_utc_ms: int
    revision: int
    config: SessionConfig
    config_hash: str
    created_at: dt.datetime
    updated_at: dt.datetime
    notices: list[NoticeOut]


def _out(session: BacktestSession, store: MarketDataStore) -> SessionOut:
    return SessionOut(
        id=session.id,
        name=session.name,
        mode=session.mode,
        symbol=session.symbol,
        dataset_id=session.dataset_id,
        state=session.state,
        cursor_utc_ms=session.cursor_utc_ms,
        revision=session.revision,
        config=use_cases.session_config(session),
        config_hash=session.config_hash,
        created_at=session.created_at,
        updated_at=session.updated_at,
        notices=[
            NoticeOut(code=n.code, detail=n.detail)
            for n in use_cases.session_notices(session, store)
        ],
    )


@router.post("", status_code=201)
def create_session(
    body: CreateSessionBody, db: DbDep, store: StoreDep, user: UserDep
) -> SessionOut:
    session = use_cases.create_session(db, store, user, body.command_id, body.request)
    return _out(session, store)


@router.get("")
def list_sessions(db: DbDep, store: StoreDep, user: UserDep) -> list[SessionOut]:
    return [_out(session, store) for session in use_cases.list_sessions(db, user)]


@router.get("/{session_id}")
def get_session(session_id: str, db: DbDep, store: StoreDep, user: UserDep) -> SessionOut:
    return _out(use_cases.get_session(db, user, session_id), store)


@router.get("/{session_id}/bars")
def session_bars(
    session_id: str,
    timeframe: Timeframe,
    db: DbDep,
    store: StoreDep,
    user: UserDep,
    before: Annotated[int | None, Query(description="UTC ms; bars opening before")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_BARS_PER_REQUEST)] = 1000,
) -> BarsPage:
    session = use_cases.get_session(db, user, session_id)
    config = use_cases.session_config(session)
    spec = get_instrument(config.symbol, config.instrument_spec_version)
    rows = use_cases.read_session_bars(
        session, store, timeframe, before_utc_ms=before, limit=limit + 1
    )
    has_more = len(rows) > limit
    # The forming bar belongs after the newest closed one, so only the latest page carries it.
    partial = (
        store.read_partial_bar(
            config.dataset_id,
            timeframe,
            min(session.cursor_utc_ms, config.end_exclusive_utc_ms),
        )
        if before is None
        else None
    )
    return BarsPage(
        dataset_id=config.dataset_id,
        timeframe=timeframe.value,
        bars=[BarOut.from_row(row, spec) for row in rows[-limit:]],
        has_more=has_more,
        partial=BarOut.from_row(partial, spec) if partial else None,
        cursor_utc_ms=session.cursor_utc_ms,
    )


class AdvanceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    expected_revision: int = Field(ge=0)
    #: The step is measured in bars of this timeframe.
    unit: Timeframe = Timeframe.M1
    count: int = Field(default=1, ge=1, le=replay.MAX_STEP_COUNT)
    #: Timeframes on screen; the response carries what became visible on each.
    timeframes: list[Timeframe] = Field(default_factory=list, max_length=2)


class BarDeltaOut(BaseModel):
    closed: list[BarOut]
    partial: BarOut | None


class AdvanceOut(BaseModel):
    session: SessionOut
    from_cursor_utc_ms: int
    to_cursor_utc_ms: int
    bars: dict[str, BarDeltaOut]
    replayed: bool


@router.post("/{session_id}/advance")
def advance_session(
    session_id: str, body: AdvanceBody, db: DbDep, store: StoreDep, user: UserDep
) -> AdvanceOut:
    result = replay.advance(
        db,
        store,
        user,
        session_id,
        command_id=body.command_id,
        expected_revision=body.expected_revision,
        unit=body.unit,
        count=body.count,
        timeframes=list(dict.fromkeys(body.timeframes)),
    )
    spec = get_instrument(result.session.symbol, result.session.config["instrument_spec_version"])
    return AdvanceOut(
        session=_out(result.session, store),
        from_cursor_utc_ms=result.from_cursor_utc_ms,
        to_cursor_utc_ms=result.to_cursor_utc_ms,
        bars={
            timeframe.value: BarDeltaOut(
                closed=[BarOut.from_row(row, spec) for row in delta.closed],
                partial=BarOut.from_row(delta.partial, spec) if delta.partial else None,
            )
            for timeframe, delta in result.bars.items()
        },
        replayed=result.replayed,
    )


class DrawingPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp: int
    value: float


class Drawing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64)
    symbol: str = Field(max_length=16)
    chartId: Literal["anchor", "confirm"]
    overlay: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z]+$")
    points: list[DrawingPoint] = Field(min_length=1, max_length=8)


class DrawingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    drawings: list[Drawing]


@router.get("/{session_id}/drawings")
def get_drawings(session_id: str, db: DbDep, user: UserDep) -> DrawingsBody:
    session = use_cases.get_session(db, user, session_id)
    return DrawingsBody.model_validate({"drawings": use_cases.get_drawings(db, session)})


@router.put("/{session_id}/drawings")
def put_drawings(session_id: str, body: DrawingsBody, db: DbDep, user: UserDep) -> DrawingsBody:
    session = use_cases.get_session(db, user, session_id)
    use_cases.put_drawings(db, session, [d.model_dump() for d in body.drawings])
    return body
