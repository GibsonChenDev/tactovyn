"""What a session's strategy has reported up to the session's clock.

Nothing here can reveal the future: events carry the moment they became known, and only
those known by the cursor are returned (spec 02 §6, spec 03 §2).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import DbDep, StoreDep, UserDep
from app.application import strategy
from app.domain.market.instrument import InstrumentSpec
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
    #: The timeframes the strategy worked on in this session. Empty in older reports.
    timeframes: list[str] = []
    events: list[StrategyEventOut]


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
        waiting_setups=[
            WaitingSetupOut(**{**setup, "level": str(spec.points_to_price(setup["level"]))})
            for setup in view.waiting_setups
        ],
        pending_swings=[
            PendingSwingOut(
                timeframe=pending.timeframe,
                kind=pending.kind,
                time_utc_ms=pending.time_utc_ms,
                price=str(spec.points_to_price(pending.price)),
            )
            for pending in view.pending_swings
        ],
        events=[event_out(row, spec) for row in view.events],
    )


@router.get("/{session_id}/strategy")
def get_strategy(session_id: str, db: DbDep, store: StoreDep, user: UserDep) -> StrategyOut:
    return strategy_out(strategy.view(db, store, user, session_id))
