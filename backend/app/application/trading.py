"""Simulated trading inside a session: the account, orders and trades.

This layer loads the execution engine's state from the database, lets the engine apply
ticks or a command, and stores what changed. All trading rules live in the engine
(``app.domain.backtesting.engine``); nothing here decides a price or a fill.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from decimal import Decimal
from fractions import Fraction
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.application import commands
from app.application.errors import Invalid
from app.application.sessions import get_session, require_data, session_config
from app.domain.backtesting.config import SessionConfig
from app.domain.backtesting.engine import (
    Account,
    Bracket,
    Engine,
    EngineState,
    Order,
    OrderRejected,
    Preview,
    Quote,
    Trade,
    money_quantum,
)
from app.domain.market.instrument import InstrumentSpec, get_instrument
from app.infrastructure.db.models import (
    BacktestSession,
    EquitySampleRow,
    OrderRow,
    SessionAccount,
    TradeRow,
    User,
)
from app.infrastructure.marketdata.reader import MarketDataStore

SUBMIT_ORDER = "SUBMIT_ORDER"
CANCEL_ORDER = "CANCEL_ORDER"
CLOSE_TRADE = "CLOSE_TRADE"

# Ticks are read in windows of this length so a long step never loads months at once.
_TICK_WINDOW_MS = 6 * 60 * 60 * 1000
MAX_ROWS = 500

_ACCOUNT_FIELDS = [f.name for f in fields(Account) if f.name != "last_quote"]
_ORDER_FIELDS = [f.name for f in fields(Order)]
_TRADE_FIELDS = [f.name for f in fields(Trade)]


@dataclass(frozen=True, slots=True)
class OrderDraft:
    side: Literal["BUY", "SELL"]
    type: Literal["MARKET", "LIMIT"]
    limit_price: Decimal | None
    sl_price: Decimal
    tp_price: Decimal
    lots: Decimal | None

    def payload(self) -> dict[str, Any]:
        return {
            "side": self.side,
            "type": self.type,
            "limit_price": None if self.limit_price is None else str(self.limit_price),
            "sl_price": str(self.sl_price),
            "tp_price": str(self.tp_price),
            "lots": None if self.lots is None else str(self.lots),
        }


@dataclass(frozen=True, slots=True)
class TradingView:
    """Everything the workspace shows about the account at the session's clock."""

    session: BacktestSession
    spec: InstrumentSpec
    engine: Engine
    orders: list[OrderRow]
    trades: list[TradeRow]
    #: True when this command id had already been applied and nothing changed now.
    replayed: bool = False
    #: Unrealised result of trades left open when the period ended. They are no longer
    #: live positions of the engine, but they are still part of the account's equity.
    end_unrealized_units: int = 0


def initial_balance_units(config: SessionConfig, spec: InstrumentSpec) -> int:
    # Whole money units; a fraction of a unit (below 0.01 USD on EURUSD) is dropped.
    return int(config.account.initial_balance / money_quantum(spec))


def load_engine(
    db: Session,
    store: MarketDataStore,
    session: BacktestSession,
    config: SessionConfig,
    cursor_utc_ms: int | None = None,
) -> Engine:
    """The engine as of the session's clock: account, open trades and pending orders."""
    spec = get_instrument(config.symbol, config.instrument_spec_version)
    row = db.get(SessionAccount, session.id)
    if row is None:
        start = initial_balance_units(config, spec)
        account = Account(balance_units=start, peak_equity_units=start, peak_balance_units=start)
        state = EngineState(account)
    else:
        account = Account(**{name: getattr(row, name) for name in _ACCOUNT_FIELDS})
        state = EngineState(
            account, next_command_seq=row.next_command_seq, next_trade_seq=row.next_trade_seq
        )
        for order_row in db.scalars(
            select(OrderRow).where(OrderRow.session_id == session.id, OrderRow.state == "PENDING")
        ):
            values = {name: getattr(order_row, name) for name in _ORDER_FIELDS}
            values["bracket"] = Bracket(**values["bracket"]) if values["bracket"] else None
            state.orders[order_row.seq] = Order(**values)
        for trade_row in db.scalars(
            select(TradeRow).where(TradeRow.session_id == session.id, TradeRow.state == "OPEN")
        ):
            state.trades[trade_row.seq] = Trade(
                **{name: getattr(trade_row, name) for name in _TRADE_FIELDS}
            )
    # The quote known at the clock: the last tick strictly before it.
    cursor = session.cursor_utc_ms if cursor_utc_ms is None else cursor_utc_ms
    account.last_quote = quote_at(store, config, cursor)
    return Engine(
        spec,
        risk_pct=Fraction(config.account.risk_pct),
        leverage=config.account.leverage,
        state=state,
    )


def save_engine(db: Session, session: BacktestSession, engine: Engine) -> None:
    row = db.get(SessionAccount, session.id)
    if row is None:
        row = SessionAccount(session_id=session.id)
        db.add(row)
    for name in _ACCOUNT_FIELDS:
        setattr(row, name, getattr(engine.account, name))
    row.next_command_seq = engine.state.next_command_seq
    row.next_trade_seq = engine.state.next_trade_seq

    _upsert(db, session.id, OrderRow, _ORDER_FIELDS, engine.touched_orders)
    _upsert(db, session.id, TradeRow, _TRADE_FIELDS, engine.touched_trades)
    db.add_all(
        EquitySampleRow(
            session_id=session.id,
            ts_utc_ms=s.ts_utc_ms,
            balance_units=s.balance_units,
            equity_units=s.equity_units,
        )
        for s in engine.samples
    )
    db.flush()


def _upsert(
    db: Session, session_id: str, model: Any, names: list[str], touched: dict[int, Any]
) -> None:
    if not touched:
        return
    existing = {
        row.seq: row
        for row in db.scalars(
            select(model).where(model.session_id == session_id, model.seq.in_(list(touched)))
        )
    }
    for seq, item in touched.items():
        target = existing.get(seq)
        if target is None:
            target = model(session_id=session_id)
            db.add(target)
        for name in names:
            value = getattr(item, name)
            setattr(target, name, asdict(value) if isinstance(value, Bracket) else value)


def advance_engine(
    db: Session,
    store: MarketDataStore,
    session: BacktestSession,
    config: SessionConfig,
    *,
    from_utc_ms: int,
    to_utc_ms: int,
    completed: bool,
) -> Engine:
    """Apply every tick in ``[from, to)`` to the session's account (spec 04 §1).

    Called by the replay step after it has claimed the session's next revision. Fast
    replay does not skip fills: the ticks are the same whatever the step size. When the
    period ends, orders that never filled expire and open trades are marked, not closed.
    """
    engine = load_engine(db, store, session, config, from_utc_ms)
    if engine.has_work():
        feed_ticks(store, config, engine, from_utc_ms, to_utc_ms)
        if completed:
            engine.finish(config.end_exclusive_utc_ms)
        save_engine(db, session, engine)
    # The engine stops reading once nothing is open, so take the quote at the new clock.
    engine.account.last_quote = quote_at(store, config, to_utc_ms)
    return engine


def feed_ticks(
    store: MarketDataStore,
    config: SessionConfig,
    engine: Engine,
    from_utc_ms: int,
    to_utc_ms: int,
) -> None:
    """Give the engine every tick in ``[from, to)``. Manual steps and automatic runs both
    come through here, so there is one way ticks reach an account."""
    window_start = from_utc_ms
    while window_start < to_utc_ms and engine.has_work():
        window_end = min(window_start + _TICK_WINDOW_MS, to_utc_ms)
        ticks = store.read_ticks(
            config.dataset_id, from_utc_ms=window_start, before_utc_ms=window_end
        )
        if len(ticks):
            engine.process(ticks.ts_utc_ms, ticks.seq, ticks.bid, ticks.ask)
        window_start = window_end


def quote_at(store: MarketDataStore, config: SessionConfig, utc_ms: int) -> Quote | None:
    tick = store.last_tick_before(config.dataset_id, utc_ms)
    return Quote(tick.ts_utc_ms, tick.seq, tick.bid, tick.ask) if tick else None


def _view(
    db: Session,
    store: MarketDataStore,
    session: BacktestSession,
    config: SessionConfig,
    *,
    replayed: bool = False,
    engine: Engine | None = None,
) -> TradingView:
    engine = engine or load_engine(db, store, session, config)
    orders = list(
        db.scalars(
            select(OrderRow)
            .where(OrderRow.session_id == session.id)
            .order_by(OrderRow.seq.desc())
            .limit(MAX_ROWS)
        )
    )
    trades = list(
        db.scalars(
            select(TradeRow)
            .where(TradeRow.session_id == session.id)
            .order_by(TradeRow.seq.desc())
            .limit(MAX_ROWS)
        )
    )
    left_open = db.scalar(
        select(func.sum(TradeRow.end_unrealized_units)).where(
            TradeRow.session_id == session.id, TradeRow.state == "OPEN_AT_BACKTEST_END"
        )
    )
    return TradingView(session, engine.spec, engine, orders, trades, replayed, int(left_open or 0))


def view(db: Session, store: MarketDataStore, owner: User, session_id: str) -> TradingView:
    session = get_session(db, owner, session_id)
    config = session_config(session)
    require_data(config, store)
    return _view(db, store, session, config)


def view_of(
    db: Session, store: MarketDataStore, session: BacktestSession, engine: Engine | None = None
) -> TradingView:
    """The view after a step. ``engine`` is the one the step just ran, when there is one."""
    return _view(db, store, session, session_config(session), engine=engine)


def _to_points(spec: InstrumentSpec, price: Decimal, field: str) -> int:
    try:
        return spec.price_to_points(price)
    except ValueError:
        raise Invalid(
            f"價格必須是 {spec.tick_size} 的整數倍。", code=f"{field}_OFF_TICK_GRID"
        ) from None


def _engine_arguments(spec: InstrumentSpec, draft: OrderDraft) -> dict[str, Any]:
    lot_steps: int | None = None
    if draft.lots is not None:
        steps = draft.lots / spec.volume_step
        if steps != steps.to_integral_value():
            raise Invalid(f"手數必須是 {spec.volume_step} 的整數倍。", code="LOTS_OFF_STEP")
        lot_steps = int(steps)
    return {
        "side": draft.side,
        "type": draft.type,
        "limit_points": None
        if draft.limit_price is None or draft.type == "MARKET"
        else _to_points(spec, draft.limit_price, "LIMIT"),
        "sl_points": _to_points(spec, draft.sl_price, "SL"),
        "tp_points": _to_points(spec, draft.tp_price, "TP"),
        "lot_steps": lot_steps,
    }


def preview_order(
    db: Session, store: MarketDataStore, owner: User, session_id: str, draft: OrderDraft
) -> tuple[TradingView, Preview | None, OrderRejected | None]:
    """Size and check an order without placing it. Uses only the quote known at the clock."""
    current = view(db, store, owner, session_id)
    try:
        preview = current.engine.preview(**_engine_arguments(current.spec, draft))
    except OrderRejected as rejection:
        return current, None, rejection
    return current, preview, None


def _run_command(
    db: Session,
    store: MarketDataStore,
    owner: User,
    session_id: str,
    *,
    command_id: str,
    expected_revision: int,
    kind: str,
    payload: dict[str, Any],
    apply: Any,
) -> TradingView:
    session = get_session(db, owner, session_id)
    config = session_config(session)
    if commands.find_applied(db, session, command_id, kind, payload) is not None:
        return _view(db, store, session, config, replayed=True)
    commands.require_open_manual_session(session, config, store)
    # Orders are placed while paused: the clock does not move, only the revision does.
    commands.claim_revision(
        db, session, expected_revision, cursor_utc_ms=session.cursor_utc_ms, state=session.state
    )
    engine = load_engine(db, store, session, config)
    try:
        apply(engine)
    except OrderRejected as rejection:
        db.rollback()
        raise Invalid(rejection.message, code=rejection.code) from None
    save_engine(db, session, engine)
    commands.record(db, session, command_id, kind, session.cursor_utc_ms, payload)
    return _view(db, store, session, config)


def submit_order(
    db: Session,
    store: MarketDataStore,
    owner: User,
    session_id: str,
    *,
    command_id: str,
    expected_revision: int,
    draft: OrderDraft,
) -> TradingView:
    """Place an order. It is accepted as pending and can fill only on a later tick."""
    session = get_session(db, owner, session_id)
    spec = get_instrument(session.symbol, session.config["instrument_spec_version"])
    arguments = _engine_arguments(spec, draft)
    return _run_command(
        db,
        store,
        owner,
        session_id,
        command_id=command_id,
        expected_revision=expected_revision,
        kind=SUBMIT_ORDER,
        payload=draft.payload(),
        apply=lambda engine: engine.submit_order(at_ms=session.cursor_utc_ms, **arguments),
    )


def cancel_order(
    db: Session,
    store: MarketDataStore,
    owner: User,
    session_id: str,
    *,
    command_id: str,
    expected_revision: int,
    order_seq: int,
) -> TradingView:
    session = get_session(db, owner, session_id)
    return _run_command(
        db,
        store,
        owner,
        session_id,
        command_id=command_id,
        expected_revision=expected_revision,
        kind=CANCEL_ORDER,
        payload={"order": order_seq},
        apply=lambda engine: engine.cancel_order(order_seq, at_ms=session.cursor_utc_ms),
    )


def close_trade(
    db: Session,
    store: MarketDataStore,
    owner: User,
    session_id: str,
    *,
    command_id: str,
    expected_revision: int,
    trade_seq: int,
) -> TradingView:
    """Ask for a trade to be closed. It closes on the next tick, at that tick's price."""
    return _run_command(
        db,
        store,
        owner,
        session_id,
        command_id=command_id,
        expected_revision=expected_revision,
        kind=CLOSE_TRADE,
        payload={"trade": trade_seq},
        apply=lambda engine: engine.request_close(trade_seq),
    )
