"""What a session's strategy has reported up to the session's clock.

Nothing here can reveal the future: events carry the moment they became known, and only
those known by the cursor are returned (spec 02 §6, spec 03 §2).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.api.deps import DbDep, StoreDep, UserDep
from app.application import strategy, structure
from app.domain.market.instrument import InstrumentSpec
from app.domain.market.timeframe import Timeframe
from app.domain.strategy.runner import PendingSwing
from app.infrastructure.db.models import StrategyEventRow

router = APIRouter(prefix="/api/v1/sessions", tags=["strategy"])


class SwingOut(BaseModel):
    kind: str
    time_utc_ms: int
    price: str
    confirmed_at_utc_ms: int


class PendingSwingOut(BaseModel):
    """An extreme the strategy is following that is not a swing yet: it can still move."""

    timeframe: str
    kind: str
    time_utc_ms: int
    price: str


class StrategyEventOut(BaseModel):
    id: str
    type: str
    timeframe: str
    event_time_utc_ms: int
    detected_at_utc_ms: int
    setup_id: str | None
    direction: str | None
    reason_code: str
    swings: dict[str, SwingOut]
    levels: dict[str, str]
    details: dict[str, Any]


class WaitingSetupOut(BaseModel):
    setup_id: str
    direction: str
    created_at_utc_ms: int
    level: str
    anchor_bars_waited: int
    anchor_bars_left: int


class StrategyOut(BaseModel):
    strategy_id: str
    strategy_version: str
    strategy_status: str
    anchor_timeframe: str
    confirm_timeframe: str
    cursor_utc_ms: int
    #: True until both timeframes have the two highs and two lows the rules compare.
    warming_up: bool
    waiting_setups: list[WaitingSetupOut]
    #: As of ``cursor_utc_ms``. Shown as provisional; never part of ``events``.
    #: Empty in reports uploaded before strategies reported it.
    pending_swings: list[PendingSwingOut] = []
    #: False when this version only marks structure and never gives a signal.
    gives_signals: bool = True
    #: The timeframes of ``events``. Empty in older reports.
    timeframes: list[str] = []
    #: True when ``/structure`` gives the strategy's structure on every other timeframe.
    any_timeframe: bool = False
    #: True when there are more events than ``max_events``: ``events`` is empty, and
    #: ``/structure`` gives them a stretch at a time.
    events_left_out: bool = False
    events: list[StrategyEventOut]


class StructureOut(BaseModel):
    """The strategy's structure on one timeframe in a stretch of time."""

    timeframe: str
    from_utc_ms: int
    #: As far as this answer reaches: the end asked for, or the replay position before it.
    known_until_utc_ms: int
    #: What became known after ``from_utc_ms`` and by ``known_until_utc_ms``.
    events: list[StrategyEventOut]
    #: As of ``known_until_utc_ms``. Provisional; never part of ``events``.
    pending_swings: list[PendingSwingOut]
    #: False when there are no bars before ``from_utc_ms``.
    has_older: bool


def event_out(row: StrategyEventRow, spec: InstrumentSpec) -> StrategyEventOut:
    payload = row.payload
    return StrategyEventOut(
        id=row.event_id,
        type=row.type,
        timeframe=row.timeframe,
        event_time_utc_ms=row.event_time_utc_ms,
        detected_at_utc_ms=row.detected_at_utc_ms,
        setup_id=row.setup_id,
        direction=row.direction,
        reason_code=row.reason_code,
        swings={
            name: SwingOut(
                kind=swing["kind"],
                time_utc_ms=swing["time_utc_ms"],
                price=str(spec.points_to_price(swing["price"])),
                confirmed_at_utc_ms=swing["confirmed_at_utc_ms"],
            )
            for name, swing in payload["referenced_swings"].items()
        },
        levels={
            name: str(spec.points_to_price(points))
            for name, points in payload["price_levels"].items()
        },
        details=payload["details"],
    )


def _pending_out(pending: PendingSwing, spec: InstrumentSpec) -> PendingSwingOut:
    return PendingSwingOut(
        timeframe=pending.timeframe,
        kind=pending.kind,
        time_utc_ms=pending.time_utc_ms,
        price=str(spec.points_to_price(pending.price)),
    )


def structure_out(
    session_id: str, found: structure.Structure, spec: InstrumentSpec
) -> StructureOut:
    return StructureOut(
        timeframe=found.timeframe.value,
        from_utc_ms=found.from_utc_ms,
        known_until_utc_ms=found.to_utc_ms,
        events=[event_out(strategy.event_row(session_id, e), spec) for e in found.events],
        pending_swings=[_pending_out(pending, spec) for pending in found.pending_swings],
        has_older=found.has_older,
    )


def strategy_out(view: strategy.StrategyView) -> StrategyOut:
    config, spec = view.config, view.spec
    return StrategyOut(
        strategy_id=config.strategy_id,
        strategy_version=config.strategy_version,
        strategy_status=config.strategy_status,
        anchor_timeframe=config.anchor_timeframe.value,
        confirm_timeframe=config.confirm_timeframe.value,
        cursor_utc_ms=view.session.cursor_utc_ms,
        warming_up=view.warming_up,
        gives_signals=view.gives_signals,
        timeframes=list(view.timeframes),
        any_timeframe=view.any_timeframe,
        events_left_out=view.events_left_out,
        waiting_setups=[
            WaitingSetupOut(**{**setup, "level": str(spec.points_to_price(setup["level"]))})
            for setup in view.waiting_setups
        ],
        pending_swings=[_pending_out(pending, spec) for pending in view.pending_swings],
        events=[event_out(row, spec) for row in view.events],
    )


@router.get("/{session_id}/strategy")
def get_strategy(
    session_id: str,
    db: DbDep,
    store: StoreDep,
    user: UserDep,
    max_events: Annotated[int | None, Query(ge=0)] = None,
) -> StrategyOut:
    return strategy_out(strategy.view(db, store, user, session_id, max_events=max_events))


@router.get("/{session_id}/structure")
def get_structure(
    session_id: str,
    timeframe: Timeframe,
    after: Annotated[int, Query(ge=0, description="UTC ms; what became known after")],
    by: Annotated[int, Query(ge=0, description="UTC ms; what became known by")],
    db: DbDep,
    store: StoreDep,
    user: UserDep,
) -> StructureOut:
    """Structure of a timeframe the backtest did not store, worked out for this request."""
    view = structure.view(db, store, user, session_id, timeframe, after, by)
    return structure_out(session_id, view.structure, view.spec)
