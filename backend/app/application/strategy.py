"""Running a session's strategy alongside its clock.

The strategy sees exactly the bars that have closed by the session's cursor, oldest
first, the anchor bar before the confirmation bar when both close together. Its memory is
saved after every step, so the events of a session do not depend on how the clock was
stepped or on restarts (spec 03 §2, tests T03/T04).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application.errors import NotFound
from app.application.sessions import WARMUP_TARGET_BARS, get_session, session_config
from app.domain.backtesting.config import SessionConfig
from app.domain.market.instrument import InstrumentSpec, get_instrument
from app.domain.market.timeframe import Timeframe
from app.domain.strategy.events import Bar, StrategyEvent
from app.domain.strategy.mtf_structure_choch import v0_1_0
from app.infrastructure.db.models import BacktestSession, StrategyEventRow, StrategyStateRow, User
from app.infrastructure.marketdata.reader import BarRow, MarketDataStore


@dataclass(frozen=True, slots=True)
class StrategyView:
    session: BacktestSession
    config: SessionConfig
    spec: InstrumentSpec
    warming_up: bool
    waiting_setups: list[dict[str, Any]]
    events: list[StrategyEventRow]


def build(config: SessionConfig, state: v0_1_0.State | None) -> v0_1_0.MtfStructureChoch:
    if (config.strategy_id, config.strategy_version) != (v0_1_0.STRATEGY_ID, v0_1_0.VERSION):
        raise NotFound("這個策略版本沒有可執行的演算法。", code="STRATEGY_NOT_RUNNABLE")
    return v0_1_0.MtfStructureChoch(
        anchor_timeframe=config.anchor_timeframe.value,
        confirm_timeframe=config.confirm_timeframe.value,
        start_utc_ms=config.start_utc_ms,
        end_exclusive_utc_ms=config.end_exclusive_utc_ms,
        state=state,
    )


def _bar(row: BarRow) -> Bar:
    return Bar(row.open_utc_ms, row.close_utc_ms, row.open, row.high, row.low, row.close)


def feed(
    strategy: v0_1_0.MtfStructureChoch, anchor: list[BarRow], confirm: list[BarRow]
) -> list[StrategyEvent]:
    """Both timeframes in order of close time; the anchor bar first on a tie."""
    feed = [(row.close_utc_ms, 0, row) for row in anchor]
    feed += [(row.close_utc_ms, 1, row) for row in confirm]
    feed.sort(key=lambda item: item[:2])
    events: list[StrategyEvent] = []
    for _, role, row in feed:
        bar = _bar(row)
        events += strategy.on_anchor_bar(bar) if role == 0 else strategy.on_confirm_bar(bar)
    return events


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
) -> tuple[v0_1_0.MtfStructureChoch, list[StrategyEventRow]]:
    """Give the strategy every bar closed by ``to_utc_ms`` that it has not seen yet and
    save what it reports. Returns the strategy and the newly reported events."""
    anchor_tf, confirm_tf = config.anchor_timeframe, config.confirm_timeframe
    saved = db.get(StrategyStateRow, session.id)
    events: list[StrategyEvent] = []
    if saved is None:
        strategy = build(config, None)
        # Warm-up: history before the start builds structure and can start nothing.
        warmup = {
            timeframe: store.read_bars(
                config.dataset_id,
                timeframe,
                closed_by_utc_ms=config.start_utc_ms,
                limit=WARMUP_TARGET_BARS,
            )
            for timeframe in (anchor_tf, confirm_tf)
        }
        events += feed(strategy, warmup[anchor_tf], warmup[confirm_tf])
        fed_until = config.start_utc_ms
    else:
        strategy = build(config, v0_1_0.State.from_json(saved.state))
        fed_until = saved.fed_until_utc_ms

    target = min(to_utc_ms, config.end_exclusive_utc_ms)
    if saved is not None and target <= fed_until:
        return strategy, []
    if target > fed_until:
        events += feed(
            strategy,
            _closed(store, config, anchor_tf, fed_until, target),
            _closed(store, config, confirm_tf, fed_until, target),
        )
        fed_until = target

    rows = [event_row(session.id, event) for event in events]
    db.add_all(rows)
    state = strategy.state.to_json()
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
    db: Session, session: BacktestSession, after_utc_ms: int, by_utc_ms: int
) -> list[StrategyEventRow]:
    """Events that became known in ``(after_utc_ms, by_utc_ms]``, in the order reported."""
    return list(
        db.scalars(
            select(StrategyEventRow)
            .where(
                StrategyEventRow.session_id == session.id,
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
) -> StrategyView:
    """The strategy at the session's cursor, with the events known by then (only those
    that became known after ``after_utc_ms`` when it is given)."""
    if session.mode == "AUTO" and db.get(StrategyStateRow, session.id) is None:
        # Not run yet: show the warm-up structure without storing anything. The run
        # writes the session's events itself, all at once, when it completes.
        strategy = build(config, None)
        warmup = [
            store.read_bars(
                config.dataset_id,
                timeframe,
                closed_by_utc_ms=config.start_utc_ms,
                limit=WARMUP_TARGET_BARS,
            )
            for timeframe in (config.anchor_timeframe, config.confirm_timeframe)
        ]
        events = [event_row(session.id, event) for event in feed(strategy, *warmup)]
    else:
        strategy, _ = sync(db, store, session, config, session.cursor_utc_ms)
        floor = -(2**62) if after_utc_ms is None else after_utc_ms
        events = events_between(db, session, floor, session.cursor_utc_ms)
    spec = get_instrument(config.symbol, config.instrument_spec_version)
    return StrategyView(
        session, config, spec, strategy.warming_up(), strategy.waiting_setups(), events
    )


def view(db: Session, store: MarketDataStore, owner: User, session_id: str) -> StrategyView:
    """The strategy as known at the session's cursor. A session that has not been
    stepped yet is warmed up here, so its structure is visible from the first screen."""
    session = get_session(db, owner, session_id)
    config = session_config(session)
    if store.get_dataset(config.dataset_id) is None:
        raise NotFound("這個回測使用的資料集已不存在。", code="DATASET_MISSING")
    try:
        return view_of(db, store, session, config)
    except IntegrityError:
        # Another request warmed the same session up at the same moment; read its result.
        db.rollback()
        session = get_session(db, owner, session_id)
        return view_of(db, store, session, config)
