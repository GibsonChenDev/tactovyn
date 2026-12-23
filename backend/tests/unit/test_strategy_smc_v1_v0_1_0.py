"""SMC_v1 v0.1.0 as a strategy: the events it reports, when they are known,
and that it can stop and continue."""

from __future__ import annotations

import json

from app.domain.strategy import registry, runners
from app.domain.strategy.events import StrategyEvent
from app.domain.strategy.runner import RunnerSettings
from app.domain.strategy.smc_v1.v0_1_0 import (
    STRATEGY_ID,
    VERSION,
    SmcV1Structure,
    State,
)
from tests.unit.bars import M5, walk

BARS = walk(21, 1200)
START = 300 * M5


def run(count: int = len(BARS)) -> tuple[SmcV1Structure, list[StrategyEvent]]:
    strategy = SmcV1Structure(timeframe="5m", start_utc_ms=START)
    return strategy, [event for bar in BARS[:count] for event in strategy.on_bar("5m", bar)]


def test_it_reports_labelled_swings_joined_into_legs() -> None:
    _, events = run()
    swings = [e for e in events if e.type == "SWING_CONFIRMED"]
    assert len(swings) > 40
    assert {e.details["label"] for e in swings[2:]} == {"HH", "LH", "HL", "LL"}
    assert swings[0].details["label"] is None and "previous" not in swings[0].referenced_swings
    for before, event in zip(swings, swings[1:], strict=False):
        # Each swing names the one before it, so the chart can join them with a line.
        assert event.referenced_swings["previous"] == before.referenced_swings["swing"]
        assert event.detected_at_utc_ms > event.event_time_utc_ms
        high = event.referenced_swings["swing"]["kind"] == "HIGH"
        compared = event.referenced_swings.get("compared_to")
        if compared:
            price, other = event.price_levels["level"], compared["price"]
            assert event.details["label"] == (
                ("HH" if price > other else "LH") if high else ("LL" if price < other else "HL")
            )


def test_it_reports_breaks_of_structure_and_changes_of_character() -> None:
    _, events = run()
    breaks = [e for e in events if e.type == "STRUCTURE_BREAK"]
    assert {e.details["kind"] for e in breaks} == {"BOS", "CHOCH"}
    by_close = {bar.close_utc_ms: bar for bar in BARS}
    trend = None
    for event in breaks:
        level = event.referenced_swings["level"]
        candle = by_close[event.detected_at_utc_ms]
        # Known no earlier than the swing it breaks, by a wick beyond it.
        assert event.detected_at_utc_ms >= level["confirmed_at_utc_ms"]
        assert level["kind"] == ("HIGH" if event.direction == "LONG" else "LOW")
        sign = 1 if event.direction == "LONG" else -1
        wick = candle.high if event.direction == "LONG" else candle.low
        since = [
            bar.high if event.direction == "LONG" else bar.low
            for bar in BARS
            if level["time_utc_ms"] < bar.open_utc_ms <= candle.open_utc_ms
        ]
        if event.details["passed_before_final"]:
            # A wick went through the level before the swing was final, and this bar's
            # did not: reported on the bar that made the swing final, with the furthest
            # wick so far.
            assert event.detected_at_utc_ms == level["confirmed_at_utc_ms"]
            assert (wick - level["price"]) * sign <= 0
            assert event.price_levels["break"] == max(since, key=lambda price: price * sign)
        else:
            assert event.price_levels["break"] == wick
        assert (event.price_levels["break"] - level["price"]) * sign > 0
        # Never later than the bar after the swing became final, once a wick was beyond.
        first = next(i for i, price in enumerate(since) if (price - level["price"]) * sign > 0)
        if first < len(since) - 1:
            assert event.detected_at_utc_ms == level["confirmed_at_utc_ms"]
        assert event.details["kind"] == ("CHOCH" if trend not in (None, event.direction) else "BOS")
        trend = event.direction
    # Some of them only by the wick: the bar closed back inside.
    assert any(
        (by_close[e.detected_at_utc_ms].close <= e.price_levels["level"]) == (e.direction == "LONG")
        for e in breaks
    )
    assert any(e.details["passed_before_final"] for e in breaks)
    assert len({e.event_id for e in events}) == len(events)


def test_events_before_the_start_are_marked_as_warm_up() -> None:
    _, events = run()
    assert any(e.details["warmup"] for e in events)
    for event in events:
        assert event.details["warmup"] == (event.detected_at_utc_ms <= START)


def test_nothing_reported_changes_when_more_bars_arrive() -> None:
    _, whole = run()
    for cut in (200, 500, 900):
        _, part = run(cut)
        assert part == [e for e in whole if e.detected_at_utc_ms <= BARS[cut - 1].close_utc_ms]


def test_it_can_stop_and_continue_from_saved_state() -> None:
    _, expected = run()
    first, events = run(400)
    saved = json.loads(json.dumps(first.state_json()))
    second = SmcV1Structure(timeframe="5m", start_utc_ms=START, state=State.from_json(saved))
    events += [event for bar in BARS[400:] for event in second.on_bar("5m", bar)]
    assert events == expected


def test_the_latest_point_is_shown_as_pending_and_the_strategy_gives_no_signal() -> None:
    strategy, events = run()
    assert not strategy.warming_up()
    (pending,) = strategy.pending_swings()
    assert pending.timeframe == "5m"
    assert strategy.waiting_setups() == []
    assert "SIGNAL_READY" not in {e.type for e in events}
    described = registry.get_strategy(STRATEGY_ID, VERSION)
    assert described is not None and not described.gives_signals
    assert described.timeframe_count == 1 and described.resolve_params(None) is None


def test_it_runs_behind_the_common_interface() -> None:
    runner = runners.build_runner(
        STRATEGY_ID, VERSION, RunnerSettings("5m", "5m", START, 10**15, {}), None
    )
    assert runner.feeds == ("5m",)
    _, expected = run()
    assert [event for bar in BARS for event in runner.on_bar("5m", bar)] == expected
