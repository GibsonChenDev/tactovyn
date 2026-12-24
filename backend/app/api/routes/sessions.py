from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import DbDep, FetcherDep, StoreDep, UserDep
from app.api.schemas import BarOut, BarsPage
from app.application import sessions as use_cases
from app.application.errors import Invalid
from app.application.market_data import MonthFetcher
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


class DataStatusOut(BaseModel):
    """Whether the session's market data is all on this computer.

    PENDING: months are still being downloaded; the session cannot be replayed yet, and an
    automatic run waits in the queue. FAILED: a month could not be fetched (``error``)."""

    state: Literal["READY", "PENDING", "FAILED"]
    months: int
    months_ready: int
    month: str | None
    phase: str | None
    bytes_done: int | None
    bytes_total: int | None
    error: str | None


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
    data: DataStatusOut


def session_out(
    session: BacktestSession, store: MarketDataStore, fetcher: MonthFetcher | None = None
) -> SessionOut:
    status = use_cases.data_status(session, store, fetcher)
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
        data=DataStatusOut(
            state=status.state,
            months=status.months,
            months_ready=status.months_ready,
            month=status.month,
            phase=status.phase,
            bytes_done=status.bytes_done,
            bytes_total=status.bytes_total,
            error=status.error,
        ),
    )


@router.post("", status_code=201)
def create_session(
    body: CreateSessionBody, db: DbDep, store: StoreDep, user: UserDep, fetcher: FetcherDep
) -> SessionOut:
    session = use_cases.create_session(
        db, store, user, body.command_id, body.request, fetcher=fetcher
    )
    return session_out(session, store, fetcher)


@router.get("")
def list_sessions(
    db: DbDep, store: StoreDep, user: UserDep, fetcher: FetcherDep
) -> list[SessionOut]:
    sessions = use_cases.list_sessions(db, user)
    for session in sessions:
        use_cases.complete_data(db, store, session)
    return [session_out(session, store, fetcher) for session in sessions]


@router.get("/{session_id}")
def get_session(
    session_id: str, db: DbDep, store: StoreDep, user: UserDep, fetcher: FetcherDep
) -> SessionOut:
    session = use_cases.get_session(db, user, session_id)
    use_cases.complete_data(db, store, session)
    return session_out(session, store, fetcher)


@router.delete("/{session_id}", status_code=204)
def delete_session(session_id: str, db: DbDep, user: UserDep) -> None:
    use_cases.delete_session(db, user, session_id)


@router.post("/{session_id}/data/retry")
def retry_data(
    session_id: str, db: DbDep, store: StoreDep, user: UserDep, fetcher: FetcherDep
) -> SessionOut:
    """Ask again for the months a session is missing, ahead of everything else queued."""
    session = use_cases.get_session(db, user, session_id)
    use_cases.retry_data(db, store, fetcher, session)
    return session_out(session, store, fetcher)


@router.get("/{session_id}/bars")
def session_bars(
    session_id: str,
    timeframe: Timeframe,
    db: DbDep,
    store: StoreDep,
    user: UserDep,
    before: Annotated[int | None, Query(description="UTC ms; bars opening before")] = None,
    after: Annotated[int | None, Query(description="UTC ms; bars opening after")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_BARS_PER_REQUEST)] = 1000,
) -> BarsPage:
    """The newest bars, the ones just before a moment, or the ones just after it."""
    if before is not None and after is not None:
        raise Invalid("before 與 after 只能擇一。", code="BEFORE_AND_AFTER")
    session = use_cases.get_session(db, user, session_id)
    config = use_cases.session_config(session)
    spec = get_instrument(config.symbol, config.instrument_spec_version)
    rows = use_cases.read_session_bars(
        session, store, timeframe, before_utc_ms=before, after_utc_ms=after, limit=limit + 1
    )
    has_more = len(rows) > limit
    rows = rows[:limit] if after is not None else rows[-limit:]
    # The forming bar belongs after the newest closed one, so only the page that ends with
    # that one carries it.
    newest = before is None and not (after is not None and has_more)
    partial = (
        store.read_partial_bar(
            config.dataset_id,
            timeframe,
            min(session.cursor_utc_ms, config.end_exclusive_utc_ms),
        )
        if newest
        else None
    )
    return BarsPage(
        dataset_id=config.dataset_id,
        timeframe=timeframe.value,
        bars=[BarOut.from_row(row, spec) for row in rows],
        has_more=has_more,
        partial=BarOut.from_row(partial, spec) if partial else None,
        cursor_utc_ms=session.cursor_utc_ms,
    )


# A brush stroke needs many points; the workspace thins it out and stops at the same number.
MAX_DRAWING_POINTS = 1000


class DrawingPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp: int
    value: float


class DrawingStyle(BaseModel):
    """A drawing's own look; anything left out uses the theme's default."""

    model_config = ConfigDict(extra="forbid")

    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    width: float | None = Field(default=None, ge=0.5, le=8)
    dash: Literal["solid", "dashed", "dotted"] | None = None
    fontSize: int | None = Field(default=None, ge=8, le=64)


class Drawing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64)
    symbol: str = Field(max_length=16)
    chartId: Literal["anchor", "confirm"]
    overlay: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z]+$")
    points: list[DrawingPoint] = Field(min_length=1, max_length=MAX_DRAWING_POINTS)
    style: DrawingStyle | None = None
    text: str | None = Field(default=None, max_length=500)
    locked: bool | None = None


class DrawingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    drawings: list[Drawing]


@router.get("/{session_id}/drawings", response_model_exclude_none=True)
def get_drawings(session_id: str, db: DbDep, user: UserDep) -> DrawingsBody:
    session = use_cases.get_session(db, user, session_id)
    return DrawingsBody.model_validate({"drawings": use_cases.get_drawings(db, session)})


@router.put("/{session_id}/drawings", response_model_exclude_none=True)
def put_drawings(session_id: str, body: DrawingsBody, db: DbDep, user: UserDep) -> DrawingsBody:
    session = use_cases.get_session(db, user, session_id)
    use_cases.put_drawings(db, session, [d.model_dump(exclude_none=True) for d in body.drawings])
    return body
