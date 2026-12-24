"""Running a session's strategy alongside its clock.

The strategy sees exactly the bars that have closed by the session's cursor, oldest
first; when bars of two timeframes close together they arrive in the order the strategy
asks for. Its memory is saved after every step, so the events of a session do not depend
on how the clock was stepped or on restarts (spec 03 §2, tests T03/T04).

Strategies are reached only through ``StrategyRunner``: nothing here knows which strategy
a session runs.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application.errors import NotFound
from app.application.sessions import (
    any_timeframe,
    get_session,
    gives_signals,
    require_data,
    session_config,
    warmup_bars,
)
from app.domain.backtesting.config import SessionConfig
from app.domain.market.instrument import InstrumentSpec, get_instrument
from app.domain.market.timeframe import Timeframe
from app.domain.strategy.events import Bar, StrategyEvent
from app.domain.strategy.runner import PendingSwing, RunnerSettings, StrategyRunner
from app.domain.strategy.runners import build_runner
from app.infrastructure.db.models import BacktestSession, StrategyEventRow, StrategyStateRow, User
from app.infrastructure.marketdata.reader import BarRow, MarketDataStore


@dataclass(frozen=True, slots=True)
class StrategyView:
    session: BacktestSession
    config: SessionConfig
    spec: InstrumentSpec
    warming_up: bool
    waiting_setups: list[dict[str, Any]]
    #: Extremes the strategy is following at the cursor that are not swings yet.
    pending_swings: list[PendingSwing]
    events: list[StrategyEventRow]
    #: False when the strategy only marks structure and never gives a signal.
    gives_signals: bool = True
    #: The timeframes the strategy worked on in this session.
    timeframes: tuple[str, ...] = ()
    #: True when ``structure`` can work out the timeframes that are not in ``timeframes``.
    any_timeframe: bool = False
    #: True when there are more events than were asked for, so ``events`` has none of them.
    events_left_out: bool = False


def build(
    config: SessionConfig, state: dict[str, Any] | None, timeframe: Timeframe | None = None
) -> StrategyRunner:
    """The session's strategy, fresh or continuing from its saved state. ``timeframe`` runs
    a one-timeframe strategy on that one instead of the session's."""
    settings = RunnerSettings(
        anchor_timeframe=(timeframe or config.anchor_timeframe).value,
        confirm_timeframe=(timeframe or config.confirm_timeframe).value,
        start_utc_ms=config.start_utc_ms,
        end_exclusive_utc_ms=config.end_exclusive_utc_ms,
        params=config.strategy_params or {},
    )
    try:
        return build_runner(config.strategy_id, config.strategy_version, settings, state)
    except LookupError:
        raise NotFound("這個策略版本沒有可執行的演算法。", code="STRATEGY_NOT_RUNNABLE") from None


def feeds(strategy: StrategyRunner) -> list[Timeframe]:
    """The timeframes the strategy reads, in its order."""
    return [Timeframe(timeframe) for timeframe in strategy.feeds]


def _bar(row: BarRow) -> Bar:
    return Bar(row.open_utc_ms, row.close_utc_ms, row.open, row.high, row.low, row.close)


def feed(
    strategy: StrategyRunner, bars: Mapping[Timeframe, Sequence[BarRow]]
) -> list[StrategyEvent]:
    """Give the strategy bars of its timeframes in order of close time; bars closing
    together go in the order of ``strategy.feeds``."""
    queue = [
        (row.close_utc_ms, order, timeframe.value, row)
        for order, timeframe in enumerate(feeds(strategy))
        for row in bars.get(timeframe, ())
    ]
    queue.sort(key=lambda item: item[:2])
    events: list[StrategyEvent] = []
    for _, _, timeframe, row in queue:
        events += strategy.on_bar(timeframe, _bar(row))
    return events


def warm_up(
    store: MarketDataStore, config: SessionConfig, strategy: StrategyRunner
) -> list[StrategyEvent]:
    """Feed the history before the start: it builds structure and can start nothing."""
    limit = warmup_bars(config)
    return feed(
        strategy,
        {
            timeframe: store.read_bars(
                config.dataset_id, timeframe, closed_by_utc_ms=config.start_utc_ms, limit=limit
            )
            for timeframe in feeds(strategy)
        },
    )


def event_row(session_id: str, event: StrategyEvent) -> StrategyEventRow:
    return StrategyEventRow(
        session_id=session_id,
        event_id=event.event_id,
        type=event.type,
        timeframe=event.timeframe,
        event_time_utc_ms=event.event_time_utc_ms,
        detected_at_utc_ms=event.detected_at_utc_ms,
        setup_id=event.setup_id,
        direction=event.direction,
        reason_code=event.reason_code,
        payload={
            "referenced_swings": event.referenced_swings,
            "price_levels": event.price_levels,
            "details": event.details,
        },
    )


def sync(
    db: Session,
    store: MarketDataStore,
    session: BacktestSession,
    config: SessionConfig,
    to_utc_ms: int,
) -> tuple[StrategyRunner, list[StrategyEventRow]]:
    """Give the strategy every bar closed by ``to_utc_ms`` that it has not seen yet and
    save what it reports. Returns the strategy and the newly reported events."""
    saved = db.get(StrategyStateRow, session.id)
    events: list[StrategyEvent] = []
    if saved is None:
        strategy = build(config, None)
        events += warm_up(store, config, strategy)
        fed_until = config.start_utc_ms
    else:
        strategy = build(config, saved.state)
        fed_until = saved.fed_until_utc_ms

    target = min(to_utc_ms, config.end_exclusive_utc_ms)
    if saved is not None and target <= fed_until:
        return strategy, []
    if target > fed_until:
        events += feed(
            strategy,
            {
                timeframe: _closed(store, config, timeframe, fed_until, target)
                for timeframe in feeds(strategy)
            },
        )
        fed_until = target

    rows = [event_row(session.id, event) for event in events]
    db.add_all(rows)
    state = strategy.state_json()
    if saved is None:
        db.add(StrategyStateRow(session_id=session.id, fed_until_utc_ms=fed_until, state=state))
    else:
        saved.fed_until_utc_ms = fed_until
        saved.state = state
    db.flush()
    return strategy, rows


def _closed(
    store: MarketDataStore, config: SessionConfig, timeframe: Timeframe, after: int, by: int
) -> list[BarRow]:
    return store.read_bars_closed_between(
        config.dataset_id, timeframe, after_utc_ms=after, closed_by_utc_ms=by
    )


def events_between(
    db: Session,
    session: BacktestSession,
    timeframes: Sequence[str],
    after_utc_ms: int,
    by_utc_ms: int,
) -> list[StrategyEventRow]:
    """Events of ``timeframes`` that became known in ``(after_utc_ms, by_utc_ms]``, in the
    order reported. Older sessions may have stored others than the strategy reads now."""
    return list(
        db.scalars(
            select(StrategyEventRow)
            .where(
                StrategyEventRow.session_id == session.id,
                StrategyEventRow.timeframe.in_(timeframes),
                StrategyEventRow.detected_at_utc_ms > after_utc_ms,
                StrategyEventRow.detected_at_utc_ms <= by_utc_ms,
            )
            .order_by(StrategyEventRow.detected_at_utc_ms, StrategyEventRow.id)
        )
    )


def view_of(
    db: Session,
    store: MarketDataStore,
    session: BacktestSession,
    config: SessionConfig,
    *,
    after_utc_ms: int | None = None,
    max_events: int | None = None,
) -> StrategyView:
    """The strategy at the session's cursor, with the events known by then (only those
    that became known after ``after_utc_ms`` when it is given).

    Years of 1m structure are over 100,000 events. With ``max_events`` a strategy that can
    be asked for any stretch of any timeframe leaves them out when there are more."""
    left_out = False
    if session.mode == "AUTO" and db.get(StrategyStateRow, session.id) is None:
        # Not run yet: show the warm-up structure without storing anything. The run
        # writes the session's events itself, all at once, when it completes.
        strategy = build(config, None)
        events = [event_row(session.id, event) for event in warm_up(store, config, strategy)]
    else:
        strategy, _ = sync(db, store, session, config, session.cursor_utc_ms)
        floor = -(2**62) if after_utc_ms is None else after_utc_ms
        if max_events is not None and any_timeframe(config):
            stored = select(func.count()).where(
                StrategyEventRow.session_id == session.id,
                StrategyEventRow.timeframe.in_(strategy.feeds),
            )
            left_out = (db.scalar(stored) or 0) > max_events
        events = (
            []
            if left_out
            else events_between(db, session, strategy.feeds, floor, session.cursor_utc_ms)
        )
    spec = get_instrument(config.symbol, config.instrument_spec_version)
    return StrategyView(
        session,
        config,
        spec,
        strategy.warming_up(),
        strategy.waiting_setups(),
        strategy.pending_swings(),
        events,
        gives_signals(config),
        strategy.feeds,
        any_timeframe(config),
        left_out,
    )


def view(
    db: Session,
    store: MarketDataStore,
    owner: User,
    session_id: str,
    *,
    max_events: int | None = None,
) -> StrategyView:
    """The strategy as known at the session's cursor. A session that has not been
    stepped yet is warmed up here, so its structure is visible from the first screen."""
    session = get_session(db, owner, session_id)
    config = session_config(session)
    require_data(config, store)
    try:
        return view_of(db, store, session, config, max_events=max_events)
    except IntegrityError:
        # Another request warmed the same session up at the same moment; read its result.
        db.rollback()
        session = get_session(db, owner, session_id)
        return view_of(db, store, session, config, max_events=max_events)
