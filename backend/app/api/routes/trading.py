"""Acting on a manual session: stepping the clock, and its account, orders and trades.

Money and prices leave the API as decimal strings; the engine's integer units never do.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import DbDep, StoreDep, UserDep
from app.api.routes.sessions import SessionOut, session_out
from app.api.routes.strategy import StrategyOut, StructureOut, strategy_out, structure_out
from app.api.schemas import BarOut
from app.application import replay, trading
from app.application.errors import Invalid
from app.domain.backtesting.engine import Preview, money_quantum
from app.domain.market.instrument import InstrumentSpec, get_instrument
from app.domain.market.timeframe import Timeframe
from app.infrastructure.db.models import OrderRow, TradeRow
from app.infrastructure.marketdata.reader import MarketDataStore

router = APIRouter(prefix="/api/v1/sessions", tags=["trading"])

CommandId = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class OrderDraftBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    side: Literal["BUY", "SELL"]
    type: Literal["MARKET", "LIMIT"]
    limit_price: Decimal | None = Field(default=None, gt=0, max_digits=18)
    sl_price: Decimal = Field(gt=0, max_digits=18)
    tp_price: Decimal = Field(gt=0, max_digits=18)
    #: Leave empty to use the largest size the risk budget allows.
    lots: Decimal | None = Field(default=None, gt=0, max_digits=12)

    def draft(self) -> trading.OrderDraft:
        return trading.OrderDraft(
            side=self.side,
            type=self.type,
            limit_price=self.limit_price if self.type == "LIMIT" else None,
            sl_price=self.sl_price,
            tp_price=self.tp_price,
            lots=self.lots,
        )


class SubmitOrderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command_id: str = CommandId
    expected_revision: int = Field(ge=0)
    order: OrderDraftBody


class CommandBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command_id: str = CommandId
    expected_revision: int = Field(ge=0)


class QuoteOut(BaseModel):
    ts_utc_ms: int
    bid: str
    ask: str
    spread_pips: str


class AccountOut(BaseModel):
    currency: str
    balance: str
    equity: str
    used_margin: str
    free_margin: str
    #: Planned loss if every open trade hit its stop, and its share of the balance.
    open_risk: str
    open_risk_pct: str | None
    risk_pct: str
    risk_budget: str
    leverage: int
    max_equity_drawdown: str
    max_equity_drawdown_pct: float
    max_balance_drawdown: str
    max_balance_drawdown_pct: float
    #: Equity is not positive: existing exits still run, nothing new can be opened.
    new_exposure_blocked: bool


class OrderOut(BaseModel):
    id: int
    side: str
    type: str
    state: str
    reason: str | None
    lots: str
    limit_price: str | None
    sl_price: str
    tp_price: str
    expected_entry_price: str
    ref_bid: str
    ref_ask: str
    planned_risk: str
    submitted_at_ms: int
    resolved_at_ms: int | None
    trade_id: int | None
    #: MANUAL, or AUTO for an order the execution policy placed for ``signal_id``.
    source: str
    signal_id: str | None


class TradeOut(BaseModel):
    id: int
    order_id: int
    side: str
    state: str
    lots: str
    entry_price: str
    entry_ts_ms: int
    sl_price: str
    tp_price: str
    margin: str
    initial_risk: str | None  # None when the fill gapped past its own stop
    close_requested: bool
    exit_price: str | None
    exit_ts_ms: int | None
    exit_reason: str | None
    pnl: str | None
    pips: str | None
    r_multiple: str | None
    #: Open trades only: result if closed at the current quote.
    unrealized_pnl: str | None
    #: Trades left open at the end of the period: last quote and the result it implies.
    end_price: str | None
    end_unrealized_pnl: str | None


class TradingOut(BaseModel):
    quote: QuoteOut | None
    account: AccountOut
    orders: list[OrderOut]
    trades: list[TradeOut]


class TradingResponse(BaseModel):
    session: SessionOut
    trading: TradingOut
    replayed: bool = False


class PreviewOut(BaseModel):
    expected_entry_price: str
    stop_pips: str
    target_pips: str
    reward_to_risk: str
    risk_budget: str
    max_lots: str
    lots: str
    planned_risk: str
    planned_reward: str
    margin: str
    free_margin: str
    free_margin_after: str
    #: Planned loss of open trades plus this order, and its share of the balance.
    open_risk_after: str
    open_risk_after_pct: str | None


class RejectionOut(BaseModel):
    code: str
    message: str


class PreviewResponse(BaseModel):
    quote: QuoteOut | None
    preview: PreviewOut | None
    rejection: RejectionOut | None


class _Format:
    """Engine integers → the decimal strings of the API."""

    def __init__(self, spec: InstrumentSpec) -> None:
        self.spec = spec
        self.quantum: Decimal = money_quantum(spec)

    def money(self, units: int) -> str:
        return str((Decimal(units) * self.quantum).quantize(self.quantum))

    def price(self, points: int) -> str:
        return str(self.spec.points_to_price(points))

    def pips(self, points: int) -> str:
        pips = Decimal(points) * self.spec.tick_size / self.spec.pip_size
        return str(pips.quantize(Decimal("0.1")))

    def lots(self, steps: int) -> str:
        return str((Decimal(steps) * self.spec.volume_step).quantize(self.spec.volume_step))

    def pct(self, part: int, whole: int) -> str | None:
        if whole <= 0:
            return None
        return str((Decimal(part) * 100 / Decimal(whole)).quantize(Decimal("0.01")))


def _quote(view: trading.TradingView, fmt: _Format) -> QuoteOut | None:
    quote = view.engine.account.last_quote
    if quote is None:
        return None
    return QuoteOut(
        ts_utc_ms=quote.ts_utc_ms,
        bid=fmt.price(quote.bid),
        ask=fmt.price(quote.ask),
        spread_pips=fmt.pips(quote.ask - quote.bid),
    )


def _order(row: OrderRow, fmt: _Format) -> OrderOut:
    return OrderOut(
        id=row.seq,
        side=row.side,
        type=row.type,
        state=row.state,
        reason=row.reason,
        lots=fmt.lots(row.lot_steps),
        limit_price=None if row.limit_points is None else fmt.price(row.limit_points),
        sl_price=fmt.price(row.sl_points),
        tp_price=fmt.price(row.tp_points),
        expected_entry_price=fmt.price(row.expected_entry_points),
        ref_bid=fmt.price(row.ref_bid),
        ref_ask=fmt.price(row.ref_ask),
        planned_risk=fmt.money(row.planned_risk_units),
        submitted_at_ms=row.submitted_at_ms,
        resolved_at_ms=row.resolved_at_ms,
        trade_id=row.trade_seq,
        source=row.source,
        signal_id=row.signal_id,
    )


def _trade(row: TradeRow, view: trading.TradingView, fmt: _Format) -> TradeOut:
    direction = 1 if row.side == "BUY" else -1
    quote = view.engine.account.last_quote
    unrealized = None
    if row.state == "OPEN" and quote is not None:
        mark = quote.bid if row.side == "BUY" else quote.ask
        unrealized = fmt.money((mark - row.entry_points) * direction * row.lot_steps)
    pips = r_multiple = None
    if row.exit_points is not None and row.pnl_units is not None:
        pips = fmt.pips((row.exit_points - row.entry_points) * direction)
        if row.risk_valid and row.initial_risk_units > 0:
            r_multiple = str(
                (Decimal(row.pnl_units) / Decimal(row.initial_risk_units)).quantize(Decimal("0.01"))
            )
    return TradeOut(
        id=row.seq,
        order_id=row.order_seq,
        side=row.side,
        state=row.state,
        lots=fmt.lots(row.lot_steps),
        entry_price=fmt.price(row.entry_points),
        entry_ts_ms=row.entry_ts_ms,
        sl_price=fmt.price(row.sl_points),
        tp_price=fmt.price(row.tp_points),
        margin=fmt.money(row.margin_units),
        initial_risk=fmt.money(row.initial_risk_units) if row.risk_valid else None,
        close_requested=row.close_requested_seq is not None,
        exit_price=None if row.exit_points is None else fmt.price(row.exit_points),
        exit_ts_ms=row.exit_ts_ms,
        exit_reason=row.exit_reason,
        pnl=None if row.pnl_units is None else fmt.money(row.pnl_units),
        pips=pips,
        r_multiple=r_multiple,
        unrealized_pnl=unrealized,
        end_price=None if row.end_points is None else fmt.price(row.end_points),
        end_unrealized_pnl=None
        if row.end_unrealized_units is None
        else fmt.money(row.end_unrealized_units),
    )


def trading_out(view: trading.TradingView) -> TradingOut:
    fmt = _Format(view.spec)
    engine = view.engine
    account = engine.account
    quote = account.last_quote
    equity = (
        engine.equity_units(quote.bid, quote.ask) if quote is not None else account.balance_units
    ) + view.end_unrealized_units
    used = engine.used_margin_units()
    open_risk = engine.open_risk_units()
    budget = int(max(account.balance_units, 0) * engine.risk_pct / 100)
    return TradingOut(
        quote=_quote(view, fmt),
        account=AccountOut(
            currency=view.spec.quote_currency,
            balance=fmt.money(account.balance_units),
            equity=fmt.money(equity),
            used_margin=fmt.money(used),
            free_margin=fmt.money(equity - used),
            open_risk=fmt.money(open_risk),
            open_risk_pct=fmt.pct(open_risk, account.balance_units),
            risk_pct=str(Decimal(engine.risk_pct.numerator) / Decimal(engine.risk_pct.denominator)),
            risk_budget=fmt.money(budget),
            leverage=engine.leverage,
            max_equity_drawdown=fmt.money(account.max_equity_dd_units),
            max_equity_drawdown_pct=account.max_equity_dd_pct,
            max_balance_drawdown=fmt.money(account.max_balance_dd_units),
            max_balance_drawdown_pct=account.max_balance_dd_pct,
            new_exposure_blocked=equity <= 0,
        ),
        orders=[_order(row, fmt) for row in view.orders],
        trades=[_trade(row, view, fmt) for row in view.trades],
    )


def _response(view: trading.TradingView, store: MarketDataStore) -> TradingResponse:
    return TradingResponse(
        session=session_out(view.session, store),
        trading=trading_out(view),
        replayed=view.replayed,
    )


def _preview(preview: Preview, view: trading.TradingView, fmt: _Format) -> PreviewOut:
    open_risk_after = preview.open_risk_units + preview.planned_risk_units
    return PreviewOut(
        expected_entry_price=fmt.price(preview.expected_entry_points),
        stop_pips=fmt.pips(preview.stop_points),
        target_pips=fmt.pips(preview.target_points),
        reward_to_risk=str(
            (Decimal(preview.target_points) / Decimal(preview.stop_points)).quantize(
                Decimal("0.01")
            )
        ),
        risk_budget=fmt.money(int(preview.risk_budget_units)),
        max_lots=fmt.lots(min(preview.max_lot_steps, view.engine.max_steps)),
        lots=fmt.lots(preview.lot_steps),
        planned_risk=fmt.money(preview.planned_risk_units),
        planned_reward=fmt.money(preview.planned_reward_units),
        margin=fmt.money(preview.margin_units),
        free_margin=fmt.money(preview.free_margin_units),
        free_margin_after=fmt.money(preview.free_margin_units - preview.margin_units),
        open_risk_after=fmt.money(open_risk_after),
        open_risk_after_pct=fmt.pct(open_risk_after, view.engine.account.balance_units),
    )


@router.get("/{session_id}/trading")
def get_trading(session_id: str, db: DbDep, store: StoreDep, user: UserDep) -> TradingResponse:
    return _response(trading.view(db, store, user, session_id), store)


@router.post("/{session_id}/orders/preview")
def preview_order(
    session_id: str, body: OrderDraftBody, db: DbDep, store: StoreDep, user: UserDep
) -> PreviewResponse:
    """Size and check an order without placing it. Never changes anything."""
    try:
        view, preview, rejection = trading.preview_order(db, store, user, session_id, body.draft())
    except Invalid as invalid:
        view = trading.view(db, store, user, session_id)
        fmt = _Format(view.spec)
        return PreviewResponse(
            quote=_quote(view, fmt),
            preview=None,
            rejection=RejectionOut(code=invalid.code, message=invalid.message),
        )
    fmt = _Format(view.spec)
    return PreviewResponse(
        quote=_quote(view, fmt),
        preview=_preview(preview, view, fmt) if preview else None,
        rejection=RejectionOut(code=rejection.code, message=rejection.message)
        if rejection
        else None,
    )


@router.post("/{session_id}/orders", status_code=201)
def submit_order(
    session_id: str, body: SubmitOrderBody, db: DbDep, store: StoreDep, user: UserDep
) -> TradingResponse:
    view = trading.submit_order(
        db,
        store,
        user,
        session_id,
        command_id=body.command_id,
        expected_revision=body.expected_revision,
        draft=body.order.draft(),
    )
    return _response(view, store)


@router.post("/{session_id}/orders/{order_id}/cancel")
def cancel_order(
    session_id: str, order_id: int, body: CommandBody, db: DbDep, store: StoreDep, user: UserDep
) -> TradingResponse:
    view = trading.cancel_order(
        db,
        store,
        user,
        session_id,
        command_id=body.command_id,
        expected_revision=body.expected_revision,
        order_seq=order_id,
    )
    return _response(view, store)


@router.post("/{session_id}/trades/{trade_id}/close")
def close_trade(
    session_id: str, trade_id: int, body: CommandBody, db: DbDep, store: StoreDep, user: UserDep
) -> TradingResponse:
    view = trading.close_trade(
        db,
        store,
        user,
        session_id,
        command_id=body.command_id,
        expected_revision=body.expected_revision,
        trade_seq=trade_id,
    )
    return _response(view, store)


class AdvanceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command_id: str = CommandId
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
    trading: TradingOut
    #: The strategy at the new position; ``events`` holds only what this step made known.
    strategy: StrategyOut
    #: What this step made known on the requested timeframes the strategy does not store.
    structure: dict[str, StructureOut]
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
        session=session_out(result.session, store),
        trading=trading_out(trading.view_of(db, store, result.session, result.engine)),
        strategy=strategy_out(result.strategy),
        structure={
            timeframe.value: structure_out(session_id, found, spec)
            for timeframe, found in result.structure.items()
        },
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
