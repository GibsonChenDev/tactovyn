"""Manual replay: moving a session's clock forward.

The clock only moves forward, always lands on a one-minute boundary, and is the single
limit on what the session may read. A step is defined by the bars of a timeframe, so
"step 1H" from any position ends at the next 1H close; stepping sixty 1m bars across the
same hour ends at the same instant with the same bars (spec 04 §1, test T03).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from sqlalchemy.orm import Session

from app.application import commands, strategy, structure, trading
from app.application.errors import Invalid
from app.application.sessions import any_timeframe, get_session, session_config
from app.domain.backtesting.config import SessionConfig
from app.domain.backtesting.engine import Engine
from app.domain.market.timeframe import Timeframe
from app.infrastructure.db.models import BacktestSession, User
from app.infrastructure.marketdata.reader import BarRow, MarketDataStore

MAX_STEP_COUNT = 500
MAX_VIEW_TIMEFRAMES = 2
ADVANCE = "ADVANCE"


@dataclass(frozen=True, slots=True)
class BarDelta:
    """What became visible on one timeframe because the clock moved."""

    closed: list[BarRow]
    partial: BarRow | None


@dataclass(frozen=True, slots=True)
class AdvanceResult:
    session: BacktestSession
    from_cursor_utc_ms: int
    to_cursor_utc_ms: int
    bars: dict[Timeframe, BarDelta]
    #: The strategy at the new position and the events this step made known.
    strategy: strategy.StrategyView
    #: The same on the timeframes on screen that the strategy does not store.
    structure: dict[Timeframe, structure.Structure]
    #: True when this command id had already been applied and nothing changed now.
    replayed: bool
    #: The account's engine as left by this step (None when the step was a resend).
    engine: Engine | None = None


def _target_cursor(
    store: MarketDataStore,
    dataset_id: str,
    cursor_utc_ms: int,
    end_exclusive_utc_ms: int,
    unit: Timeframe,
    count: int,
) -> int:
    closes = store.bar_closes_after(dataset_id, unit, cursor_utc_ms, count)
    if len(closes) < count:
        return end_exclusive_utc_ms  # the data runs out before the step does
    return min(closes[-1], end_exclusive_utc_ms)


def _delta(
    store: MarketDataStore,
    dataset_id: str,
    timeframes: list[Timeframe],
    from_utc_ms: int,
    to_utc_ms: int,
) -> dict[Timeframe, BarDelta]:
    return {
        timeframe: BarDelta(
            closed=store.read_bars_closed_between(
                dataset_id, timeframe, after_utc_ms=from_utc_ms, closed_by_utc_ms=to_utc_ms
            ),
            partial=store.read_partial_bar(dataset_id, timeframe, to_utc_ms),
        )
        for timeframe in timeframes
    }


def _structure(
    store: MarketDataStore,
    config: SessionConfig,
    timeframes: list[Timeframe],
    from_utc_ms: int,
    to_utc_ms: int,
) -> dict[Timeframe, structure.Structure]:
    """A step longer than one request may ask for leaves a timeframe out; the chart then
    asks for what it shows by itself."""
    if not any_timeframe(config):
        return {}
    return {
        timeframe: structure.between(store, config, timeframe, from_utc_ms, to_utc_ms)
        for timeframe in timeframes
        if timeframe is not config.anchor_timeframe
        and to_utc_ms - from_utc_ms <= structure.MAX_BARS * timeframe.duration_ms
    }


def advance(
    db: Session,
    store: MarketDataStore,
    owner: User,
    session_id: str,
    *,
    command_id: str,
    expected_revision: int,
    unit: Timeframe,
    count: int,
    timeframes: list[Timeframe],
) -> AdvanceResult:
    """Move the clock forward by ``count`` bars of ``unit``.

    Safe to resend: the same ``command_id`` returns the original outcome without moving
    again. ``expected_revision`` rejects a command issued against a stale view, so two
    windows cannot both step the same session from the same position.
    """
    if not 1 <= count <= MAX_STEP_COUNT:
        raise Invalid(f"一次最多前進 {MAX_STEP_COUNT} 根。", code="STEP_COUNT_OUT_OF_RANGE")
    if len(timeframes) > MAX_VIEW_TIMEFRAMES:
        raise Invalid("一次最多查詢兩個週期。", code="TOO_MANY_TIMEFRAMES")
    session = get_session(db, owner, session_id)
    config = session_config(session)
    payload = {"unit": unit.value, "count": count}

    previous = commands.find_applied(db, session, command_id, ADVANCE, payload)
    if previous is not None:
        start, end = int(previous.payload["from"]), previous.cursor_utc_ms
        bars = _delta(store, config.dataset_id, timeframes, start, end)
        known = strategy.view_of(db, store, session, config, after_utc_ms=start)
        known = replace(known, events=[e for e in known.events if e.detected_at_utc_ms <= end])
        others = _structure(store, config, timeframes, start, end)
        return AdvanceResult(session, start, end, bars, known, others, replayed=True)

    commands.require_open_manual_session(session, config, store)
    start = session.cursor_utc_ms
    end = _target_cursor(store, config.dataset_id, start, config.end_exclusive_utc_ms, unit, count)
    completed = end >= config.end_exclusive_utc_ms
    commands.claim_revision(
        db,
        session,
        expected_revision,
        cursor_utc_ms=end,
        state="COMPLETED" if completed else "PAUSED",
    )
    # Every tick of the step reaches the account, whatever the step size (spec 04 §1).
    engine = trading.advance_engine(
        db, store, session, config, from_utc_ms=start, to_utc_ms=end, completed=completed
    )
    # The strategy gets the bars that closed in the step, in the same transaction.
    strategy.sync(db, store, session, config, end)
    commands.record(db, session, command_id, ADVANCE, end, {**payload, "from": start})
    bars = _delta(store, config.dataset_id, timeframes, start, end)
    known = strategy.view_of(db, store, session, config, after_utc_ms=start)
    others = _structure(store, config, timeframes, start, end)
    return AdvanceResult(session, start, end, bars, known, others, replayed=False, engine=engine)
