"""The execution policy: how a strategy signal becomes an order (spec 03 §4).

The strategy reports structure and knows nothing about orders. The policy is chosen when
the backtest is created and frozen with it. It only decides *what to ask the engine for*;
whether the order is accepted, at what size and at what price it fills is the engine's
business, by the same rules as a manual order.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from app.domain.backtesting.config import ExecutionPolicy
from app.domain.backtesting.engine import Side
from app.domain.market.instrument import InstrumentSpec
from app.domain.strategy.events import StrategyEvent


class PolicyRejected(Exception):
    """The policy cannot turn this signal into an order. The signal is kept with the reason."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class Intent:
    """A market order to place for one signal. Exactly one of the two stops is set."""

    signal_id: str
    side: Side
    #: Fixed stop: this far from the actual fill.
    stop_distance_points: int | None
    #: Structure stop: this absolute price.
    sl_points: int | None
    rr: Fraction
    #: Set when the strategy names its own target: this absolute price, and ``rr`` is unused.
    tp_points: int | None = None


def pips_to_points(pips: Decimal, spec: InstrumentSpec) -> Fraction:
    return Fraction(pips) * Fraction(spec.pip_size) / Fraction(spec.tick_size)


def check_policy(policy: ExecutionPolicy, spec: InstrumentSpec) -> None:
    """Reject a policy the instrument's price grid cannot express (spec 04 §2)."""
    if policy.sl_mode == "FIXED_PIPS":
        assert policy.sl_pips is not None
        if pips_to_points(policy.sl_pips, spec).denominator != 1:
            raise PolicyRejected(
                "SL_PIPS_OFF_TICK_GRID",
                f"固定停損 {policy.sl_pips} pips 無法以 {spec.symbol} 的最小跳動單位表示。",
            )


def intent_for(signal: StrategyEvent, policy: ExecutionPolicy, spec: InstrumentSpec) -> Intent:
    """One signal, at most one market order, in the signal's direction."""
    if signal.type != "SIGNAL_READY" or signal.direction is None:
        raise ValueError("only SIGNAL_READY events become orders")
    side: Side = "BUY" if signal.direction == "LONG" else "SELL"
    rr = Fraction(policy.tp_rr)
    if signal.details.get("levels") == "OWN":
        # The strategy's rules fix the stop and the target; the session policy has no say.
        return Intent(
            signal.event_id,
            side,
            None,
            signal.price_levels["sl"],
            rr,
            signal.price_levels["tp"],
        )
    if policy.sl_mode == "FIXED_PIPS":
        check_policy(policy, spec)
        assert policy.sl_pips is not None
        return Intent(signal.event_id, side, int(pips_to_points(policy.sl_pips, spec)), None, rr)

    reference = signal.price_levels.get("sl_reference")
    if reference is None:
        raise PolicyRejected("NO_STRUCTURE_REFERENCE", "這個訊號沒有可用的結構停損參考。")
    # The buffer moves the stop away from the entry and is rounded away from it too.
    buffer = math.ceil(pips_to_points(policy.sl_buffer_pips, spec))
    sl_points = reference - buffer if side == "BUY" else reference + buffer
    if sl_points <= 0:
        raise PolicyRejected("NO_STRUCTURE_REFERENCE", "結構停損減去緩衝後不是有效價格。")
    return Intent(signal.event_id, side, None, sl_points, rr)
