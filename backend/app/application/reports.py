"""Reports of one backtest: performance, the risk-reward study, and their CSV files.

Everything is computed from the stored facts of the session (trades, orders, strategy
events) and the immutable ticks, on request. Nothing here can see past the session's
clock: a manual backtest in progress is reported as of its cursor and marked provisional;
an automatic one has a report only once its run has completed.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.application import trading
from app.application.errors import Conflict, Invalid, NotFound
from app.application.sessions import get_session, session_config
from app.domain.analytics import performance, rr
from app.domain.backtesting.config import SessionConfig
from app.domain.backtesting.engine import Engine
from app.domain.backtesting.policy import PolicyRejected, intent_for
from app.domain.market.instrument import InstrumentSpec, get_instrument
from app.domain.strategy.events import StrategyEvent
from app.infrastructure.db.models import (
    BacktestSession,
    EquitySampleRow,
    OrderRow,
    SessionAccount,
    SignalIntent,
    StrategyEventRow,
    TradeRow,
    User,
)
from app.infrastructure.marketdata.reader import MarketDataStore, TickBatch

REPORT_VERSION = "1"
RR_ANALYSIS_VERSION = "1"

Cohort = Literal["SIGNALS", "TRADES"]

_TICK_WINDOW_MS = 6 * 60 * 60 * 1000
#: The curve sent to the screen has at most about this many points. Statistics never use it.
CURVE_BUCKETS = 600
#: Exposure is sampled every minute; a longer silence means nothing was open.
CURVE_PAUSE_MS = 5 * 60 * 1000
MAX_COMPARABLE = 5


def _reportable(db: Session, owner: User, session_id: str) -> BacktestSession:
    session = get_session(db, owner, session_id)
    if session.mode == "AUTO" and session.state != "COMPLETED":
        raise Conflict("自動回測完成後才有報表。", code="REPORT_NOT_READY")
    return session


def observed_until(session: BacktestSession, config: SessionConfig) -> int:
    """No report may use a tick at or after this instant."""
    return min(session.cursor_utc_ms, config.end_exclusive_utc_ms)


def trade_fact(row: TradeRow) -> performance.TradeFact:
    return performance.TradeFact(
        seq=row.seq,
        side="BUY" if row.side == "BUY" else "SELL",
        state=row.state,
        lot_steps=row.lot_steps,
        entry_points=row.entry_points,
        entry_ts_ms=row.entry_ts_ms,
        initial_risk_units=row.initial_risk_units,
        risk_valid=row.risk_valid,
        best_points=row.best_points,
        worst_points=row.worst_points,
        exit_points=row.exit_points,
        exit_ts_ms=row.exit_ts_ms,
        exit_tick_seq=row.exit_tick_seq,
        exit_reason=row.exit_reason,
        pnl_units=row.pnl_units,
    )


def _trades(db: Session, session_id: str) -> list[TradeRow]:
    return list(
        db.scalars(select(TradeRow).where(TradeRow.session_id == session_id).order_by(TradeRow.seq))
    )


def _orders(db: Session, session_id: str) -> list[OrderRow]:
    return list(
        db.scalars(select(OrderRow).where(OrderRow.session_id == session_id).order_by(OrderRow.seq))
    )


def _signals(
    db: Session, session: BacktestSession, config: SessionConfig
) -> list[StrategyEventRow]:
    """Signals that became known inside the period, up to the session's clock. Structure
    found in the warm-up bars before the period is context, not a signal of this backtest."""
    return list(
        db.scalars(
            select(StrategyEventRow)
            .where(
                StrategyEventRow.session_id == session.id,
                StrategyEventRow.type == "SIGNAL_READY",
                StrategyEventRow.detected_at_utc_ms > config.start_utc_ms,
                StrategyEventRow.detected_at_utc_ms <= observed_until(session, config),
            )
            .order_by(StrategyEventRow.detected_at_utc_ms, StrategyEventRow.id)
        )
    )


# ------------------------------------------------------------------ performance


@dataclass(frozen=True, slots=True)
class CurvePoint:
    ts_utc_ms: int
    balance_units: int
    equity_units: int


@dataclass(frozen=True, slots=True)
class SignalCounts:
    total: int
    long: int
    short: int
    #: Automatic backtests: what the execution policy did with the signals.
    ordered: int
    rejected: int
    filled: int
    unfilled: int


@dataclass(frozen=True, slots=True)
class OrderCounts:
    total: int
    filled: int
    pending: int
    cancelled: int
    expired: int


@dataclass(frozen=True, slots=True)
class Comparable:
    session: BacktestSession
    performance: performance.Performance
    max_equity_dd_pct: float


@dataclass(frozen=True, slots=True)
class Report:
    session: BacktestSession
    config: SessionConfig
    spec: InstrumentSpec
    engine: Engine
    #: A manual backtest still in progress: figures are as of the clock and will change.
    provisional: bool
    as_of_utc_ms: int
    performance: performance.Performance
    equity_units: int
    unrealized_units: int
    trades: list[TradeRow]
    orders: dict[int, OrderRow]
    #: SIGNAL_READY event id → setup id, for the trades an execution policy opened.
    setups: dict[str, str | None]
    order_counts: OrderCounts
    signal_counts: SignalCounts
    curve: list[CurvePoint]
    comparable: list[Comparable]


def _curve(db: Session, session: BacktestSession, start_ms: int, initial: int) -> list[CurvePoint]:
    """The equity curve thinned for drawing. Each bucket keeps its first, lowest, highest
    and last equity in time order, so the peaks and troughs on screen are the real ones.
    Samples next to a change of balance or to a pause in exposure are always kept, so a
    trade's close and the flat stretch after it are drawn where they happened."""
    rows = db.execute(
        select(
            EquitySampleRow.ts_utc_ms, EquitySampleRow.balance_units, EquitySampleRow.equity_units
        )
        .where(EquitySampleRow.session_id == session.id)
        .order_by(EquitySampleRow.ts_utc_ms, EquitySampleRow.id)
    ).all()
    keep: set[int] = set()
    for index in range(1, len(rows)):
        before, after = rows[index - 1], rows[index]
        if after[1] != before[1] or after[0] - before[0] > CURVE_PAUSE_MS:
            keep.update((index - 1, index))
    size = max(1, -(-len(rows) // CURVE_BUCKETS))
    for offset in range(0, len(rows), size):
        bucket = range(offset, min(offset + size, len(rows)))
        keep.update(
            (
                bucket[0],
                min(bucket, key=lambda i: rows[i][2]),
                max(bucket, key=lambda i: rows[i][2]),
                bucket[-1],
            )
        )
    points = [CurvePoint(start_ms, initial, initial)]
    points += [CurvePoint(int(rows[i][0]), int(rows[i][1]), int(rows[i][2])) for i in sorted(keep)]
    return points


def _order_counts(orders: list[OrderRow]) -> OrderCounts:
    states = [order.state for order in orders]
    return OrderCounts(
        total=len(states),
        filled=states.count("FILLED"),
        pending=states.count("PENDING"),
        cancelled=states.count("CANCELLED"),
        expired=states.count("EXPIRED_AT_END"),
    )


def _signal_counts(
    db: Session, session: BacktestSession, signals: list[StrategyEventRow], orders: list[OrderRow]
) -> SignalCounts:
    intents = list(db.scalars(select(SignalIntent).where(SignalIntent.session_id == session.id)))
    by_signal = {order.signal_id: order for order in orders if order.signal_id}
    ordered = [intent for intent in intents if intent.outcome == "ORDER"]
    filled = sum(
        1
        for intent in ordered
        if (order := by_signal.get(intent.signal_id)) is not None and order.state == "FILLED"
    )
    return SignalCounts(
        total=len(signals),
        long=sum(1 for signal in signals if signal.direction == "LONG"),
        short=sum(1 for signal in signals if signal.direction == "SHORT"),
        ordered=len(ordered),
        rejected=len(intents) - len(ordered),
        filled=filled,
        unfilled=len(ordered) - filled,
    )


_SAME_CONDITIONS = (
    "symbol",
    "dataset_id",
    "dataset_content_hash",
    "instrument_spec_version",
    "start_utc_ms",
    "end_exclusive_utc_ms",
    "strategy_id",
    "strategy_version",
    "anchor_timeframe",
    "confirm_timeframe",
    "account",
)


def _comparable(db: Session, session: BacktestSession, config: SessionConfig) -> list[Comparable]:
    """Finished backtests of the same owner on exactly the same data, period, strategy and
    account, so a manual result can be read next to the automatic one. Each keeps its own
    account: nothing is ever added together."""
    found: list[Comparable] = []
    candidates = db.scalars(
        select(BacktestSession)
        .where(
            BacktestSession.owner_id == session.owner_id,
            BacktestSession.id != session.id,
            BacktestSession.dataset_id == session.dataset_id,
            BacktestSession.state == "COMPLETED",
        )
        .order_by(BacktestSession.updated_at.desc())
    )
    for other in candidates:
        other_config = session_config(other)
        if any(getattr(other_config, f) != getattr(config, f) for f in _SAME_CONDITIONS):
            continue
        spec = get_instrument(other_config.symbol, other_config.instrument_spec_version)
        facts = [trade_fact(row) for row in _trades(db, other.id)]
        account = db.get(SessionAccount, other.id)
        found.append(
            Comparable(
                other,
                performance.summarize(facts, trading.initial_balance_units(other_config, spec)),
                account.max_equity_dd_pct if account else 0.0,
            )
        )
        if len(found) == MAX_COMPARABLE:
            break
    return found


def report(db: Session, store: MarketDataStore, owner: User, session_id: str) -> Report:
    session = _reportable(db, owner, session_id)
    config = session_config(session)
    if store.get_dataset(config.dataset_id) is None:
        raise NotFound("這個回測使用的資料集已不存在。", code="DATASET_MISSING")
    spec = get_instrument(config.symbol, config.instrument_spec_version)
    engine = trading.load_engine(db, store, session, config)
    trades = _trades(db, session.id)
    orders = _orders(db, session.id)
    signals = _signals(db, session, config)
    initial = trading.initial_balance_units(config, spec)

    quote = engine.account.last_quote
    unrealized = sum(row.end_unrealized_units or 0 for row in trades)
    if quote is not None:
        unrealized += sum(trade.unrealized(quote.bid, quote.ask) for trade in engine.open_trades())
    return Report(
        session=session,
        config=config,
        spec=spec,
        engine=engine,
        provisional=session.state != "COMPLETED",
        as_of_utc_ms=observed_until(session, config),
        performance=performance.summarize([trade_fact(row) for row in trades], initial),
        equity_units=engine.account.balance_units + unrealized,
        unrealized_units=unrealized,
        trades=trades,
        orders={order.seq: order for order in orders},
        setups={signal.event_id: signal.setup_id for signal in signals},
        order_counts=_order_counts(orders),
        signal_counts=_signal_counts(db, session, signals, orders),
        curve=_curve(db, session, config.start_utc_ms, initial),
        comparable=_comparable(db, session, config),
    )


def set_trade_note(
    db: Session, owner: User, session_id: str, trade_seq: int, note: str
) -> TradeRow:
    """A note is the user's own remark. It changes no fact of the trade."""
    session = get_session(db, owner, session_id)
    row = db.scalar(
        select(TradeRow).where(TradeRow.session_id == session.id, TradeRow.seq == trade_seq)
    )
    if row is None:
        raise NotFound("找不到這筆交易。", code="TRADE_NOT_FOUND")
    row.note = note.strip() or None
    db.commit()
    return row


@dataclass(frozen=True, slots=True)
class SessionResult:
    session_id: str
    spec: InstrumentSpec
    closed: int
    net_pnl_units: int
    initial_balance_units: int


def session_results(db: Session, owner: User) -> list[SessionResult]:
    """Realised result of every backtest of the owner, for the list of backtests. An
    automatic backtest that has not completed has no result."""
    sessions = {
        s.id: s
        for s in db.scalars(select(BacktestSession).where(BacktestSession.owner_id == owner.id))
    }
    sums = {
        session_id: (int(count), int(total or 0))
        for session_id, count, total in db.execute(
            select(TradeRow.session_id, func.count(TradeRow.id), func.sum(TradeRow.pnl_units))
            .where(TradeRow.session_id.in_(list(sessions)), TradeRow.state == "CLOSED")
            .group_by(TradeRow.session_id)
        )
    }
    results = []
    for session in sessions.values():
        if session.mode == "AUTO" and session.state != "COMPLETED":
            continue
        config = session_config(session)
        spec = get_instrument(config.symbol, config.instrument_spec_version)
        closed, net = sums.get(session.id, (0, 0))
        results.append(
            SessionResult(
                session.id, spec, closed, net, trading.initial_balance_units(config, spec)
            )
        )
    return results


# ------------------------------------------------------------- risk-reward study


@dataclass(frozen=True, slots=True)
class Grid:
    low: Fraction
    high: Fraction
    step: Fraction
    threshold: Fraction  # 0–1


DEFAULT_GRID = Grid(Fraction(1, 2), Fraction(10), Fraction(1, 2), Fraction(1, 2))


@dataclass(frozen=True, slots=True)
class Excluded:
    key: str
    side: str
    at_utc_ms: int
    reason: str  # NO_FILL_TICK | NO_VALID_SL | INVALID_INITIAL_RISK
    trade_seq: int | None
    signal_id: str | None


@dataclass(frozen=True, slots=True)
class StudyRow:
    result: rr.SampleResult
    #: The account trade behind the sample, when there is one. A signal that no account
    #: trade followed has none and therefore no realised R.
    trade: TradeRow | None
    signal_id: str | None


@dataclass(frozen=True, slots=True)
class Study:
    session: BacktestSession
    config: SessionConfig
    spec: InstrumentSpec
    cohort: Cohort
    grid: Grid
    provisional: bool
    observed_until_utc_ms: int
    #: Everything in the cohort before exclusions.
    total: int
    #: Orders that never filled: they have no entry, so no sample (trade cohort only).
    unfilled_orders: int
    rows: list[StudyRow]
    excluded: list[Excluded]
    targets: list[rr.TargetRow]
    largest_target_meeting: Fraction | None
    best_mean: rr.TargetRow | None


def _first_tick(
    store: MarketDataStore, dataset_id: str, from_ms: int, before_ms: int
) -> tuple[int, int, int, int] | None:
    """The first tick in ``[from, before)``: where an order placed at ``from`` fills."""
    start = from_ms
    while start < before_ms:
        end = min(start + _TICK_WINDOW_MS, before_ms)
        ticks = store.read_ticks(dataset_id, from_utc_ms=start, before_utc_ms=end)
        if len(ticks):
            return (
                int(ticks.ts_utc_ms[0]),
                int(ticks.seq[0]),
                int(ticks.bid[0]),
                int(ticks.ask[0]),
            )
        start = end
    return None


def _chunks(
    store: MarketDataStore, dataset_id: str, from_ms: int, before_ms: int
) -> Iterator[TickBatch]:
    start = from_ms
    while start < before_ms:
        end = min(start + _TICK_WINDOW_MS, before_ms)
        yield store.read_ticks(dataset_id, from_utc_ms=start, before_utc_ms=end)
        start = end


def _signal_event(row: StrategyEventRow) -> StrategyEvent:
    return StrategyEvent(
        event_id=row.event_id,
        type=row.type,  # type: ignore[arg-type]
        timeframe=row.timeframe,
        event_time_utc_ms=row.event_time_utc_ms,
        detected_at_utc_ms=row.detected_at_utc_ms,
        setup_id=row.setup_id,
        direction=row.direction,  # type: ignore[arg-type]
        reason_code=row.reason_code,
        referenced_swings=row.payload["referenced_swings"],
        price_levels=row.payload["price_levels"],
        details=row.payload["details"],
    )


def _signal_samples(
    db: Session,
    store: MarketDataStore,
    session: BacktestSession,
    config: SessionConfig,
    spec: InstrumentSpec,
    until: int,
) -> tuple[list[rr.Sample], list[Excluded], dict[str, TradeRow]]:
    """Cohort A: every signal as its own hypothetical entry under the saved research
    policy: a market order at the signal, filled on the next tick at Bid/Ask. It uses no
    money, so it exists whatever the account could afford or already held."""
    orders = {order.signal_id: order for order in _orders(db, session.id) if order.signal_id}
    trades = {trade.seq: trade for trade in _trades(db, session.id)}
    actual: dict[str, TradeRow] = {}
    samples: list[rr.Sample] = []
    excluded: list[Excluded] = []
    for row in _signals(db, session, config):
        side: rr.Side = "BUY" if row.direction == "LONG" else "SELL"
        at = row.detected_at_utc_ms

        def skip(reason: str, row: StrategyEventRow = row, side: str = side) -> None:
            excluded.append(
                Excluded(row.event_id, side, row.detected_at_utc_ms, reason, None, row.event_id)
            )

        order = orders.get(row.event_id)
        if order is not None and order.trade_seq is not None:
            actual[row.event_id] = trades[order.trade_seq]
        try:
            intent = intent_for(_signal_event(row), config.execution, spec)
        except PolicyRejected:
            skip("NO_VALID_SL")
            continue
        tick = _first_tick(store, config.dataset_id, at, until)
        if tick is None:
            skip("NO_FILL_TICK")
            continue
        ts, seq, bid, ask = tick
        entry = ask if side == "BUY" else bid
        if intent.stop_distance_points is not None:
            sl = entry - intent.stop_distance_points * (1 if side == "BUY" else -1)
        else:
            assert intent.sl_points is not None
            sl = intent.sl_points
        sample = rr.Sample(row.event_id, side, entry, sl, ts, seq)
        if sample.risk_points <= 0:
            skip("NO_VALID_SL")
            continue
        samples.append(sample)
    return samples, excluded, actual


def _trade_samples(
    db: Session, session: BacktestSession
) -> tuple[list[rr.Sample], list[Excluded], dict[str, TradeRow]]:
    """Cohort B: every actual fill with its real entry and initial stop. A trade still
    open at the end is a valid sample; one whose fill gapped past its stop is not."""
    samples: list[rr.Sample] = []
    excluded: list[Excluded] = []
    actual: dict[str, TradeRow] = {}
    for trade in _trades(db, session.id):
        key = str(trade.seq)
        actual[key] = trade
        side: rr.Side = "BUY" if trade.side == "BUY" else "SELL"
        sample = rr.Sample(
            key, side, trade.entry_points, trade.sl_points, trade.entry_ts_ms, trade.entry_tick_seq
        )
        if not trade.risk_valid or trade.initial_risk_units <= 0 or sample.risk_points <= 0:
            excluded.append(
                Excluded(key, side, trade.entry_ts_ms, "INVALID_INITIAL_RISK", trade.seq, None)
            )
            continue
        samples.append(sample)
    return samples, excluded, actual


def study(
    db: Session,
    store: MarketDataStore,
    owner: User,
    session_id: str,
    cohort: Cohort,
    grid: Grid = DEFAULT_GRID,
) -> Study:
    session = _reportable(db, owner, session_id)
    config = session_config(session)
    if store.get_dataset(config.dataset_id) is None:
        raise NotFound("這個回測使用的資料集已不存在。", code="DATASET_MISSING")
    if not 0 < grid.threshold <= 1:
        raise Invalid("目標觸及率必須大於 0%、不超過 100%。", code="INVALID_RR_GRID")
    try:
        targets = rr.target_grid(grid.low, grid.high, grid.step)
    except ValueError as exc:
        raise Invalid(
            f"RR 級距不合理：下界與間距須大於 0、上界不小於下界，最多 {rr.MAX_TARGETS} 個級距。",
            code="INVALID_RR_GRID",
        ) from exc
    spec = get_instrument(config.symbol, config.instrument_spec_version)
    until = observed_until(session, config)

    orders = _orders(db, session.id)
    signal_of_trade = {order.trade_seq: order.signal_id for order in orders if order.trade_seq}
    if cohort == "SIGNALS":
        samples, excluded, actual = _signal_samples(db, store, session, config, spec, until)
        unfilled = 0
    else:
        samples, excluded, actual = _trade_samples(db, session)
        unfilled = sum(1 for order in orders if order.state not in ("FILLED", "PENDING"))

    results = (
        rr.study(
            samples,
            _chunks(store, config.dataset_id, min(s.entry_ts_ms for s in samples), until),
            targets,
        )
        if samples
        else []
    )
    rows = []
    for result in results:
        trade = actual.get(result.sample.key)
        signal_id = (
            result.sample.key
            if cohort == "SIGNALS"
            else (signal_of_trade.get(trade.seq) if trade else None)
        )
        rows.append(StudyRow(result, trade, signal_id))
    table = rr.target_table(results, targets)
    return Study(
        session=session,
        config=config,
        spec=spec,
        cohort=cohort,
        grid=grid,
        provisional=session.state != "COMPLETED",
        observed_until_utc_ms=until,
        total=len(samples) + len(excluded),
        unfilled_orders=unfilled,
        rows=rows,
        excluded=excluded,
        targets=table,
        largest_target_meeting=rr.largest_target_meeting(table, grid.threshold),
        best_mean=rr.best_mean_target(table),
    )
