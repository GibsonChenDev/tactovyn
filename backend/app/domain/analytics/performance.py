"""Performance of the completed trades of one backtest (spec 04 §5).

Pure arithmetic on integer engine units. A figure that has no sample or no denominator is
``None`` (shown as N/A with its count), never a made-up zero. Trades left open at the end
of the period are counted separately and take part in nothing here (spec 04 §4, D11).
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

Side = Literal["BUY", "SELL"]


@dataclass(frozen=True, slots=True)
class TradeFact:
    seq: int
    side: Side
    state: str  # OPEN | CLOSED | OPEN_AT_BACKTEST_END
    lot_steps: int
    entry_points: int
    entry_ts_ms: int
    initial_risk_units: int
    risk_valid: bool
    best_points: int
    worst_points: int
    exit_points: int | None = None
    exit_ts_ms: int | None = None
    exit_tick_seq: int | None = None
    exit_reason: str | None = None
    pnl_units: int | None = None

    @property
    def direction(self) -> int:
        return 1 if self.side == "BUY" else -1

    @property
    def r_multiple(self) -> Fraction | None:
        """Realised R: only for a closed trade whose initial risk is valid."""
        if self.pnl_units is None or not self.risk_valid or self.initial_risk_units <= 0:
            return None
        return Fraction(self.pnl_units, self.initial_risk_units)

    @property
    def mfe_points(self) -> int:
        """Largest favourable move of the executable exit price while the trade was open.
        Negative when the price never recovered the entry spread."""
        return (self.best_points - self.entry_points) * self.direction

    @property
    def mae_points(self) -> int:
        """Largest adverse move, as a positive number of points (includes the entry spread)."""
        return (self.entry_points - self.worst_points) * self.direction


@dataclass(frozen=True, slots=True)
class Performance:
    initial_balance_units: int
    #: Completed trades only.
    closed: int
    closed_long: int
    closed_short: int
    wins: int
    losses: int
    flat: int
    #: Not completed: still open, or left open when the period ended. Excluded above.
    open_now: int
    open_at_end: int
    net_pnl_units: int
    return_pct: Fraction
    gross_profit_units: int
    gross_loss_units: int  # as a positive number
    win_rate: Fraction | None
    profit_factor: Fraction | None
    #: Why there is no profit factor: NO_TRADES or NO_LOSSES.
    profit_factor_na: str | None
    average_pnl_units: Fraction | None
    average_win_units: Fraction | None
    average_loss_units: Fraction | None
    largest_win_units: int | None
    largest_loss_units: int | None
    #: Trades with a valid initial risk, and their mean realised R.
    r_count: int
    average_r: Fraction | None
    max_consecutive_sl: int
    max_consecutive_losses: int
    exits_sl: int
    exits_tp: int
    exits_manual: int
    average_holding_ms: float | None
    median_holding_ms: float | None
    average_mfe_r: Fraction | None
    average_mae_r: Fraction | None


def completion_order(trades: list[TradeFact]) -> list[TradeFact]:
    """Completed trades in the order they completed: exit tick, then ticket number for
    trades closed on the same tick (the engine closes them in that order)."""
    closed = [t for t in trades if t.state == "CLOSED"]
    return sorted(closed, key=lambda t: (t.exit_ts_ms or 0, t.exit_tick_seq or 0, t.seq))


def _longest_run(flags: list[bool]) -> int:
    best = run = 0
    for flag in flags:
        run = run + 1 if flag else 0
        best = max(best, run)
    return best


def _mean(values: list[Fraction]) -> Fraction | None:
    return sum(values, Fraction(0)) / len(values) if values else None


def summarize(trades: list[TradeFact], initial_balance_units: int) -> Performance:
    closed = completion_order(trades)
    pnl = [t.pnl_units or 0 for t in closed]
    wins = [p for p in pnl if p > 0]
    losses = [p for p in pnl if p < 0]
    gross_profit, gross_loss = sum(wins), -sum(losses)
    net = sum(pnl)
    r_values = [r for t in closed if (r := t.r_multiple) is not None]
    with_risk = [t for t in closed if t.risk_valid and t.initial_risk_units > 0]
    holding = [(t.exit_ts_ms or 0) - t.entry_ts_ms for t in closed]

    if not closed:
        factor, factor_na = None, "NO_TRADES"
    elif gross_loss == 0:
        factor, factor_na = None, "NO_LOSSES"
    else:
        factor, factor_na = Fraction(gross_profit, gross_loss), None

    return Performance(
        initial_balance_units=initial_balance_units,
        closed=len(closed),
        closed_long=sum(1 for t in closed if t.side == "BUY"),
        closed_short=sum(1 for t in closed if t.side == "SELL"),
        wins=len(wins),
        losses=len(losses),
        flat=len(pnl) - len(wins) - len(losses),
        open_now=sum(1 for t in trades if t.state == "OPEN"),
        open_at_end=sum(1 for t in trades if t.state == "OPEN_AT_BACKTEST_END"),
        net_pnl_units=net,
        return_pct=Fraction(net * 100, initial_balance_units),
        gross_profit_units=gross_profit,
        gross_loss_units=gross_loss,
        win_rate=Fraction(len(wins), len(closed)) if closed else None,
        profit_factor=factor,
        profit_factor_na=factor_na,
        average_pnl_units=Fraction(net, len(closed)) if closed else None,
        average_win_units=Fraction(gross_profit, len(wins)) if wins else None,
        average_loss_units=Fraction(-gross_loss, len(losses)) if losses else None,
        largest_win_units=max(wins) if wins else None,
        largest_loss_units=min(losses) if losses else None,
        r_count=len(r_values),
        average_r=_mean(r_values),
        # A stop-loss exit and a losing trade are different facts: a stop can be hit in
        # profit after a gap, and a manual close can lose (spec 04 §3).
        max_consecutive_sl=_longest_run([t.exit_reason == "SL" for t in closed]),
        max_consecutive_losses=_longest_run([p < 0 for p in pnl]),
        exits_sl=sum(1 for t in closed if t.exit_reason == "SL"),
        exits_tp=sum(1 for t in closed if t.exit_reason == "TP"),
        exits_manual=sum(1 for t in closed if t.exit_reason == "MANUAL"),
        average_holding_ms=statistics.fmean(holding) if holding else None,
        median_holding_ms=float(statistics.median(holding)) if holding else None,
        average_mfe_r=_mean(
            [Fraction(t.mfe_points * t.lot_steps, t.initial_risk_units) for t in with_risk]
        ),
        average_mae_r=_mean(
            [Fraction(t.mae_points * t.lot_steps, t.initial_risk_units) for t in with_risk]
        ),
    )
