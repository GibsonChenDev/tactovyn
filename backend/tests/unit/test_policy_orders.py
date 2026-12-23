"""T10 (engine side): orders an execution policy places for a signal. They are sized on the
reference quote like any order, and their stop and target follow the actual fill."""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

import pytest

from app.domain.backtesting.config import ExecutionPolicy
from app.domain.backtesting.engine import OrderRejected
from app.domain.backtesting.policy import PolicyRejected, check_policy, intent_for
from app.domain.strategy.events import StrategyEvent
from tests.unit.test_engine import EUR, XAU, engine, feed, quote, usd


def signal(direction: str, sl_reference: int | None = 109_700) -> StrategyEvent:
    levels = {"level": 110_000, "close": 110_010}
    if sl_reference is not None:
        levels["sl_reference"] = sl_reference
    return StrategyEvent(
        event_id=f"{direction[0]}-1H-1-2:SIGNAL_READY",
        type="SIGNAL_READY",
        timeframe="30m",
        event_time_utc_ms=0,
        detected_at_utc_ms=0,
        setup_id=f"{direction[0]}-1H-1-2",
        direction=direction,  # type: ignore[arg-type]
        price_levels=levels,
    )


FIXED_30 = ExecutionPolicy(sl_mode="FIXED_PIPS", sl_pips=Decimal("30"), tp_rr=Decimal("2"))


def place(e, intent):  # type: ignore[no-untyped-def]
    return e.submit_signal_order(
        at_ms=0,
        side=intent.side,
        stop_distance_points=intent.stop_distance_points,
        sl_points=intent.sl_points,
        rr=intent.rr,
        signal_id=intent.signal_id,
        tp_points=intent.tp_points,
    )


def test_fixed_stop_is_measured_from_the_actual_fill() -> None:
    e = engine()
    quote(e, 109_990, 110_000)
    order = place(e, intent_for(signal("LONG"), FIXED_30, EUR))
    # Sized now, on the fixed distance: 300 USD / 30 pips = 1.00 lot, as in the spec example.
    assert (order.lot_steps, usd(EUR, order.planned_risk_units)) == (100, Decimal("300"))
    assert (order.source, order.signal_id, order.type) == (
        "AUTO",
        "L-1H-1-2:SIGNAL_READY",
        "MARKET",
    )
    assert (order.sl_points, order.tp_points) == (109_700, 110_600)  # expected, before the fill

    feed(e, [(110_040, 110_050)])  # the fill is 5 pips worse than the reference
    (trade,) = e.open_trades()
    assert (trade.entry_points, trade.sl_points, trade.tp_points) == (110_050, 109_750, 110_650)
    assert trade.lot_steps == 100  # volume is not recalculated at the fill
    assert (usd(EUR, trade.initial_risk_units), trade.risk_valid) == (Decimal("300"), True)


def test_fixed_stop_short_mirrors_on_the_bid() -> None:
    e = engine(XAU)
    quote(e, 4_000_000, 4_000_300)
    policy = ExecutionPolicy(sl_mode="FIXED_PIPS", sl_pips=Decimal("500"), tp_rr=Decimal("1.5"))
    order = place(e, intent_for(signal("SHORT"), policy, XAU))
    assert order.lot_steps == 60  # 0.60 lot, the spec's XAUUSD example
    feed(e, [(3_999_800, 4_000_100)])
    (trade,) = e.open_trades()
    assert (trade.entry_points, trade.sl_points, trade.tp_points) == (
        3_999_800,
        3_999_800 + 5_000,
        3_999_800 - 7_500,
    )


def test_structure_stop_is_absolute_and_the_target_follows_the_fill() -> None:
    e = engine()
    quote(e, 109_990, 110_000)
    policy = ExecutionPolicy(
        sl_mode="STRUCTURE", sl_buffer_pips=Decimal("0.35"), tp_rr=Decimal("1.5")
    )
    intent = intent_for(signal("LONG", 109_704), policy, EUR)
    assert (intent.sl_points, intent.stop_distance_points) == (109_700, None)  # 3.5 → 4 points away
    order = place(e, intent)
    assert order.lot_steps == 100  # 300 USD over the 300 points known at submission
    feed(e, [(110_020, 110_033)])
    (trade,) = e.open_trades()
    # Stop unchanged; target 1.5 × 333 = 499.5 points, rounded away from the entry.
    assert (trade.sl_points, trade.tp_points) == (109_700, 110_033 + 500)
    assert trade.initial_risk_units == 333 * 100


def test_structure_stop_short_buffer_goes_above_the_swing() -> None:
    policy = ExecutionPolicy(sl_mode="STRUCTURE", sl_buffer_pips=Decimal("2"), tp_rr=Decimal("2"))
    intent = intent_for(signal("SHORT", 110_300), policy, EUR)
    assert (intent.side, intent.sl_points) == ("SELL", 110_320)


def test_a_gap_through_the_structure_stop_fills_and_stops_on_the_same_tick() -> None:
    e = engine()
    quote(e, 109_990, 110_000)
    policy = ExecutionPolicy(sl_mode="STRUCTURE", tp_rr=Decimal("2"))
    order = place(e, intent_for(signal("LONG", 109_700), policy, EUR))
    feed(e, [(109_600, 109_610)])  # the market opens below the stop
    assert e.open_trades() == []
    trade = e.touched_trades[1]
    assert (trade.state, trade.exit_reason, trade.exit_ts_ms) == ("CLOSED", "SL", trade.entry_ts_ms)
    assert (trade.entry_points, trade.exit_points) == (109_610, 109_600)
    # The loss is real; the risk is not a valid denominator and no target was invented.
    assert (trade.pnl_units, trade.risk_valid) == (-10 * 100, False)
    assert trade.tp_points == order.tp_points == 110_600


def test_a_structure_stop_on_the_wrong_side_is_refused_and_no_order_exists() -> None:
    e = engine()
    quote(e, 109_990, 110_000)
    policy = ExecutionPolicy(sl_mode="STRUCTURE", tp_rr=Decimal("2"))
    with pytest.raises(OrderRejected) as refused:
        place(e, intent_for(signal("LONG", 110_050), policy, EUR))
    assert refused.value.code == "SL_WRONG_SIDE"
    assert e.pending_orders() == []


def test_a_signal_without_a_reference_cannot_use_a_structure_stop() -> None:
    policy = ExecutionPolicy(sl_mode="STRUCTURE", tp_rr=Decimal("2"))
    with pytest.raises(PolicyRejected) as refused:
        intent_for(signal("LONG", None), policy, EUR)
    assert refused.value.code == "NO_STRUCTURE_REFERENCE"


def test_policy_orders_obey_the_same_margin_and_volume_rules() -> None:
    e = engine(leverage=1)  # 1.00 lot needs 110,000 USD of margin
    quote(e, 109_990, 110_000)
    with pytest.raises(OrderRejected) as refused:
        place(e, intent_for(signal("LONG"), FIXED_30, EUR))
    assert refused.value.code == "INSUFFICIENT_MARGIN"

    e = engine(balance="20")
    quote(e, 109_990, 110_000)
    with pytest.raises(OrderRejected) as refused:
        place(e, intent_for(signal("LONG"), FIXED_30, EUR))
    assert refused.value.code == "RISK_BELOW_MIN_LOT"

    e = engine()
    with pytest.raises(OrderRejected) as refused:  # nothing has been quoted yet
        place(e, intent_for(signal("LONG"), FIXED_30, EUR))
    assert refused.value.code == "NO_QUOTE"


def test_the_target_ratio_is_exact_for_fractional_rr() -> None:
    e = engine()
    quote(e, 109_990, 110_000)
    policy = ExecutionPolicy(sl_mode="FIXED_PIPS", sl_pips=Decimal("7.7"), tp_rr=Decimal("1.3"))
    place(e, intent_for(signal("LONG"), policy, EUR))
    feed(e, [(109_995, 110_005)])
    (trade,) = e.open_trades()
    # 77 points × 1.3 = 100.1 → 101 points away.
    assert (trade.sl_points, trade.tp_points) == (110_005 - 77, 110_005 + 101)


def test_a_stop_in_pips_must_fit_the_tick_grid() -> None:
    check_policy(ExecutionPolicy(sl_mode="FIXED_PIPS", sl_pips=Decimal("30.5")), EUR)
    with pytest.raises(PolicyRejected) as refused:
        check_policy(ExecutionPolicy(sl_mode="FIXED_PIPS", sl_pips=Decimal("30.55")), EUR)
    assert refused.value.code == "SL_PIPS_OFF_TICK_GRID"
    # XAUUSD: one pip is ten ticks as well, so one decimal of a pip is the finest step.
    check_policy(ExecutionPolicy(sl_mode="FIXED_PIPS", sl_pips=Decimal("500.1")), XAU)


def test_exactly_one_of_the_two_stops_must_be_given() -> None:
    e = engine()
    quote(e, 109_990, 110_000)
    for distance, absolute in ((None, None), (300, 109_700)):
        with pytest.raises(ValueError):
            e.submit_signal_order(
                at_ms=0,
                side="BUY",
                stop_distance_points=distance,
                sl_points=absolute,
                rr=Fraction(2),
                signal_id="x",
            )


def own_levels(direction: str, sl: int, tp: int) -> StrategyEvent:
    event = signal(direction)
    return StrategyEvent(
        event_id=event.event_id,
        type="SIGNAL_READY",
        timeframe="15m",
        event_time_utc_ms=0,
        detected_at_utc_ms=0,
        direction=event.direction,
        price_levels={"level": 110_000, "close": 110_010, "sl_reference": sl, "sl": sl, "tp": tp},
        details={"levels": "OWN"},
    )


def test_a_strategy_that_names_its_own_levels_gets_exactly_those() -> None:
    e = engine()
    quote(e, 109_990, 110_000)
    # The session policy says 30 pips and 2R; the signal's own prices win.
    intent = intent_for(own_levels("LONG", 109_800, 110_450), FIXED_30, EUR)
    assert (intent.side, intent.stop_distance_points) == ("BUY", None)
    assert (intent.sl_points, intent.tp_points) == (109_800, 110_450)
    order = place(e, intent)
    assert order.bracket is None and order.source == "AUTO"
    assert order.lot_steps == 150  # 300 USD over the 200 points known at submission
    feed(e, [(110_020, 110_033)])
    (trade,) = e.open_trades()
    # Neither price follows the fill.
    assert (trade.entry_points, trade.sl_points, trade.tp_points) == (110_033, 109_800, 110_450)


def test_own_levels_short_and_levels_the_quote_has_passed_are_refused() -> None:
    e = engine()
    quote(e, 109_990, 110_000)
    short = intent_for(own_levels("SHORT", 110_200, 109_500), FIXED_30, EUR)
    assert (short.side, short.sl_points, short.tp_points) == ("SELL", 110_200, 109_500)
    place(e, short)
    feed(e, [(109_980, 109_990)])
    (trade,) = e.open_trades()
    assert (trade.sl_points, trade.tp_points) == (110_200, 109_500)
    # The quote is already at the target: no order.
    with pytest.raises(OrderRejected):
        place(e, intent_for(own_levels("LONG", 109_800, 109_985), FIXED_30, EUR))


def test_an_absolute_target_needs_an_absolute_stop() -> None:
    e = engine()
    quote(e, 109_990, 110_000)
    with pytest.raises(ValueError):
        e.submit_signal_order(
            at_ms=0,
            side="BUY",
            stop_distance_points=300,
            sl_points=None,
            rr=Fraction(2),
            signal_id="x",
            tp_points=110_500,
        )
