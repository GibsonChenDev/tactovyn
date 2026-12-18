"""T04–T09: order sizing, matching on Bid/Ask, margin, exits, drawdown and end of period."""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import asdict
from decimal import Decimal
from fractions import Fraction
from typing import Any

import numpy as np
import pytest

from app.domain.backtesting.engine import (
    Engine,
    EngineState,
    OrderRejected,
    Quote,
    money_quantum,
    new_state,
)
from app.domain.market.instrument import get_instrument

EUR = get_instrument("EURUSD")
XAU = get_instrument("XAUUSD")
MIN = 60_000


def usd(spec: Any, units: int) -> Decimal:
    return Decimal(units) * money_quantum(spec)


def units(spec: Any, amount: str) -> int:
    value = Decimal(amount) / money_quantum(spec)
    assert value == value.to_integral_value()
    return int(value)


def engine(
    spec: Any = EUR,
    balance: str = "10000",
    risk_pct: str = "3",
    leverage: int = 100,
    state: EngineState | None = None,
) -> Engine:
    return Engine(
        spec,
        risk_pct=Fraction(risk_pct),
        leverage=leverage,
        state=state or new_state(units(spec, balance)),
    )


def feed(e: Engine, ticks: list[tuple[int, int]], start_ms: int = 0, step_ms: int = 1000) -> None:
    """Feed (bid, ask) ticks one second apart, continuing after the engine's last quote."""
    last = e.account.last_quote
    t0 = start_ms if last is None else last.ts_utc_ms + step_ms
    s0 = 0 if last is None else last.seq + 1
    n = len(ticks)
    e.process(
        np.arange(t0, t0 + n * step_ms, step_ms, dtype=np.int64),
        np.arange(s0, s0 + n, dtype=np.int64),
        np.array([b for b, _ in ticks], dtype=np.int64),
        np.array([a for _, a in ticks], dtype=np.int64),
    )


def quote(e: Engine, bid: int, ask: int) -> None:
    """Make (bid, ask) the known quote without processing anything."""
    last = e.account.last_quote
    ts = 0 if last is None else last.ts_utc_ms + 1000
    seq = 0 if last is None else last.seq + 1
    e.account.last_quote = Quote(ts, seq, bid, ask)


def buy(e: Engine, sl: int, tp: int, **kw: Any) -> Any:
    return e.submit_order(
        at_ms=0, side="BUY", type="MARKET", limit_points=None, sl_points=sl, tp_points=tp, **kw
    )


def sell(e: Engine, sl: int, tp: int, **kw: Any) -> Any:
    return e.submit_order(
        at_ms=0, side="SELL", type="MARKET", limit_points=None, sl_points=sl, tp_points=tp, **kw
    )


def limit(e: Engine, side: str, price: int, sl: int, tp: int, **kw: Any) -> Any:
    return e.submit_order(
        at_ms=0,
        side=side,  # type: ignore[arg-type]
        type="LIMIT",
        limit_points=price,
        sl_points=sl,
        tp_points=tp,
        **kw,
    )


def reject_code(call: Any) -> str:
    with pytest.raises(OrderRejected) as caught:
        call()
    return caught.value.code


# ---------------------------------------------------------------- sizing (T07)


def test_spec_example_eurusd_30_pips_is_one_lot() -> None:
    e = engine()
    quote(e, 109_998, 110_000)  # Ask 1.10000
    p = e.preview(
        side="BUY", type="MARKET", limit_points=None, sl_points=109_700, tp_points=110_600
    )
    assert p.stop_points == 300  # 30 pips
    assert usd(EUR, int(p.risk_budget_units)) == Decimal("300")
    assert p.lot_steps == 100  # 1.00 lot
    assert usd(EUR, p.planned_risk_units) == Decimal("300.00")
    assert usd(EUR, p.planned_reward_units) == Decimal("600.00")
    assert usd(EUR, p.margin_units) == Decimal("1100.00")


def test_spec_example_xauusd_500_pips_is_0_60_lot() -> None:
    e = engine(XAU)
    quote(e, 3_999_800, 4_000_000)  # Ask 4000.000
    p = e.preview(
        side="BUY", type="MARKET", limit_points=None, sl_points=3_995_000, tp_points=4_010_000
    )
    assert p.stop_points == 5000  # 5.000 = 500 pips
    assert p.lot_steps == 60
    assert usd(XAU, p.planned_risk_units) == Decimal("300.000")
    assert usd(XAU, p.margin_units) == Decimal("2400.000")


def test_risk_follows_the_realised_balance_after_a_loss() -> None:
    e = engine()
    quote(e, 110_000, 110_000)
    buy(e, sl=109_700, tp=110_600)
    feed(e, [(110_000, 110_000), (109_700, 109_702)])  # filled at 1.10000, stopped at 1.09700
    assert usd(EUR, e.account.balance_units) == Decimal("9700.00")
    p = e.preview(
        side="BUY", type="MARKET", limit_points=None, sl_points=109_402, tp_points=110_302
    )
    assert usd(EUR, int(p.risk_budget_units)) == Decimal("291")
    assert p.lot_steps == 97  # 291 / (300 points × 0.01) → 0.97 lot


def test_lots_round_down_never_up() -> None:
    e = engine()
    quote(e, 110_000, 110_000)
    # 300 USD over 301 points = 99.67 steps → 99, risk 297.99, never 100.
    p = e.preview(
        side="BUY", type="MARKET", limit_points=None, sl_points=109_699, tp_points=110_600
    )
    assert p.lot_steps == 99
    assert usd(EUR, p.planned_risk_units) == Decimal("297.99")
    assert p.planned_risk_units <= p.risk_budget_units


def test_smaller_lots_may_be_chosen_but_never_larger() -> None:
    e = engine()
    quote(e, 110_000, 110_000)
    assert buy(e, sl=109_700, tp=110_600, lot_steps=25).lot_steps == 25
    assert reject_code(lambda: buy(e, sl=109_700, tp=110_600, lot_steps=101)) == "LOTS_ABOVE_RISK"
    assert reject_code(lambda: buy(e, sl=109_700, tp=110_600, lot_steps=0)) == "LOTS_BELOW_MIN"


def test_volume_limits() -> None:
    small = engine(balance="10")  # budget 0.30 USD: not even 0.01 lot over 300 points
    quote(small, 110_000, 110_000)
    assert reject_code(lambda: buy(small, sl=109_700, tp=110_600)) == "RISK_BELOW_MIN_LOT"
    big = engine(balance="100000000")  # budget 3,000,000 USD over 1 pip → far above 200 lots
    quote(big, 110_000, 110_000)
    assert reject_code(lambda: buy(big, sl=109_990, tp=110_600)) == "LOTS_ABOVE_MAX"
    # The size is not silently reduced; the user may pick a legal size explicitly.
    assert buy(big, sl=109_990, tp=110_600, lot_steps=20_000).lot_steps == 20_000
    assert (
        reject_code(lambda: buy(big, sl=109_990, tp=110_600, lot_steps=20_001)) == "LOTS_ABOVE_MAX"
    )


@pytest.mark.parametrize(
    ("side", "sl", "tp", "code"),
    [
        ("BUY", 110_050, 110_600, "SL_WRONG_SIDE"),
        ("BUY", 110_002, 110_600, "SL_WRONG_SIDE"),  # zero distance from the Ask
        ("BUY", 109_700, 109_900, "TP_WRONG_SIDE"),
        ("SELL", 109_900, 109_400, "SL_WRONG_SIDE"),
        ("SELL", 110_000, 109_400, "SL_WRONG_SIDE"),  # zero distance from the Bid
        ("SELL", 110_300, 110_100, "TP_WRONG_SIDE"),
        ("BUY", 0, 110_600, "SL_TP_REQUIRED"),
        ("BUY", 109_700, 0, "SL_TP_REQUIRED"),
    ],
)
def test_stops_and_targets_must_be_on_the_right_side(
    side: str, sl: int, tp: int, code: str
) -> None:
    e = engine()
    quote(e, 110_000, 110_002)
    assert reject_code(lambda: (buy if side == "BUY" else sell)(e, sl=sl, tp=tp)) == code


def test_limit_orders_must_be_passive_when_submitted() -> None:
    e = engine()
    quote(e, 110_000, 110_002)
    assert reject_code(lambda: limit(e, "BUY", 110_002, 109_700, 110_600)) == "LIMIT_NOT_BELOW_ASK"
    assert reject_code(lambda: limit(e, "SELL", 110_000, 110_300, 109_700)) == "LIMIT_NOT_ABOVE_BID"
    order = limit(e, "BUY", 109_900, 109_600, 110_500)
    assert order.expected_entry_points == 109_900 and order.lot_steps == 100  # sized on the limit


def test_no_order_without_a_quote() -> None:
    assert reject_code(lambda: buy(engine(), sl=109_700, tp=110_600)) == "NO_QUOTE"


# ------------------------------------------------------------ matching (T04–T06)


def test_market_orders_fill_on_the_next_tick_at_the_executable_side() -> None:
    e = engine()
    quote(e, 110_000, 110_002)
    long_order = buy(e, sl=109_700, tp=110_600, lot_steps=10)
    short_order = sell(e, sl=110_300, tp=109_700, lot_steps=10)
    assert long_order.state == short_order.state == "PENDING"  # nothing fills at submission
    feed(e, [(110_010, 110_013), (110_020, 110_022)])
    long_trade, short_trade = e.open_trades()
    assert (long_trade.entry_points, short_trade.entry_points) == (110_013, 110_010)  # Ask / Bid
    assert long_trade.entry_ts_ms == short_trade.entry_ts_ms  # the first tick, not the second
    assert (long_order.state, short_order.state) == ("FILLED", "FILLED")
    # The frozen reference quote is kept even though the fill differed from it.
    assert (long_order.ref_ask, long_order.expected_entry_points) == (110_002, 110_002)


@pytest.mark.parametrize(
    ("side", "sl", "tp", "ticks", "reason", "exit_points", "pnl"),
    [
        # Long exits are judged and filled on the Bid.
        (
            "BUY",
            109_700,
            110_300,
            [(109_701, 109_703), (109_700, 109_702)],
            "SL",
            109_700,
            "-30.20",
        ),
        ("BUY", 109_700, 110_300, [(110_299, 110_301), (110_300, 110_302)], "TP", 110_300, "29.80"),
        # An Ask through the level does not close a long.
        ("BUY", 109_700, 110_300, [(110_299, 110_400)], None, None, None),
        # Short exits are judged and filled on the Ask.
        (
            "SELL",
            110_300,
            109_700,
            [(110_298, 110_299), (110_298, 110_300)],
            "SL",
            110_300,
            "-30.00",
        ),
        (
            "SELL",
            110_300,
            109_700,
            [(109_699, 109_701), (109_698, 109_700)],
            "TP",
            109_700,
            "30.00",
        ),
        ("SELL", 110_300, 109_700, [(109_600, 109_701)], None, None, None),
        # A gap fills at the first executable price, beyond the level.
        ("BUY", 109_700, 110_300, [(109_640, 109_642)], "SL", 109_640, "-36.20"),
        ("BUY", 109_700, 110_300, [(110_350, 110_352)], "TP", 110_350, "34.80"),
        ("SELL", 110_300, 109_700, [(110_360, 110_362)], "SL", 110_362, "-36.20"),
    ],
)
def test_exit_rules(
    side: str,
    sl: int,
    tp: int,
    ticks: list[tuple[int, int]],
    reason: str | None,
    exit_points: int | None,
    pnl: str | None,
) -> None:
    e = engine()
    quote(e, 110_000, 110_002)
    (buy if side == "BUY" else sell)(e, sl=sl, tp=tp, lot_steps=10)  # 0.10 lot: 1 USD per pip
    feed(e, [(110_000, 110_002)])  # fill: long at 1.10002, short at 1.10000
    feed(e, ticks)
    trade = e.state.trades[1]
    if reason is None:
        assert trade.state == "OPEN"
        return
    assert (trade.state, trade.exit_reason, trade.exit_points) == ("CLOSED", reason, exit_points)
    assert usd(EUR, trade.pnl_units or 0) == Decimal(pnl or "0")
    assert usd(EUR, e.account.balance_units) == Decimal("10000") + Decimal(pnl or "0")
    assert e.used_margin_units() == 0  # margin released


def test_limit_orders_wait_for_their_side_and_fill_at_the_tick_price() -> None:
    e = engine()
    quote(e, 110_000, 110_002)
    buy_limit = limit(e, "BUY", 109_950, 109_650, 110_550, lot_steps=10)
    sell_limit = limit(e, "SELL", 110_050, 110_350, 109_450, lot_steps=10)
    feed(e, [(109_949, 109_951), (110_049, 110_051)])  # Bid crosses, Ask does not: no fills
    assert (buy_limit.state, sell_limit.state) == ("PENDING", "PENDING")
    feed(e, [(109_940, 109_944)])  # Ask 1.09944 <= 1.09950: fills at the better 1.09944
    assert buy_limit.state == "FILLED"
    assert e.state.trades[1].entry_points == 109_944
    feed(e, [(110_060, 110_062)])  # Bid 1.10060 >= 1.10050: fills at 1.10060
    assert sell_limit.state == "FILLED"
    assert e.state.trades[2].entry_points == 110_060
    # Risk is measured from the real fill, not from the limit price.
    assert e.state.trades[1].initial_risk_units == (109_944 - 109_650) * 10


def test_a_fill_that_gaps_past_its_own_stop_is_kept_and_closed_on_the_same_tick() -> None:
    e = engine()
    quote(e, 110_000, 110_002)
    order = limit(e, "BUY", 109_950, 109_900, 110_100, lot_steps=10)
    feed(e, [(109_880, 109_890)])  # Ask and Bid are both already below the stop
    trade = e.state.trades[1]
    assert order.state == "FILLED"
    assert (trade.state, trade.exit_reason) == ("CLOSED", "SL")
    assert (trade.entry_points, trade.exit_points) == (109_890, 109_880)
    assert trade.entry_ts_ms == trade.exit_ts_ms
    assert trade.risk_valid is False  # the stop was not on the losing side of the fill
    assert usd(EUR, trade.pnl_units or 0) == Decimal("-1.00")  # the real result is kept


def test_stop_wins_when_one_tick_satisfies_stop_and_target() -> None:
    e = engine()
    quote(e, 110_000, 110_002)
    order = limit(e, "SELL", 110_050, 110_100, 110_020, lot_steps=10)
    # Gap up: Bid 1.10200 fills the sell limit; Ask 1.10210 is beyond the stop.
    feed(e, [(110_200, 110_210)])
    assert order.state == "FILLED"
    assert e.state.trades[1].exit_reason == "SL"


@pytest.mark.parametrize(
    ("ticks", "reason"),
    [
        # The same minute, the same extremes; only the order of the ticks differs.
        ([(109_990, 109_992), (109_700, 109_702), (110_300, 110_302)], "SL"),
        ([(109_990, 109_992), (110_300, 110_302), (109_700, 109_702)], "TP"),
    ],
)
def test_within_a_minute_the_tick_order_decides_not_the_bar(
    ticks: list[tuple[int, int]], reason: str
) -> None:
    e = engine()
    quote(e, 110_000, 110_002)
    buy(e, sl=109_700, tp=110_300, lot_steps=10)
    feed(e, [(110_000, 110_002)])
    feed(e, ticks)
    trade = e.state.trades[1]
    assert trade.exit_reason == reason
    last = e.account.last_quote
    assert last is not None and trade.exit_ts_ms == last.ts_utc_ms - 1000  # the middle tick


def test_a_limit_order_is_checked_for_margin_again_when_it_fills() -> None:
    e = engine(balance="4500", leverage=50)
    quote(e, 110_000, 110_000)
    resting = limit(e, "BUY", 109_900, 109_800, 110_500, lot_steps=100)  # fine when placed
    buy(e, sl=109_880, tp=110_600, lot_steps=100)  # takes 2200 of margin first
    feed(e, [(110_000, 110_000)])
    assert usd(EUR, e.used_margin_units()) == Decimal("2200.00")
    # The open position is down 105 when the limit is reached:
    # equity 4395 - margin in use 2200 - margin needed 2197.90 < 0.
    feed(e, [(109_950, 109_950), (109_895, 109_895)])
    assert e.state.trades[1].state == "OPEN"
    assert (resting.state, resting.reason) == ("REJECTED", "INSUFFICIENT_MARGIN")
    assert len(e.state.trades) == 1  # no fill was invented


def test_manual_close_and_cancel() -> None:
    e = engine()
    quote(e, 110_000, 110_002)
    buy(e, sl=109_700, tp=110_600, lot_steps=10)
    pending = limit(e, "BUY", 109_900, 109_600, 110_500, lot_steps=10)
    feed(e, [(110_000, 110_002), (110_050, 110_052)])
    e.request_close(1)
    assert e.state.trades[1].state == "OPEN"  # closes on the next tick, not now
    e.request_close(1)  # asking twice is harmless
    e.cancel_order(pending.seq, at_ms=5)
    assert pending.state == "CANCELLED"
    feed(e, [(110_070, 110_072), (109_800, 109_802)])
    trade = e.state.trades[1]
    assert (trade.exit_reason, trade.exit_points) == ("MANUAL", 110_070)  # long closes at Bid
    assert usd(EUR, trade.pnl_units or 0) == Decimal("6.80")
    assert len(e.state.trades) == 1  # the cancelled limit never filled at 1.09802
    assert reject_code(lambda: e.request_close(1)) == "TRADE_NOT_OPEN"
    assert reject_code(lambda: e.cancel_order(pending.seq, at_ms=9)) == "ORDER_NOT_PENDING"


def test_a_close_request_beaten_by_the_stop_is_reported_not_repeated() -> None:
    e = engine()
    quote(e, 110_000, 110_002)
    buy(e, sl=109_700, tp=110_600, lot_steps=10)
    feed(e, [(110_000, 110_002)])
    e.request_close(1)
    feed(e, [(109_690, 109_692)])  # this tick is also through the stop
    trade = e.state.trades[1]
    assert (trade.exit_reason, trade.exit_points) == ("SL", 109_690)
    assert [ev["type"] for ev in e.events].count("TRADE_CLOSED") == 1
    assert "CLOSE_ALREADY_DONE" in [ev["type"] for ev in e.events]


def test_commands_apply_in_the_order_they_were_given() -> None:
    e = engine(balance="2300")  # enough margin for one 1.00-lot position, not two
    quote(e, 110_000, 110_000)
    first = buy(e, sl=109_931, tp=110_600, lot_steps=100)  # margin 1100
    second = sell(e, sl=110_069, tp=109_400, lot_steps=100)  # margin 1100
    third = buy(e, sl=109_931, tp=110_600, lot_steps=100)
    feed(e, [(110_000, 110_000)])
    assert (first.state, second.state, third.state) == ("FILLED", "FILLED", "REJECTED")
    assert third.reason == "INSUFFICIENT_MARGIN"
    assert [t.side for t in e.open_trades()] == ["BUY", "SELL"]  # hedged, separate tickets


# ----------------------------------------------------------------- margin (T07)


def test_margin_is_checked_again_at_the_fill_with_the_spread_cost() -> None:
    e = engine(balance="1101")
    quote(e, 110_000, 110_000)
    order = buy(e, sl=109_990, tp=110_600, lot_steps=100)  # accepted: 1100 margin fits 1101
    feed(e, [(109_998, 110_000)])  # a 2-point spread costs 2 USD at once: 1101 - 2 < 1100
    assert (order.state, order.reason) == ("REJECTED", "INSUFFICIENT_MARGIN")
    assert not e.state.trades and e.account.balance_units == units(EUR, "1101")


def test_margin_is_fixed_at_entry_and_blocks_new_exposure_only() -> None:
    e = engine(balance="2000")
    quote(e, 110_000, 110_000)
    buy(e, sl=109_950, tp=110_600, lot_steps=100)
    feed(e, [(110_000, 110_000)])
    assert usd(EUR, e.used_margin_units()) == Decimal("1100.00")
    assert reject_code(lambda: buy(e, sl=109_950, tp=110_600, lot_steps=100)) == (
        "INSUFFICIENT_MARGIN"
    )
    feed(e, [(109_960, 109_960)])  # price moves; the margin held does not
    assert usd(EUR, e.used_margin_units()) == Decimal("1100.00")
    feed(e, [(109_950, 109_950)])  # the existing exit is still processed
    assert e.state.trades[1].exit_reason == "SL"


def test_no_new_exposure_once_equity_is_not_positive() -> None:
    e = engine(balance="1200")
    quote(e, 110_000, 110_000)
    buy(e, sl=109_990, tp=112_000, lot_steps=100)
    feed(e, [(110_000, 110_000)])
    # An unrealistic gap to show the rule: equity = 1200 - 1300 < 0 without a tick at the stop.
    e.state.trades[1].sl_points = 100_000
    waiting = limit(e, "BUY", 108_000, 107_990, 109_000, lot_steps=1)
    feed(e, [(108_700, 108_000)])
    assert e.equity_units(108_700, 108_000) == units(EUR, "-100")
    assert (waiting.state, waiting.reason) == ("REJECTED", "EQUITY_NOT_POSITIVE")
    assert reject_code(lambda: buy(e, sl=107_000, tp=109_000, lot_steps=1)) == "EQUITY_NOT_POSITIVE"


def test_margin_rounds_up_and_scales_with_leverage() -> None:
    e = engine(leverage=30)
    quote(e, 110_001, 110_001)
    p = e.preview(
        side="BUY", type="MARKET", limit_points=None, sl_points=109_701, tp_points=110_601
    )
    # 1.00 lot × 100000 × 1.10001 / 30 = 3666.7 USD, rounded up to the cent.
    assert usd(EUR, p.margin_units) == Decimal("3666.70")


# ------------------------------------------------------ equity and drawdown (T08)


def test_equity_marks_positions_at_the_exit_side_and_tracks_drawdown() -> None:
    e = engine()
    quote(e, 110_000, 110_002)
    buy(e, sl=109_702, tp=111_000, lot_steps=100)
    feed(e, [(110_000, 110_002)])  # bought at 1.10002; worth the Bid 1.10000 at once
    assert usd(EUR, e.equity_units(110_000, 110_002)) == Decimal("9998.00")
    assert usd(EUR, e.account.max_equity_dd_units) == Decimal("2.00")
    feed(e, [(110_102, 110_104), (109_902, 109_904), (110_052, 110_054)])
    account = e.account
    assert usd(EUR, account.peak_equity_units) == Decimal("10100.00")
    assert usd(EUR, account.max_equity_dd_units) == Decimal("200.00")
    assert account.max_equity_dd_pct == pytest.approx(200 / 10100 * 100)
    # Nothing is realised yet: the balance and its drawdown have not moved.
    assert usd(EUR, account.balance_units) == Decimal("10000.00")
    assert account.max_balance_dd_units == 0
    trade = e.state.trades[1]
    assert (trade.best_points, trade.worst_points) == (110_102, 109_902)  # MFE / MAE prices


def test_balance_drawdown_only_counts_closed_trades() -> None:
    e = engine()
    quote(e, 110_000, 110_000)
    for exit_bid in (109_900, 109_900, 110_200):
        buy(e, sl=109_900, tp=110_200, lot_steps=100)
        feed(e, [(110_000, 110_000), (exit_bid, exit_bid), (110_000, 110_000)])
    account = e.account
    assert usd(EUR, account.balance_units) == Decimal("10000.00")  # -100, -100, +200
    assert usd(EUR, account.max_balance_dd_units) == Decimal("200.00")
    assert account.max_balance_dd_pct == pytest.approx(2.0)


# -------------------------------------------------------------- end of period (T09)


def test_open_trades_at_the_end_are_not_closed_or_counted() -> None:
    e = engine()
    quote(e, 110_000, 110_002)
    buy(e, sl=109_702, tp=110_600, lot_steps=100)
    resting = limit(e, "BUY", 109_800, 109_500, 110_400, lot_steps=10)
    feed(e, [(110_000, 110_002), (110_150, 110_152)])
    unfilled = buy(e, sl=109_700, tp=110_600, lot_steps=10)  # no tick arrives before the end
    e.finish(end_exclusive_utc_ms=999_999)
    trade = e.state.trades[1]
    assert trade.state == "OPEN_AT_BACKTEST_END"
    assert (trade.exit_points, trade.exit_reason, trade.pnl_units) == (None, None, None)
    assert trade.end_points == 110_150
    assert usd(EUR, trade.end_unrealized_units or 0) == Decimal("148.00")
    assert usd(EUR, e.account.balance_units) == Decimal("10000.00")  # nothing was realised
    assert (resting.state, unfilled.state) == ("EXPIRED_AT_END", "EXPIRED_AT_END")
    assert not e.has_work()


# ----------------------------------------- batching and the tick-by-tick reference


COVERAGE: Counter[str] = Counter()


class Reference:
    """The rules of spec 04 §1–§3 written as a plain loop over single ticks."""

    def __init__(self, balance: int, risk_pct: Fraction, leverage: int) -> None:
        self.balance = balance
        self.risk_pct, self.leverage = risk_pct, leverage
        self.orders: list[dict[str, Any]] = []
        self.trades: list[dict[str, Any]] = []
        self.command = 0
        self.peak = balance
        self.max_dd = 0
        self.last: tuple[int, int] | None = None

    def open(self) -> list[dict[str, Any]]:
        return [t for t in self.trades if t["state"] == "OPEN"]

    def pnl(self, t: dict[str, Any], bid: int, ask: int) -> int:
        move = bid - t["entry"] if t["side"] == "BUY" else t["entry"] - ask
        return int(move * t["lots"])

    def equity(self, bid: int, ask: int) -> int:
        return self.balance + sum(self.pnl(t, bid, ask) for t in self.open())

    def submit(self, side: str, kind: str, limit_: int | None, sl: int, tp: int) -> bool:
        if self.last is None:
            return False
        bid, ask = self.last
        entry = limit_ if kind == "LIMIT" else (ask if side == "BUY" else bid)
        assert entry is not None
        if kind == "LIMIT" and (
            (side == "BUY" and entry >= ask) or (side == "SELL" and entry <= bid)
        ):
            return False
        sign = 1 if side == "BUY" else -1
        stop, target = (entry - sl) * sign, (tp - entry) * sign
        if stop <= 0 or target <= 0 or self.equity(bid, ask) <= 0:
            return False
        lots = int(Fraction(max(self.balance, 0)) * self.risk_pct / 100 // stop)
        if lots < 1 or lots > 20_000:
            return False
        margin = -(-lots * entry // self.leverage)
        used = sum(t["margin"] for t in self.open())
        if kind == "MARKET" and self.equity(bid, ask) - (ask - bid) * lots - used - margin < 0:
            return False
        self.command += 1
        self.orders.append(
            dict(
                seq=self.command,
                side=side,
                kind=kind,
                limit=limit_,
                sl=sl,
                tp=tp,
                lots=lots,
                state="PENDING",
                reason=None,
            )
        )
        return True

    def close(self, t: dict[str, Any], bid: int, ask: int, ts: int, reason: str) -> None:
        t.update(
            state="CLOSED",
            reason=reason,
            exit=bid if t["side"] == "BUY" else ask,
            exit_ts=ts,
            pnl=self.pnl(t, bid, ask),
        )
        self.balance += t["pnl"]

    @staticmethod
    def exit_reason(t: dict[str, Any], bid: int, ask: int) -> str | None:
        price = bid if t["side"] == "BUY" else ask
        sign = 1 if t["side"] == "BUY" else -1
        if (price - t["sl"]) * sign <= 0:
            return "SL"
        if (price - t["tp"]) * sign >= 0:
            return "TP"
        return None

    def tick(self, ts: int, bid: int, ask: int) -> None:
        self.last = (bid, ask)
        requests = [(t["close"], t) for t in self.open() if t.get("close")]
        for t in self.open():
            reason = self.exit_reason(t, bid, ask)
            if reason:
                self.close(t, bid, ask, ts, reason)
        pending = [(o["seq"], o) for o in self.orders if o["state"] == "PENDING"]
        for _, item in sorted(requests + pending, key=lambda pair: pair[0]):
            if "kind" not in item:
                if item["state"] == "OPEN":
                    self.close(item, bid, ask, ts, "MANUAL")
                continue
            hit = item["kind"] == "MARKET" or (
                ask <= item["limit"] if item["side"] == "BUY" else bid >= item["limit"]
            )
            if not hit:
                continue
            entry = ask if item["side"] == "BUY" else bid
            margin = -(-item["lots"] * entry // self.leverage)
            equity = self.equity(bid, ask)
            used = sum(t["margin"] for t in self.open())
            if equity <= 0:
                item.update(state="REJECTED", reason="EQUITY_NOT_POSITIVE")
                continue
            if equity - (ask - bid) * item["lots"] - used - margin < 0:
                item.update(state="REJECTED", reason="INSUFFICIENT_MARGIN")
                continue
            item["state"] = "FILLED"
            trade = dict(
                seq=len(self.trades) + 1,
                side=item["side"],
                lots=item["lots"],
                entry=entry,
                entry_ts=ts,
                sl=item["sl"],
                tp=item["tp"],
                margin=margin,
                state="OPEN",
            )
            self.trades.append(trade)
            reason = self.exit_reason(trade, bid, ask)
            if reason:
                self.close(trade, bid, ask, ts, reason)
        equity = self.equity(bid, ask)
        self.peak = max(self.peak, equity)
        self.max_dd = max(self.max_dd, self.peak - equity)


def random_walk(rng: random.Random, n: int) -> tuple[np.ndarray, ...]:
    ts, bid, ask = [], [], []
    t, price = 0, 110_000
    for _ in range(n):
        t += rng.choice([0, 0, 37, 250, 900, 4_000, 61_000])  # equal timestamps and quiet minutes
        price += rng.choice([-9, -4, -2, -1, 0, 0, 1, 2, 4, 9]) + (
            rng.random() < 0.01
        ) * rng.choice([-120, 120])
        spread = rng.choice([0, 1, 2, 2, 3, 8])
        ts.append(t), bid.append(price), ask.append(price + spread)
    return (
        np.array(ts, dtype=np.int64),
        np.arange(n, dtype=np.int64),
        np.array(bid, dtype=np.int64),
        np.array(ask, dtype=np.int64),
    )


@pytest.mark.parametrize("seed", range(40))
def test_engine_matches_the_tick_by_tick_reference_for_any_batching(seed: int) -> None:
    rng = random.Random(seed)
    n = 3_000
    ts, seq, bid, ask = random_walk(rng, n)
    rng_leverage = rng.choice([30, 100, 500])
    # Commands arrive between ticks, at random places.
    cuts = sorted(rng.sample(range(1, n), 60))
    plan: dict[int, list[tuple[Any, ...]]] = {}
    for cut in cuts:
        kind = rng.choice(["MARKET", "MARKET", "LIMIT", "CLOSE", "CANCEL"])
        side = rng.choice(["BUY", "SELL"])
        plan[cut] = [
            (
                kind,
                side,
                rng.randint(20, 400),
                rng.randint(20, 400),
                rng.randint(5, 150),
                rng.random(),
            )
        ]

    def drive(batch_cuts: set[int]) -> tuple[Engine, Reference | None]:
        e = engine(balance="3000", leverage=rng_leverage)
        ref = Reference(units(EUR, "3000"), Fraction(3), rng_leverage) if not batch_cuts else None
        done = 0
        for stop in sorted({*batch_cuts, *plan, n}):
            e.process(ts[done:stop], seq[done:stop], bid[done:stop], ask[done:stop])
            if ref:
                for k in range(done, stop):
                    ref.tick(int(ts[k]), int(bid[k]), int(ask[k]))
            done = stop
            for kind, side, stop_d, target_d, offset, pick in plan.get(stop, []):
                q = e.account.last_quote
                assert q is not None
                sign = 1 if side == "BUY" else -1
                if kind in ("MARKET", "LIMIT"):
                    entry = (q.ask if side == "BUY" else q.bid) - (
                        sign * offset if kind == "LIMIT" else 0
                    )
                    args = dict(
                        limit_points=entry if kind == "LIMIT" else None,
                        sl_points=entry - sign * stop_d,
                        tp_points=entry + sign * target_d,
                    )
                    try:
                        e.submit_order(at_ms=q.ts_utc_ms, side=side, type=kind, **args)
                        accepted = True
                    except OrderRejected:
                        accepted = False
                    if ref:
                        assert (
                            ref.submit(
                                side,
                                kind,
                                args["limit_points"],
                                args["sl_points"],
                                args["tp_points"],
                            )
                            == accepted
                        )
                elif kind == "CLOSE" and e.open_trades():
                    trade = e.open_trades()[int(pick * len(e.open_trades()))]
                    already = trade.close_requested_seq is not None
                    e.request_close(trade.seq)
                    if ref and not already:
                        ref.command += 1
                        ref.trades[trade.seq - 1]["close"] = ref.command
                elif kind == "CANCEL" and e.pending_orders():
                    order = e.pending_orders()[int(pick * len(e.pending_orders()))]
                    e.cancel_order(order.seq, at_ms=q.ts_utc_ms)
                    if ref:
                        ref.command += 1
                        next(o for o in ref.orders if o["seq"] == order.seq)["state"] = "CANCELLED"
        return e, ref

    whole, ref = drive(set())
    assert ref is not None

    # 1. Same results as the plain per-tick reference.
    COVERAGE.update(t["reason"] for t in ref.trades if t["state"] == "CLOSED")
    COVERAGE.update(o["state"] + ":" + str(o["reason"]) for o in ref.orders)
    assert whole.account.balance_units == ref.balance
    assert whole.account.peak_equity_units == ref.peak
    assert whole.account.max_equity_dd_units == ref.max_dd
    assert len(whole.touched_trades) == len(ref.trades)
    for expected in ref.trades:
        got = whole.touched_trades[expected["seq"]]
        assert (got.side, got.lot_steps, got.entry_points, got.entry_ts_ms, got.margin_units) == (
            expected["side"],
            expected["lots"],
            expected["entry"],
            expected["entry_ts"],
            expected["margin"],
        )
        assert got.state == expected["state"]
        if expected["state"] == "CLOSED":
            assert (got.exit_points, got.exit_ts_ms, got.exit_reason, got.pnl_units) == (
                expected["exit"],
                expected["exit_ts"],
                expected["reason"],
                expected["pnl"],
            )
    for expected in ref.orders:
        got_order = whole.touched_orders[expected["seq"]]
        assert (got_order.state, got_order.reason if got_order.state == "REJECTED" else None) == (
            expected["state"],
            expected["reason"],
        )

    # 2. Splitting the same ticks into different batches changes nothing at all.
    for _ in range(3):
        split, _none = drive(set(rng.sample(range(1, n), rng.choice([1, 7, 200]))))
        assert asdict(split.account) == asdict(whole.account)
        assert {k: asdict(v) for k, v in split.touched_trades.items()} == {
            k: asdict(v) for k, v in whole.touched_trades.items()
        }
        assert {k: asdict(v) for k, v in split.touched_orders.items()} == {
            k: asdict(v) for k, v in whole.touched_orders.items()
        }
        assert split.events == whole.events


def test_the_random_scenarios_exercise_every_outcome() -> None:
    # Guards the comparison above against quietly becoming trivial.
    if not COVERAGE:
        pytest.skip("runs after the comparison test")
    for outcome in ("SL", "TP", "MANUAL", "FILLED:None", "CANCELLED:None", "PENDING:None"):
        assert COVERAGE[outcome] >= 5, (outcome, dict(COVERAGE))
