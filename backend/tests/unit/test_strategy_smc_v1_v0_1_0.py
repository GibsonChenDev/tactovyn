"""SMC_v1 v0.1.0 as a strategy: the events it reports, when they are known,
and that it can stop and continue."""

from __future__ import annotations

import json

import pytest

from app.domain.strategy import registry, runners
from app.domain.strategy.events import Bar, StrategyEvent
from app.domain.strategy.runner import RunnerSettings
from app.domain.strategy.smc_v1.v0_1_0 import (
    STRATEGY_ID,
    VERSION,
    SmcV1Structure,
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


BY_CLOSE = {bar.close_utc_ms: bar for bar in BARS}


def breaks_of(events: list[StrategyEvent], *kinds: str) -> list[StrategyEvent]:
    return [e for e in events if e.type == "STRUCTURE_BREAK" and e.details["kind"] in kinds]


def test_every_break_went_beyond_its_level_on_the_bar_it_names() -> None:
    _, events = run()
    assert {e.details["kind"] for e in events if e.type == "STRUCTURE_BREAK"} == {
        "BOS",
        "CHOCH",
        "LIQ_SWEEP",
    }
    breaks = breaks_of(events, "BOS", "CHOCH", "LIQ_SWEEP")
    for event in breaks:
        level = event.referenced_swings["level"]
        # A sweep is known later than it happened, and says when that was.
        broke_at = event.details.get("broke_at_utc_ms", event.detected_at_utc_ms)
        candle = BY_CLOSE[broke_at]
        assert event.event_time_utc_ms == candle.open_utc_ms
        # Known no earlier than the swing it breaks, by a wick beyond it.
        assert event.detected_at_utc_ms >= broke_at >= level["confirmed_at_utc_ms"]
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
            assert broke_at == level["confirmed_at_utc_ms"]
            assert (wick - level["price"]) * sign <= 0
            assert event.price_levels["break"] == max(since, key=lambda price: price * sign)
        else:
            assert event.price_levels["break"] == wick
        assert (event.price_levels["break"] - level["price"]) * sign > 0
        # Never later than the bar after the swing became final, once a wick was beyond.
        first = next(i for i, price in enumerate(since) if (price - level["price"]) * sign > 0)
        if first < len(since) - 1:
            assert broke_at == level["confirmed_at_utc_ms"]
    # Some of them only by the wick: the bar closed back inside.
    assert any(
        (e.price_levels["close"] <= e.price_levels["level"]) == (e.direction == "LONG")
        for e in breaks
    )
    assert any(e.details["passed_before_final"] for e in breaks)
    assert len({e.event_id for e in events}) == len(events)


def test_the_trend_turns_only_by_a_change_of_character() -> None:
    _, events = run()
    trend = None
    for event in breaks_of(events, "BOS", "CHOCH"):
        against = trend not in (None, event.direction)
        assert event.details["kind"] == ("CHOCH" if against else "BOS")
        trend = event.direction


def test_a_sweep_and_its_inducement_appear_together_once_the_trend_has_gone_on() -> None:
    _, events = run()
    order = {e.event_id: at for at, e in enumerate(events)}
    swings = {
        (swing["kind"], swing["time_utc_ms"]): e
        for e in events
        if (swing := e.referenced_swings.get("swing"))
    }
    turning = breaks_of(events, "BOS", "CHOCH")
    sweeps = breaks_of(events, "LIQ_SWEEP")
    at_once = 0
    for event in sweeps:
        level, end = event.referenced_swings["level"], event.referenced_swings["inducement"]
        down = event.direction == "LONG"  # the trend it went against
        assert level["kind"] == end["kind"] == ("HIGH" if down else "LOW")
        assert event.details["inducement"] == ("IDM H" if down else "IDM L")
        # The swing was on the chart already, as the ordinary high or low it was.
        named = swings[end["kind"], end["time_utc_ms"]]
        assert order[named.event_id] < order[event.event_id]
        # What came next in the structure after the level was gone through went with the trend.
        broke_at = event.details["broke_at_utc_ms"]
        after = next(b for b in turning if b.detected_at_utc_ms > broke_at)
        assert after.details["kind"] == "BOS" and after.direction == ("SHORT" if down else "LONG")
        # Both are told as soon as that has happened and the swing is final.
        assert event.detected_at_utc_ms == max(after.detected_at_utc_ms, end["confirmed_at_utc_ms"])
        at_once += event.detected_at_utc_ms == after.detected_at_utc_ms
        # The furthest point from the level to that break.
        between = [
            bar.high if down else -bar.low
            for bar in BARS
            if level["time_utc_ms"] <= bar.open_utc_ms <= after.event_time_utc_ms
        ]
        assert max(between) == (end["price"] if down else -end["price"])
    assert 0 < at_once < len(sweeps)
    # A level whose break turned the trend was never named an inducement.
    ends = {
        (s["kind"], s["time_utc_ms"]) for e in sweeps if (s := e.referenced_swings["inducement"])
    }
    for event in breaks_of(events, "CHOCH"):
        level = event.referenced_swings["level"]
        assert (level["kind"], level["time_utc_ms"]) not in ends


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
    second = SmcV1Structure.create(RunnerSettings("5m", "5m", START, 10**15, {}), saved)
    events += [event for bar in BARS[400:] for event in second.on_bar("5m", bar)]
    assert events == expected


def test_the_latest_point_is_shown_as_pending_and_the_strategy_gives_no_signal() -> None:
    strategy, events = run()
    assert not strategy.warming_up()
    (pending,) = strategy.pending_swings()  # the other timeframes were fed nothing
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
    assert runner.feeds == ("5m", "15m", "1H", "4H")
    _, expected = run()
    assert [event for bar in BARS for event in runner.on_bar("5m", bar)] == expected


# ------------------------------------------------------------ several timeframes


def grouped(bars: list[Bar], count: int) -> list[Bar]:
    """Bars of ``count`` times the timeframe; an unfinished one at the end is left out."""
    out = []
    for at in range(0, len(bars) - count + 1, count):
        part = bars[at : at + count]
        out.append(
            Bar(
                part[0].open_utc_ms,
                part[-1].close_utc_ms,
                part[0].open,
                max(bar.high for bar in part),
                min(bar.low for bar in part),
                part[-1].close,
            )
        )
    return out


def together(strategy: SmcV1Structure, feeds: dict[str, list[Bar]]) -> list[StrategyEvent]:
    """Every bar in order of close; bars closing together in the order of ``feeds``."""
    order = {name: at for at, name in enumerate(strategy.feeds)}
    queue = sorted(
        (
            (bar.close_utc_ms, order[name], name, bar)
            for name, bars in feeds.items()
            for bar in bars
        ),
        key=lambda item: item[:2],
    )
    return [event for _, _, name, bar in queue for event in strategy.on_bar(name, bar)]


def test_it_reads_the_session_timeframe_first_and_the_fixed_ones_after_it() -> None:
    assert SmcV1Structure(timeframe="1H", start_utc_ms=0).feeds == ("1H", "5m", "15m", "4H")
    assert SmcV1Structure(timeframe="30m", start_utc_ms=0).feeds == (
        "30m",
        "5m",
        "15m",
        "1H",
        "4H",
    )
    with pytest.raises(ValueError):
        SmcV1Structure(timeframe="5m", start_utc_ms=0).on_bar("1D", BARS[0])


def test_each_timeframe_has_its_own_structure_untouched_by_the_others() -> None:
    feeds = {"5m": BARS, "15m": grouped(BARS, 3), "1H": grouped(BARS, 12)}
    strategy = SmcV1Structure(timeframe="5m", start_utc_ms=START)
    events = together(strategy, feeds)
    assert {e.timeframe for e in events} == {"5m", "15m", "1H"}
    assert len({e.event_id for e in events}) == len(events)
    for name, bars in feeds.items():
        alone = SmcV1Structure(timeframe=name, start_utc_ms=START)
        assert [e for e in events if e.timeframe == name] == [
            event for bar in bars for event in alone.on_bar(name, bar)
        ]
    # What is shown as still movable is per timeframe too.
    assert {swing.timeframe for swing in strategy.pending_swings()} == {"5m", "15m", "1H"}


def test_all_timeframes_stop_and_continue_from_saved_state() -> None:
    feeds = {"5m": BARS, "15m": grouped(BARS, 3), "1H": grouped(BARS, 12)}
    expected = together(SmcV1Structure(timeframe="5m", start_utc_ms=START), feeds)
    cut = BARS[599].close_utc_ms
    first = SmcV1Structure(timeframe="5m", start_utc_ms=START)
    events = together(
        first, {name: [b for b in bars if b.close_utc_ms <= cut] for name, bars in feeds.items()}
    )
    saved = json.loads(json.dumps(first.state_json()))
    second = SmcV1Structure.create(RunnerSettings("5m", "5m", START, 10**15, {}), saved)
    events += together(
        second, {name: [b for b in bars if b.close_utc_ms > cut] for name, bars in feeds.items()}
    )
    assert events == expected


def test_state_saved_with_one_timeframe_continues_on_that_timeframe() -> None:
    _, expected = run()
    first, events = run(400)
    old = json.loads(json.dumps(first.state.to_json()))  # as saved before
    second = SmcV1Structure.create(RunnerSettings("5m", "5m", START, 10**15, {}), old)
    assert second.feeds == ("5m",)  # the others would start in the middle
    again = SmcV1Structure.create(
        RunnerSettings("5m", "5m", START, 10**15, {}), json.loads(json.dumps(second.state_json()))
    )
    assert again.feeds == ("5m",)
    events += [event for bar in BARS[400:] for event in second.on_bar("5m", bar)]
    assert events == expected
