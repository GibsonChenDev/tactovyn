"""The execution engine: orders, fills, exits, account and drawdown on Bid/Ask ticks.

One engine serves manual replay and automatic backtests (spec 04 §1). It is pure: it
holds state, is fed ticks in order and mutates only that state. The same ticks and the
same commands give the same result however the ticks are split into batches.

Units
-----
Prices are integer *points* (multiples of the instrument tick size). Volume is an integer
number of *lot steps*. Money is an integer number of *money units*, where one unit is the
value of one point on one lot step (``tick_size × contract_size × volume_step``: 0.01 USD
for EURUSD, 0.001 USD for XAUUSD). With these units profit is simply
``points × lot_steps``, so every amount is exact integer arithmetic.

Order of events on one tick (spec 04 §1)
----------------------------------------
1. Trades already open are checked for stop-loss, then take-profit, in trade order.
2. Pending commands are handled in the order they were submitted: market orders fill,
   limit orders fill if reached, manual closes close. Every fill is checked for margin
   and, once filled, for its own stop-loss/take-profit against the same tick.
3. Equity, drawdown and each open trade's price extremes are updated.

Between such ticks nothing can happen, so those stretches are scanned with array
operations instead of one tick at a time. That is an optimisation of the same rules, not
a second set of rules; the tests replay random scenarios against a plain tick-by-tick
reference and require identical results.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray

from app.domain.market.instrument import InstrumentSpec

Side = Literal["BUY", "SELL"]
OrderType = Literal["MARKET", "LIMIT"]
OrderState = Literal["PENDING", "FILLED", "CANCELLED", "REJECTED", "EXPIRED_AT_END"]
TradeState = Literal["OPEN", "CLOSED", "OPEN_AT_BACKTEST_END"]
ExitReason = Literal["SL", "TP", "MANUAL"]

IntArray = NDArray[np.int64]
_SCAN_BLOCK = 65_536


class OrderRejected(Exception):
    """A command the engine will not accept. ``code`` is stable; ``message`` is for people."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class Quote:
    ts_utc_ms: int
    seq: int
    bid: int
    ask: int


@dataclass(frozen=True, slots=True)
class Bracket:
    """Stop and target taken from the actual fill, for orders an execution policy places
    from a strategy signal (spec 03 §4, spec 04 §2). Manual orders have none: their
    prices are absolute and never move.

    * ``stop_distance_points`` set: the stop is that far from the fill (fixed-pips stop).
      ``None``: the stop is the order's absolute ``sl_points`` (structure stop).
    * The target is ``rr`` times the actual fill-to-stop distance, rounded away from the
      entry to the tick grid.
    """

    stop_distance_points: int | None
    rr_num: int
    rr_den: int

    def target_points(self, stop_points: int) -> int:
        return math.ceil(Fraction(stop_points * self.rr_num, self.rr_den))


@dataclass(slots=True)
class Order:
    seq: int  # position in the session's command order; also the order's id
    side: Side
    type: OrderType
    limit_points: int | None
    sl_points: int
    tp_points: int
    lot_steps: int
    state: OrderState
    submitted_at_ms: int
    ref_bid: int
    ref_ask: int
    expected_entry_points: int
    balance_at_submit_units: int
    planned_risk_units: int
    source: str = "MANUAL"
    signal_id: str | None = None
    reason: str | None = None
    resolved_at_ms: int | None = None
    trade_seq: int | None = None
    #: Only for policy orders; until the fill ``sl_points``/``tp_points`` are the levels
    #: expected from the reference quote.
    bracket: Bracket | None = None


@dataclass(slots=True)
class Trade:
    seq: int
    order_seq: int
    side: Side
    lot_steps: int
    entry_points: int
    entry_ts_ms: int
    entry_tick_seq: int
    sl_points: int
    tp_points: int
    margin_units: int
    #: Directional distance from the fill to the stop, times volume. Not positive when the
    #: market gapped through the stop before the fill; then ``risk_valid`` is False.
    initial_risk_units: int
    risk_valid: bool
    #: Best and worst executable exit price seen while open (Bid for longs, Ask for shorts).
    best_points: int
    worst_points: int
    state: TradeState = "OPEN"
    close_requested_seq: int | None = None
    exit_points: int | None = None
    exit_ts_ms: int | None = None
    exit_tick_seq: int | None = None
    exit_reason: ExitReason | None = None
    pnl_units: int | None = None
    #: Only for OPEN_AT_BACKTEST_END: the last quote of the session and the result if it
    #: had been closed there. It was not closed; these are for information (spec 04 §4).
    end_points: int | None = None
    end_unrealized_units: int | None = None

    def unrealized(self, bid: int, ask: int) -> int:
        if self.side == "BUY":
            return (bid - self.entry_points) * self.lot_steps
        return (self.entry_points - ask) * self.lot_steps


@dataclass(slots=True)
class Account:
    balance_units: int
    peak_equity_units: int
    max_equity_dd_units: int = 0
    max_equity_dd_pct: float = 0.0
    peak_balance_units: int = 0
    max_balance_dd_units: int = 0
    max_balance_dd_pct: float = 0.0
    last_quote: Quote | None = None


@dataclass(slots=True)
class EngineState:
    account: Account
    next_command_seq: int = 1
    next_trade_seq: int = 1
    #: Every order and trade the engine still needs: pending orders and open trades.
    orders: dict[int, Order] = field(default_factory=dict)
    trades: dict[int, Trade] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Preview:
    """What an order would be if submitted now. All amounts follow spec 04 §2."""

    side: Side
    type: OrderType
    expected_entry_points: int
    sl_points: int
    tp_points: int
    stop_points: int
    target_points: int
    risk_budget_units: Fraction
    max_lot_steps: int
    lot_steps: int
    planned_risk_units: int
    planned_reward_units: int
    margin_units: int
    free_margin_units: int
    equity_units: int
    open_risk_units: int


@dataclass(frozen=True, slots=True)
class EquitySample:
    ts_utc_ms: int
    balance_units: int
    equity_units: int


def money_quantum(spec: InstrumentSpec) -> Any:
    """Value in quote currency of one money unit (see module docstring)."""
    return (spec.tick_size * spec.contract_size * spec.volume_step).normalize()


def new_state(initial_balance_units: int) -> EngineState:
    return EngineState(
        Account(
            balance_units=initial_balance_units,
            peak_equity_units=initial_balance_units,
            peak_balance_units=initial_balance_units,
        )
    )


def _first_true(condition: Any, values: IntArray, start: int) -> int:
    """Index of the first element from ``start`` for which ``condition`` holds, else len."""
    n = len(values)
    for block in range(start, n, _SCAN_BLOCK):
        mask = condition(values[block : block + _SCAN_BLOCK])
        hit = int(mask.argmax())
        if mask[hit]:
            return block + hit
    return n


class Engine:
    def __init__(
        self,
        spec: InstrumentSpec,
        *,
        risk_pct: Fraction,
        leverage: int,
        state: EngineState,
    ) -> None:
        self.spec = spec
        self.risk_pct = risk_pct
        self.leverage = leverage
        self.state = state
        self.min_steps = int(spec.volume_min / spec.volume_step)
        self.max_steps = int(spec.volume_max / spec.volume_step)
        #: Orders and trades changed since construction, for the caller to persist.
        self.touched_orders: dict[int, Order] = {}
        self.touched_trades: dict[int, Trade] = {}
        self.events: list[dict[str, Any]] = []
        self.samples: list[EquitySample] = []

    # ------------------------------------------------------------------ account

    @property
    def account(self) -> Account:
        return self.state.account

    def open_trades(self) -> list[Trade]:
        return sorted(
            (t for t in self.state.trades.values() if t.state == "OPEN"), key=lambda t: t.seq
        )

    def pending_orders(self) -> list[Order]:
        return sorted(
            (o for o in self.state.orders.values() if o.state == "PENDING"), key=lambda o: o.seq
        )

    def used_margin_units(self) -> int:
        return sum(t.margin_units for t in self.open_trades())

    def equity_units(self, bid: int, ask: int) -> int:
        return self.account.balance_units + sum(t.unrealized(bid, ask) for t in self.open_trades())

    def open_risk_units(self) -> int:
        """Planned loss if every open trade hit its stop (0 for trades with no valid risk)."""
        return sum(max(t.initial_risk_units, 0) for t in self.open_trades())

    def has_work(self) -> bool:
        """False when ticks cannot change anything: no open trade and no pending order."""
        return bool(self.open_trades() or self.pending_orders())

    # ----------------------------------------------------------------- commands

    def _margin_units(self, lot_steps: int, entry_points: int) -> int:
        # lots × contract × price / leverage, expressed in money units, rounded up.
        return math.ceil(Fraction(lot_steps * entry_points, self.leverage))

    def preview(
        self,
        *,
        side: Side,
        type: OrderType,
        limit_points: int | None,
        sl_points: int,
        tp_points: int,
        lot_steps: int | None = None,
    ) -> Preview:
        """Validate an order against what is known now and size it. Raises OrderRejected."""
        quote = self.account.last_quote
        if quote is None:
            raise OrderRejected("NO_QUOTE", "還沒有任何報價，請先讓回放前進。")
        if type == "LIMIT":
            if limit_points is None or limit_points <= 0:
                raise OrderRejected("LIMIT_PRICE_REQUIRED", "限價單需要填入限價。")
            if side == "BUY" and limit_points >= quote.ask:
                raise OrderRejected("LIMIT_NOT_BELOW_ASK", "買入限價必須低於目前的 Ask。")
            if side == "SELL" and limit_points <= quote.bid:
                raise OrderRejected("LIMIT_NOT_ABOVE_BID", "賣出限價必須高於目前的 Bid。")
            entry = limit_points
        else:
            limit_points = None
            entry = quote.ask if side == "BUY" else quote.bid
        if sl_points <= 0 or tp_points <= 0:
            raise OrderRejected("SL_TP_REQUIRED", "停損與停利都必須填入。")
        direction = 1 if side == "BUY" else -1
        stop_points = (entry - sl_points) * direction
        target_points = (tp_points - entry) * direction
        if stop_points <= 0:
            raise OrderRejected(
                "SL_WRONG_SIDE",
                "買單的停損必須低於進場價。" if side == "BUY" else "賣單的停損必須高於進場價。",
            )
        if target_points <= 0:
            raise OrderRejected(
                "TP_WRONG_SIDE",
                "買單的停利必須高於進場價。" if side == "BUY" else "賣單的停利必須低於進場價。",
            )
        equity = self.equity_units(quote.bid, quote.ask)
        if equity <= 0:
            raise OrderRejected("EQUITY_NOT_POSITIVE", "淨值已不大於 0，無法再開新倉。")

        budget = Fraction(max(self.account.balance_units, 0)) * self.risk_pct / 100
        max_by_risk = int(budget // stop_points)
        if max_by_risk < self.min_steps:
            raise OrderRejected(
                "RISK_BELOW_MIN_LOT",
                "以這個停損距離，風險預算不足以下最小手數。請縮小停損距離。",
            )
        if lot_steps is None:
            if max_by_risk > self.max_steps:
                raise OrderRejected(
                    "LOTS_ABOVE_MAX",
                    "依風險計算的手數超過商品上限。請自行指定較小的手數，或放大停損距離。",
                )
            lot_steps = max_by_risk
        elif lot_steps < self.min_steps:
            raise OrderRejected("LOTS_BELOW_MIN", "手數低於商品的最小手數。")
        elif lot_steps > self.max_steps:
            raise OrderRejected("LOTS_ABOVE_MAX", "手數超過商品上限。")
        elif lot_steps > max_by_risk:
            raise OrderRejected(
                "LOTS_ABOVE_RISK", "手數超過風險預算允許的上限，只能選擇較小的手數。"
            )

        margin = self._margin_units(lot_steps, entry)
        free = equity - self.used_margin_units()
        if type == "MARKET":
            spread_cost = (quote.ask - quote.bid) * lot_steps
            if free - spread_cost - margin < 0:
                raise OrderRejected("INSUFFICIENT_MARGIN", "可用保證金不足以開這筆倉位。")
        return Preview(
            side=side,
            type=type,
            expected_entry_points=entry,
            sl_points=sl_points,
            tp_points=tp_points,
            stop_points=stop_points,
            target_points=target_points,
            risk_budget_units=budget,
            max_lot_steps=min(max_by_risk, self.max_steps),
            lot_steps=lot_steps,
            planned_risk_units=stop_points * lot_steps,
            planned_reward_units=target_points * lot_steps,
            margin_units=margin,
            free_margin_units=free,
            equity_units=equity,
            open_risk_units=self.open_risk_units(),
        )

    def submit_order(
        self,
        *,
        at_ms: int,
        side: Side,
        type: OrderType,
        limit_points: int | None,
        sl_points: int,
        tp_points: int,
        lot_steps: int | None = None,
        source: str = "MANUAL",
        signal_id: str | None = None,
    ) -> Order:
        """Accept an order. Size, risk and the quote it was based on are frozen here."""
        preview = self.preview(
            side=side,
            type=type,
            limit_points=limit_points,
            sl_points=sl_points,
            tp_points=tp_points,
            lot_steps=lot_steps,
        )
        quote = self.account.last_quote
        assert quote is not None
        order = Order(
            seq=self._next_command(),
            side=side,
            type=type,
            limit_points=limit_points if type == "LIMIT" else None,
            sl_points=sl_points,
            tp_points=tp_points,
            lot_steps=preview.lot_steps,
            state="PENDING",
            submitted_at_ms=at_ms,
            ref_bid=quote.bid,
            ref_ask=quote.ask,
            expected_entry_points=preview.expected_entry_points,
            balance_at_submit_units=self.account.balance_units,
            planned_risk_units=preview.planned_risk_units,
            source=source,
            signal_id=signal_id,
        )
        self.state.orders[order.seq] = order
        self.touched_orders[order.seq] = order
        return order

    def submit_signal_order(
        self,
        *,
        at_ms: int,
        side: Side,
        stop_distance_points: int | None,
        sl_points: int | None,
        rr: Fraction,
        signal_id: str,
        tp_points: int | None = None,
    ) -> Order:
        """Accept a market order placed by an execution policy for a strategy signal.

        Exactly one of ``stop_distance_points`` (fixed stop, measured from the fill) and
        ``sl_points`` (absolute structure stop) is given. The order is validated and sized
        like any other, on the reference quote known now; its stop and target are then
        settled from the actual fill (see :class:`Bracket`).
        """
        if (stop_distance_points is None) == (sl_points is None):
            raise ValueError("give either a stop distance or an absolute stop")
        if tp_points is not None:
            # The strategy named both prices: they are absolute and do not follow the fill.
            if sl_points is None:
                raise ValueError("an absolute target needs an absolute stop")
            return self.submit_order(
                at_ms=at_ms,
                side=side,
                type="MARKET",
                limit_points=None,
                sl_points=sl_points,
                tp_points=tp_points,
                source="AUTO",
                signal_id=signal_id,
            )
        quote = self.account.last_quote
        if quote is None:
            raise OrderRejected("NO_QUOTE", "還沒有任何報價，請先讓回放前進。")
        direction = 1 if side == "BUY" else -1
        entry = quote.ask if side == "BUY" else quote.bid
        if stop_distance_points is not None:
            if stop_distance_points <= 0:
                raise OrderRejected("SL_TP_REQUIRED", "停損距離必須大於 0。")
            sl_points = entry - direction * stop_distance_points
        assert sl_points is not None
        bracket = Bracket(stop_distance_points, rr.numerator, rr.denominator)
        stop_points = (entry - sl_points) * direction
        # A stop on the wrong side is reported by preview(); the target then does not matter.
        expected_tp = entry + direction * bracket.target_points(max(stop_points, 1))
        order = self.submit_order(
            at_ms=at_ms,
            side=side,
            type="MARKET",
            limit_points=None,
            sl_points=sl_points,
            tp_points=expected_tp,
            source="AUTO",
            signal_id=signal_id,
        )
        order.bracket = bracket
        return order

    def cancel_order(self, order_seq: int, *, at_ms: int) -> Order:
        order = self.state.orders.get(order_seq)
        if order is None or order.state != "PENDING":
            raise OrderRejected("ORDER_NOT_PENDING", "這張委託已不在等待中，無法撤銷。")
        self._next_command()
        self._resolve(order, "CANCELLED", at_ms, "CANCELLED_BY_USER")
        return order

    def request_close(self, trade_seq: int) -> Trade:
        """Ask for a trade to be closed at the next tick. Asking twice changes nothing."""
        trade = self.state.trades.get(trade_seq)
        if trade is None or trade.state != "OPEN":
            raise OrderRejected("TRADE_NOT_OPEN", "這筆交易已經不是持倉中。")
        if trade.close_requested_seq is None:
            trade.close_requested_seq = self._next_command()
            self.touched_trades[trade.seq] = trade
        return trade

    def _next_command(self) -> int:
        seq = self.state.next_command_seq
        self.state.next_command_seq += 1
        return seq

    # -------------------------------------------------------------------- ticks

    def process(self, ts: IntArray, seq: IntArray, bid: IntArray, ask: IntArray) -> None:
        """Apply a batch of consecutive ticks, oldest first."""
        n = len(ts)
        i = 0
        while i < n and self.has_work():
            j = self._next_event_index(bid, ask, i)
            if j > i:
                self._scan_quiet(ts, bid, ask, i, j)
            if j >= n:
                break
            self._handle_tick(Quote(int(ts[j]), int(seq[j]), int(bid[j]), int(ask[j])))
            i = j + 1
        if n:
            self.account.last_quote = Quote(int(ts[-1]), int(seq[-1]), int(bid[-1]), int(ask[-1]))

    def _next_event_index(self, bid: IntArray, ask: IntArray, start: int) -> int:
        """First tick from ``start`` on which anything can happen."""
        best = len(bid)
        for order in self.pending_orders():
            if order.type == "MARKET":
                return start
            limit = order.limit_points
            assert limit is not None
            if order.side == "BUY":
                best = min(best, _first_true(lambda a, v=limit: a <= v, ask[:best], start))
            else:
                best = min(best, _first_true(lambda b, v=limit: b >= v, bid[:best], start))
        for trade in self.open_trades():
            if trade.close_requested_seq is not None:
                return start
            sl, tp = trade.sl_points, trade.tp_points
            if trade.side == "BUY":
                hit = _first_true(lambda b, s=sl, t=tp: (b <= s) | (b >= t), bid[:best], start)
            else:
                hit = _first_true(lambda a, s=sl, t=tp: (a >= s) | (a <= t), ask[:best], start)
            best = min(best, hit)
        return best

    def _scan_quiet(
        self, ts: IntArray, bid: IntArray, ask: IntArray, start: int, stop: int
    ) -> None:
        """Ticks on which nothing triggers: only equity and price extremes move."""
        trades = self.open_trades()
        if not trades:
            return
        bids, asks = bid[start:stop], ask[start:stop]
        long_steps = sum(t.lot_steps for t in trades if t.side == "BUY")
        short_steps = sum(t.lot_steps for t in trades if t.side == "SELL")
        base = self.account.balance_units + sum(
            (-t.entry_points if t.side == "BUY" else t.entry_points) * t.lot_steps for t in trades
        )
        equity = base + long_steps * bids - short_steps * asks
        account = self.account
        peaks = np.maximum(np.maximum.accumulate(equity), account.peak_equity_units)
        drawdown = peaks - equity
        account.max_equity_dd_units = max(account.max_equity_dd_units, int(drawdown.max()))
        positive = peaks > 0
        if positive.any():
            pct = float((drawdown[positive] / peaks[positive]).max()) * 100
            account.max_equity_dd_pct = max(account.max_equity_dd_pct, pct)
        account.peak_equity_units = int(peaks[-1])
        # Equity curve: the last tick of every minute while there is exposure. Batches end
        # on minute boundaries, so the sample points do not depend on how ticks are batched.
        minute = ts[start:stop] // 60_000
        closes_minute = np.empty(stop - start, dtype=bool)
        closes_minute[:-1] = minute[1:] != minute[:-1]
        closes_minute[-1] = stop == len(ts) or int(ts[stop]) // 60_000 != int(minute[-1])
        balance = account.balance_units
        for index in np.flatnonzero(closes_minute):
            self.samples.append(EquitySample(int(ts[start + index]), balance, int(equity[index])))
        bid_hi, bid_lo = int(bids.max()), int(bids.min())
        ask_hi, ask_lo = int(asks.max()), int(asks.min())
        for trade in trades:
            if trade.side == "BUY":
                trade.best_points = max(trade.best_points, bid_hi)
                trade.worst_points = min(trade.worst_points, bid_lo)
            else:
                trade.best_points = min(trade.best_points, ask_lo)
                trade.worst_points = max(trade.worst_points, ask_hi)
            self.touched_trades[trade.seq] = trade

    def _handle_tick(self, quote: Quote) -> None:
        self.account.last_quote = quote
        close_requests: list[tuple[int, Order | Trade]] = [
            (t.close_requested_seq, t)
            for t in self.open_trades()
            if t.close_requested_seq is not None
        ]
        # 1. Trades that were already open: stop-loss before take-profit, in trade order.
        for trade in self.open_trades():
            self._track_extremes(trade, quote)
            reason = self._exit_reason(trade, quote)
            if reason:
                self._close(trade, quote, reason)
        # 2. Pending commands in the order they were submitted.
        commands = [*close_requests, *((o.seq, o) for o in self.pending_orders())]
        for _, item in sorted(commands, key=lambda pair: pair[0]):
            if isinstance(item, Trade):
                if item.state == "OPEN":
                    self._close(item, quote, "MANUAL")
                else:
                    # Stopped out or took profit on this same tick: the request is moot.
                    self._event("CLOSE_ALREADY_DONE", quote, trade=item.seq)
            elif self._triggered(item, quote):
                self._fill(item, quote)
        # 3. Equity after everything that happened on this tick.
        self._mark_equity(quote)
        self._sample(quote)

    @staticmethod
    def _triggered(order: Order, quote: Quote) -> bool:
        if order.type == "MARKET":
            return True
        assert order.limit_points is not None
        if order.side == "BUY":
            return quote.ask <= order.limit_points
        return quote.bid >= order.limit_points

    @staticmethod
    def _exit_reason(trade: Trade, quote: Quote) -> ExitReason | None:
        if trade.side == "BUY":
            if quote.bid <= trade.sl_points:
                return "SL"
            if quote.bid >= trade.tp_points:
                return "TP"
        else:
            if quote.ask >= trade.sl_points:
                return "SL"
            if quote.ask <= trade.tp_points:
                return "TP"
        return None

    @staticmethod
    def _track_extremes(trade: Trade, quote: Quote) -> None:
        if trade.side == "BUY":
            trade.best_points = max(trade.best_points, quote.bid)
            trade.worst_points = min(trade.worst_points, quote.bid)
        else:
            trade.best_points = min(trade.best_points, quote.ask)
            trade.worst_points = max(trade.worst_points, quote.ask)

    def _fill(self, order: Order, quote: Quote) -> None:
        entry = quote.ask if order.side == "BUY" else quote.bid
        equity = self.equity_units(quote.bid, quote.ask)
        if equity <= 0:
            self._resolve(order, "REJECTED", quote.ts_utc_ms, "EQUITY_NOT_POSITIVE")
            return
        margin = self._margin_units(order.lot_steps, entry)
        # Opening costs the spread at once: the position is marked at the exit side.
        spread_cost = (quote.ask - quote.bid) * order.lot_steps
        if equity - spread_cost - self.used_margin_units() - margin < 0:
            self._resolve(order, "REJECTED", quote.ts_utc_ms, "INSUFFICIENT_MARGIN")
            return
        direction = 1 if order.side == "BUY" else -1
        exit_side = quote.bid if order.side == "BUY" else quote.ask
        if order.bracket is not None:
            # A policy order: stop and target follow the actual fill. Volume does not;
            # it was frozen at submission.
            distance = order.bracket.stop_distance_points
            if distance is not None:
                order.sl_points = entry - direction * distance
            stop = (entry - order.sl_points) * direction
            if stop > 0:
                order.tp_points = entry + direction * order.bracket.target_points(stop)
            # Otherwise the market gapped through a structure stop before the fill: there
            # is no valid target distance, the expected target is kept only as a record,
            # and the stop check below closes the trade on this same tick.
        risk = (entry - order.sl_points) * direction * order.lot_steps
        trade = Trade(
            seq=self.state.next_trade_seq,
            order_seq=order.seq,
            side=order.side,
            lot_steps=order.lot_steps,
            entry_points=entry,
            entry_ts_ms=quote.ts_utc_ms,
            entry_tick_seq=quote.seq,
            sl_points=order.sl_points,
            tp_points=order.tp_points,
            margin_units=margin,
            initial_risk_units=risk,
            risk_valid=risk > 0,
            best_points=exit_side,
            worst_points=exit_side,
        )
        self.state.next_trade_seq += 1
        self.state.trades[trade.seq] = trade
        self.touched_trades[trade.seq] = trade
        order.trade_seq = trade.seq
        self._resolve(order, "FILLED", quote.ts_utc_ms, None)
        self._event("ORDER_FILLED", quote, order=order.seq, trade=trade.seq, price=entry)
        # A fill beyond its own stop or target (a gap) exits on this same tick.
        reason = self._exit_reason(trade, quote)
        if reason:
            self._close(trade, quote, reason)

    def _close(self, trade: Trade, quote: Quote, reason: ExitReason) -> None:
        exit_points = quote.bid if trade.side == "BUY" else quote.ask
        trade.state = "CLOSED"
        trade.exit_points = exit_points
        trade.exit_ts_ms = quote.ts_utc_ms
        trade.exit_tick_seq = quote.seq
        trade.exit_reason = reason
        trade.pnl_units = trade.unrealized(quote.bid, quote.ask)
        trade.close_requested_seq = None
        self.touched_trades[trade.seq] = trade
        account = self.account
        account.balance_units += trade.pnl_units
        account.peak_balance_units = max(account.peak_balance_units, account.balance_units)
        drop = account.peak_balance_units - account.balance_units
        account.max_balance_dd_units = max(account.max_balance_dd_units, drop)
        if account.peak_balance_units > 0:
            account.max_balance_dd_pct = max(
                account.max_balance_dd_pct, drop / account.peak_balance_units * 100
            )
        self._event(
            "TRADE_CLOSED",
            quote,
            trade=trade.seq,
            reason=reason,
            price=exit_points,
            pnl_units=trade.pnl_units,
        )

    def _resolve(self, order: Order, state: OrderState, at_ms: int, reason: str | None) -> None:
        order.state = state
        order.reason = reason
        order.resolved_at_ms = at_ms
        self.touched_orders[order.seq] = order
        if state != "FILLED":
            self.events.append(
                {"type": f"ORDER_{state}", "ts_utc_ms": at_ms, "order": order.seq, "reason": reason}
            )

    def _mark_equity(self, quote: Quote) -> None:
        account = self.account
        equity = self.equity_units(quote.bid, quote.ask)
        account.peak_equity_units = max(account.peak_equity_units, equity)
        drop = account.peak_equity_units - equity
        account.max_equity_dd_units = max(account.max_equity_dd_units, drop)
        if account.peak_equity_units > 0:
            account.max_equity_dd_pct = max(
                account.max_equity_dd_pct, drop / account.peak_equity_units * 100
            )

    def _sample(self, quote: Quote) -> None:
        self.samples.append(
            EquitySample(
                quote.ts_utc_ms,
                self.account.balance_units,
                self.equity_units(quote.bid, quote.ask),
            )
        )

    def _event(self, kind: str, quote: Quote, **data: Any) -> None:
        self.events.append({"type": kind, "ts_utc_ms": quote.ts_utc_ms, **data})

    # ---------------------------------------------------------------------- end

    def finish(self, end_exclusive_utc_ms: int) -> None:
        """End of the backtest period (spec 04 §4, D11).

        Orders that never filled expire. Trades still open are *not* closed: they are
        marked as open at the end, with the last quote for information, and stay out of
        every realised figure.
        """
        quote = self.account.last_quote
        for order in self.pending_orders():
            self._resolve(order, "EXPIRED_AT_END", end_exclusive_utc_ms, "NO_FILL_BEFORE_END")
        for trade in self.open_trades():
            trade.state = "OPEN_AT_BACKTEST_END"
            trade.close_requested_seq = None
            if quote is not None:
                trade.end_points = quote.bid if trade.side == "BUY" else quote.ask
                trade.end_unrealized_units = trade.unrealized(quote.bid, quote.ask)
            self.touched_trades[trade.seq] = trade
            self.events.append(
                {
                    "type": "TRADE_OPEN_AT_END",
                    "ts_utc_ms": end_exclusive_utc_ms,
                    "trade": trade.seq,
                }
            )
