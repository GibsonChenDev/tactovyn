"""Performance figures against hand-computed values (spec 04 §5, T08/T09)."""

from __future__ import annotations

from fractions import Fraction

from app.domain.analytics.performance import TradeFact, completion_order, summarize

H = 3_600_000


def trade(
    seq: int,
    pnl: int | None,
    reason: str | None,
    *,
    side: str = "BUY",
    risk: int = 100,
    risk_valid: bool = True,
    exit_ms: int | None = None,
    exit_seq: int = 0,
    entry_ms: int = 0,
    state: str = "CLOSED",
    entry: int = 1000,
    best: int = 1000,
    worst: int = 1000,
    lots: int = 1,
) -> TradeFact:
    return TradeFact(
        seq=seq,
        side=side,  # type: ignore[arg-type]
        state=state,
        lot_steps=lots,
        entry_points=entry,
        entry_ts_ms=entry_ms,
        initial_risk_units=risk,
        risk_valid=risk_valid,
        best_points=best,
        worst_points=worst,
        exit_points=None if pnl is None else entry,
        exit_ts_ms=exit_ms if exit_ms is not None else (seq * H if pnl is not None else None),
        exit_tick_seq=exit_seq if pnl is not None else None,
        exit_reason=reason,
        pnl_units=pnl,
    )


def test_hand_computed_summary() -> None:
    # Completion order 1..7. PnL: +200, -100, -100, 0, -50, +300, -100.
    trades = [
        trade(1, 200, "TP", exit_ms=1 * H),
        trade(2, -100, "SL", exit_ms=3 * H, side="SELL"),
        trade(3, -100, "SL", exit_ms=4 * H),
        trade(4, 0, "MANUAL", exit_ms=6 * H),
        trade(5, -50, "MANUAL", exit_ms=7 * H, side="SELL"),
        trade(6, 300, "TP", exit_ms=10 * H),
        trade(7, -100, "SL", exit_ms=14 * H),
        trade(8, None, None, state="OPEN_AT_BACKTEST_END"),
    ]
    p = summarize(trades, 10_000)
    assert (p.closed, p.closed_long, p.closed_short) == (7, 5, 2)
    assert (p.wins, p.losses, p.flat) == (2, 4, 1)
    assert (p.open_now, p.open_at_end) == (0, 1)
    assert p.net_pnl_units == 150
    assert p.return_pct == Fraction(3, 2)  # 150 / 10000 = 1.5 %
    assert p.win_rate == Fraction(2, 7)  # flat trade stays in the denominator, not a win
    assert (p.gross_profit_units, p.gross_loss_units) == (500, 350)
    assert p.profit_factor == Fraction(500, 350)
    assert p.average_pnl_units == Fraction(150, 7)
    assert p.average_win_units == 250
    assert p.average_loss_units == Fraction(-350, 4)
    assert (p.largest_win_units, p.largest_loss_units) == (300, -100)
    # R: 2, -1, -1, 0, -0.5, 3, -1 → 1.5 / 7
    assert p.r_count == 7
    assert p.average_r == Fraction(3, 14)
    assert (p.exits_sl, p.exits_tp, p.exits_manual) == (3, 2, 2)
    # Holding: entry 0, exits at 1,3,4,6,7,10,14 hours → mean 45/7 h, median 6 h.
    assert p.average_holding_ms == 45 * H / 7
    assert p.median_holding_ms == 6 * H


def test_consecutive_stops_and_consecutive_losses_are_different_counts() -> None:
    # SL, SL, manual loss, SL(profit after a gap), SL, SL, TP
    trades = [
        trade(1, -100, "SL"),
        trade(2, -100, "SL"),
        trade(3, -40, "MANUAL"),  # a loss, but not a stop: breaks the stop run only
        trade(4, 10, "SL"),  # a stop, but not a loss: breaks the loss run only
        trade(5, -100, "SL"),
        trade(6, -100, "SL"),
        trade(7, 200, "TP"),
    ]
    p = summarize(trades, 10_000)
    assert p.max_consecutive_sl == 3  # trades 4, 5, 6
    assert p.max_consecutive_losses == 3  # trades 1, 2, 3


def test_flat_trade_breaks_both_runs() -> None:
    trades = [trade(1, -1, "SL"), trade(2, 0, "MANUAL"), trade(3, -1, "SL")]
    p = summarize(trades, 10_000)
    assert (p.max_consecutive_sl, p.max_consecutive_losses) == (1, 1)


def test_trades_open_at_the_end_take_no_part() -> None:
    closed = [trade(1, -100, "SL"), trade(2, -100, "SL")]
    with_open = [
        *closed,
        trade(3, None, None, state="OPEN_AT_BACKTEST_END"),
        trade(4, None, None, state="OPEN"),
    ]
    a, b = summarize(closed, 10_000), summarize(with_open, 10_000)
    assert (b.open_at_end, b.open_now) == (1, 1)
    for name in ("closed", "net_pnl_units", "win_rate", "max_consecutive_sl", "average_r"):
        assert getattr(a, name) == getattr(b, name)


def test_same_timestamp_completions_are_ordered_by_tick_then_ticket() -> None:
    # Three trades close in the same millisecond. Tick sequence decides, then ticket number.
    trades = [
        trade(3, -100, "SL", exit_ms=H, exit_seq=5),
        trade(1, 200, "TP", exit_ms=H, exit_seq=6),
        trade(2, -100, "SL", exit_ms=H, exit_seq=5),
        trade(4, -100, "SL", exit_ms=2 * H),
    ]
    assert [t.seq for t in completion_order(trades)] == [2, 3, 1, 4]
    p = summarize(trades, 10_000)
    assert p.max_consecutive_sl == 2  # 2, 3, then the TP breaks the run before 4


def test_profit_factor_is_not_available_without_losses_or_trades() -> None:
    only_wins = summarize([trade(1, 100, "TP"), trade(2, 0, "MANUAL")], 10_000)
    assert only_wins.profit_factor is None
    assert only_wins.profit_factor_na == "NO_LOSSES"
    empty = summarize([], 10_000)
    assert empty.profit_factor is None
    assert empty.profit_factor_na == "NO_TRADES"
    assert empty.win_rate is None
    assert empty.average_pnl_units is None
    assert empty.average_r is None
    assert empty.average_holding_ms is None
    assert empty.net_pnl_units == 0
    only_losses = summarize([trade(1, -100, "SL")], 10_000)
    assert only_losses.profit_factor == 0
    assert only_losses.profit_factor_na is None


def test_average_r_uses_only_trades_with_a_valid_initial_risk() -> None:
    trades = [
        trade(1, 200, "TP", risk=100),
        trade(2, -150, "SL", risk=0, risk_valid=False),  # filled beyond its own stop
        trade(3, -50, "SL", risk=100),
    ]
    p = summarize(trades, 10_000)
    assert p.closed == 3
    assert p.net_pnl_units == 0  # the invalid-risk trade still counts in money
    assert p.r_count == 2
    assert p.average_r == Fraction(3, 4)  # (2 - 0.5) / 2


def test_mfe_and_mae_are_measured_on_the_exit_side_in_r() -> None:
    # Long 2 lots from 1000, risk 2 × 50 points = 100 units. Best bid 1080, worst 990.
    long = trade(1, 100, "TP", lots=2, entry=1000, best=1080, worst=990, risk=100)
    assert (long.mfe_points, long.mae_points) == (80, 10)
    # Short from 1000: best is the lowest ask 940, worst the highest ask 1030.
    short = trade(2, -60, "SL", side="SELL", lots=2, entry=1000, best=940, worst=1030, risk=100)
    assert (short.mfe_points, short.mae_points) == (60, 30)
    p = summarize([long, short], 10_000)
    assert p.average_mfe_r == Fraction(80 * 2 + 60 * 2, 2 * 100)  # (1.6 + 1.2) / 2
    assert p.average_mae_r == Fraction(10 * 2 + 30 * 2, 2 * 100)
