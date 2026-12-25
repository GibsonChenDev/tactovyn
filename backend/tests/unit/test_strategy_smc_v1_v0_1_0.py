"""SMC_v1 v0.1.0 as a strategy: the events it reports, when they are known,
and that it can stop and continue."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace
from typing import Any

import pytest

from app.domain.strategy import registry, runners
from app.domain.strategy.events import Bar, StrategyEvent
from app.domain.strategy.runner import RunnerSettings
from app.domain.strategy.smc_v1.v0_1_0 import (
    ATR_MULTIPLE,
    BACKSTEP,
    DEPTH,
    RANGE_LENGTH,
    STRATEGY_ID,
    VERSION,
    SmcV1Structure,
)
from app.domain.strategy.structure.zigzag import ZigZagDetector
from tests.unit.bars import M5, to_bars, walk
from tests.unit.chart_2026_12_25 import BEFORE, CHART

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
    last = {swings[0].referenced_swings["swing"]["kind"]: swings[0].referenced_swings["swing"]}
    for before, event in zip(swings, swings[1:], strict=False):
        # Each swing names the one before it, so the chart can join them with a line. The point
        # a new trend starts from can be the furthest one of the trend before.
        at = event.event_time_utc_ms
        assert at > before.event_time_utc_ms or (
            "BOUNCE_BEFORE_CHOCH" in (event.reason_code, before.reason_code)
        )
        earlier = [swing for swing in last.values() if swing["time_utc_ms"] < at]
        latest = max(earlier, key=lambda swing: swing["time_utc_ms"], default=None)
        assert event.referenced_swings.get("previous") == latest
        last[event.referenced_swings["swing"]["kind"]] = event.referenced_swings["swing"]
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
        "INVALID_BOS",
        "CHOCH",
        "LIQ_SWEEP",
    }
    breaks = breaks_of(events, "BOS", "INVALID_BOS", "CHOCH", "LIQ_SWEEP")
    tried: list[StrategyEvent] = []
    for event in breaks:
        level = event.referenced_swings["level"]
        # A sweep and what a wick turned out to be are known later than the bar that went
        # beyond the level, and say when that was.
        broke_at = event.details.get("broke_at_utc_ms", event.detected_at_utc_ms)
        candle = BY_CLOSE[broke_at]
        assert event.event_time_utc_ms == candle.open_utc_ms
        # Known no earlier than the swing it breaks, by a wick beyond it.
        assert event.detected_at_utc_ms >= broke_at >= level["confirmed_at_utc_ms"]
        assert level["kind"] == ("HIGH" if event.direction == "LONG" else "LOW")
        sign = 1 if event.direction == "LONG" else -1
        far = sign.__mul__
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
            assert event.price_levels["break"] == max(since, key=far)
        else:
            assert event.price_levels["break"] == wick
        assert (event.price_levels["break"] - level["price"]) * sign > 0
        # Never later than the bar after the swing became final, once a wick was beyond. Except
        # after a wick that failed: then with one beyond that, or a close beyond the level.
        earlier = [try_ for try_ in tried if try_.referenced_swings["level"] == level]
        beaten = max([level["price"], *(try_.price_levels["wick"] for try_ in earlier)], key=far)
        if event.price_levels["close"] * sign <= level["price"] * sign:
            assert (event.price_levels["break"] - beaten) * sign > 0
        first = next(i for i, price in enumerate(since) if (price - level["price"]) * sign > 0)
        if first < len(since) - 1 and not earlier:
            assert broke_at == level["confirmed_at_utc_ms"]
        if event.details["kind"] == "INVALID_BOS":
            tried.append(event)
    # Some of them only by the wick: the bar closed back inside.
    assert any(
        (e.price_levels["close"] <= e.price_levels["level"]) == (e.direction == "LONG")
        for e in breaks
    )
    assert any(e.details["passed_before_final"] for e in breaks)
    assert len({e.event_id for e in events}) == len(events)


def test_after_a_change_of_character_comes_a_break_of_structure_never_another_one() -> None:
    """Either the new trend goes on, or price goes beyond the furthest point of the one before,
    and that has gone on: it takes the turn back."""
    turns = taken_back = 0
    for seed in range(21, 29):
        bars = walk(seed, 1200)
        strategy = SmcV1Structure(timeframe="5m", start_utc_ms=START)
        events = [event for bar in bars for event in strategy.on_bar("5m", bar)]
        trend, turned = None, False
        began = before = furthest = 0  # when the trend turned up or down, and the one before it
        for event in events:
            if event.type == "SWING_CONFIRMED" and turned and event.reason_code[:6] == "ZIGZAG":
                # A wick that failed to take the turn back is the furthest point from then on.
                if event.referenced_swings["swing"]["kind"] == (
                    "LOW" if trend == "LONG" else "HIGH"
                ):
                    level = event.price_levels["level"]
                    furthest = min(level, furthest) if trend == "LONG" else max(level, furthest)
                continue
            if event.type != "STRUCTURE_BREAK" or event.details["kind"] not in ("BOS", "CHOCH"):
                continue
            against = trend not in (None, event.direction)
            kind, past_start = event.details["kind"], event.details["past_start"]
            at = event.event_time_utc_ms
            broke_at = event.details.get("broke_at_utc_ms", event.detected_at_utc_ms)
            assert at == broke_at - M5
            if kind == "CHOCH":
                assert against and not turned
                own = [bar for bar in bars if began <= bar.open_utc_ms <= at]
                up = trend == "LONG"
                furthest = max(bar.high for bar in own) if up else min(bar.low for bar in own)
                before, began = began, at
                turns += 1
            elif against:
                assert turned and past_start
                assert event.price_levels["level"] == furthest
                began = before
                taken_back += 1
            else:
                assert not past_start
                began = began or at
            trend, turned = event.direction, kind == "CHOCH"
    assert turns > 60 and taken_back > 20


def test_both_directions_are_marked_by_the_same_rules() -> None:
    """The same bars upside down give the same marks upside down."""
    other = {"HIGH": "LOW", "LOW": "HIGH", "HH": "LL", "LL": "HH", "HL": "LH", "LH": "HL"}
    other |= {"LONG": "SHORT", "SHORT": "LONG", "IDM H": "IDM L", "IDM L": "IDM H"}
    for seed in range(21, 29):
        bars = walk(seed, 1200)
        # A bar that closes where it opened counts as a rising one: there is no telling.
        bars = [bar for bar in bars if bar.close != bar.open]
        top = max(bar.high for bar in bars) + 1
        flipped = [
            replace(
                bar,
                open=top - bar.open,
                high=top - bar.low,
                low=top - bar.high,
                close=top - bar.close,
            )
            for bar in bars
        ]
        marks = []
        for upside_down, series in ((False, bars), (True, flipped)):
            strategy = SmcV1Structure(timeframe="5m", start_utc_ms=START)
            seen = set()
            for event in (event for bar in series for event in strategy.on_bar("5m", bar)):
                names = [
                    event.details.get(key) for key in ("kind", "name", "label", "inducement")
                ] + [event.direction]
                if upside_down:
                    names = [other.get(name or "", name) for name in names]
                prices = [
                    event.price_levels[key]
                    for key in ("level", "edge", "middle")
                    if key in event.price_levels
                ]
                seen.add(
                    (
                        event.event_time_utc_ms,
                        event.detected_at_utc_ms,
                        event.type,
                        *(top - price if upside_down else price for price in prices),
                        *names,
                    )
                )
            marks.append(seen)
        # The very first swing can be a tie: a high and a low that stand out by as much.
        first, second = ({mark for mark in seen if mark[0] > 50 * M5} for seen in marks)
        assert first == second and len(first) > 40


def test_a_break_of_structure_goes_beyond_every_swing_of_the_trend() -> None:
    checked = 0
    for seed in (21, 22, 23, 24):
        strategy = SmcV1Structure(timeframe="5m", start_utc_ms=START)
        trend, furthest = None, None
        for event in (event for bar in walk(seed, 1200) for event in strategy.on_bar("5m", bar)):
            if event.type not in ("SWING_CONFIRMED", "STRUCTURE_BREAK"):
                continue
            sign = 1 if trend == "LONG" else -1
            level = event.price_levels["level"]
            if event.type == "SWING_CONFIRMED":
                kind = event.referenced_swings["swing"]["kind"]
                if (kind == "HIGH") == (trend == "LONG") and trend is not None:
                    assert furthest is not None
                    furthest = max(level, furthest, key=lambda price: price * sign)
            elif event.details["kind"] in ("BOS", "CHOCH"):
                if event.details["kind"] == "BOS" and trend == event.direction:
                    assert level == furthest
                    assert (event.price_levels["break"] - level) * sign > 0
                    checked += 1
                trend, furthest = event.direction, level
    assert checked > 50


def test_only_the_outer_swings_of_the_trend_are_reported() -> None:
    """A reported swing is beyond the last level of its side, or the first one against the
    trend after a new swing with it, or settled by a break. The detector finds many more."""
    left_out = turns = 0
    for seed in (21, 22, 23, 24):
        bars = walk(seed, 1200)
        strategy = SmcV1Structure(timeframe="5m", start_utc_ms=START)
        reported = [event for bar in bars for event in strategy.on_bar("5m", bar)]
        level: dict[str, int] = {}
        with_trend, pullback_next, turned = None, False, False
        for event in reported:
            if event.type not in ("SWING_CONFIRMED", "STRUCTURE_BREAK"):
                continue
            price = event.price_levels["level"]
            if event.type == "SWING_CONFIRMED":
                kind = event.referenced_swings["swing"]["kind"]
                sign = 1 if kind == "HIGH" else -1
                if event.reason_code in ("BOUNCE_BEFORE_CHOCH", "PULLBACK_BEFORE_BOS"):
                    assert kind != with_trend
                elif with_trend is not None and kind in level:
                    pullback = kind != with_trend and pullback_next and not turned
                    assert pullback or (price - level[kind]) * sign > 0
                level[kind], pullback_next = price, kind == with_trend
            elif event.details["kind"] in ("BOS", "CHOCH"):
                if event.details["kind"] == "CHOCH":
                    pullback_next = False
                    turns += 1
                turned = event.details["kind"] == "CHOCH"
                with_trend = "HIGH" if event.direction == "LONG" else "LOW"
                level[with_trend] = price
        detector = ZigZagDetector(
            depth=DEPTH, backstep=BACKSTEP, atr_multiple=ATR_MULTIPLE, range_length=RANGE_LENGTH
        )
        found = sum(len(detector.add(bar)) for bar in bars)
        left_out += found - sum(e.type == "SWING_CONFIRMED" for e in reported)
    assert left_out > 100 and turns > 10


def test_a_sweep_and_its_inducement_appear_with_the_break_that_takes_the_trend_on() -> None:
    before_final = taken_back = found = 0
    for seed in (21, 22, 24):
        bars = walk(seed, 1200)
        strategy = SmcV1Structure(timeframe="5m", start_utc_ms=START)
        events = [event for bar in bars for event in strategy.on_bar("5m", bar)]
        turning = breaks_of(events, "BOS", "CHOCH")
        sweeps = breaks_of(events, "LIQ_SWEEP")
        final = {
            (swing["kind"], swing["time_utc_ms"]): e.detected_at_utc_ms
            for e in events
            if (swing := e.referenced_swings.get("swing"))
        }
        found += len(sweeps)
        for event in sweeps:
            level, end = event.referenced_swings["level"], event.referenced_swings["inducement"]
            down = event.direction == "LONG"  # the trend it went against
            assert level["kind"] == end["kind"] == ("HIGH" if down else "LOW")
            assert event.details["inducement"] == ("IDM H" if down else "IDM L")
            # What came next in the structure after the level was gone through went with the trend.
            broke_at = event.details["broke_at_utc_ms"]
            after, *later = (b for b in turning if b.detected_at_utc_ms > broke_at)
            if after.details["kind"] == "CHOCH":
                # Or it seemed to have turned, and then went beyond where the turn had begun.
                after, taken_back = later[0], taken_back + 1
                assert after.details["past_start"]
            assert after.details["kind"] == "BOS" and after.direction == (
                "SHORT" if down else "LONG"
            )
            # Told on that very bar, whether or not the detector has the swing by then.
            assert (
                event.detected_at_utc_ms == after.detected_at_utc_ms == end["confirmed_at_utc_ms"]
            )
            before_final += (
                final.get((end["kind"], end["time_utc_ms"]), 0) > event.detected_at_utc_ms
            )
            # The furthest point from the level to that break.
            between = [
                bar.high if down else -bar.low
                for bar in bars
                if level["time_utc_ms"] < bar.open_utc_ms < after.event_time_utc_ms
            ]
            assert max(between) <= (end["price"] if down else -end["price"])
        # Every break against the trend that did not turn it is told of: none is left open.
        ends = {
            (s["kind"], s["time_utc_ms"])
            for e in sweeps
            if (s := e.referenced_swings["inducement"])
        }
        for event in breaks_of(events, "CHOCH"):
            level = event.referenced_swings["level"]
            if not event.details["past_start"]:
                assert (level["kind"], level["time_utc_ms"]) not in ends
    assert 0 < before_final < found and 0 < taken_back < found


def test_a_wick_beyond_the_high_a_pullback_began_at_ends_it_at_once() -> None:
    """In an up trend, below the last low and then above the high after it. The low in between
    is no final swing yet, and nothing waits for it."""
    closes = [100, 104] * 10  # an average true range to measure with
    closes += [90, 80, 70, 60, 50, 60, 70, 80, 90, 100]  # a low
    closes += [110, 120, 130, 140, 150, 140, 130, 120, 110, 100]  # a high
    closes += [110, 120, 130, 140, 150, 160, 170, 180]  # above it: the trend is up
    closes += [170, 160, 150, 140, 130, 110, 90]  # below the low of 98, to 88
    closes += [130, 150, 190]  # and above the high of 182, on the third bar
    closes += [186, 180, 170, 160, 150, 140]
    bars = [
        Bar(at * M5, (at + 1) * M5, close, close + 2, close - 2, close)
        for at, close in enumerate(closes)
    ]
    strategy = SmcV1Structure(timeframe="5m", start_utc_ms=0)
    told = [(bar, event) for bar in bars for event in strategy.on_bar("5m", bar)]
    (sweep,) = (event for _, event in told if event.event_id.startswith("LS-"))
    assert sweep.price_levels["level"] == 98
    assert sweep.referenced_swings["inducement"]["price"] == 88
    # Both on the first bar whose wick is above the high, three bars after the low.
    on = next(bar for bar in bars[50:] if bar.high > 182)
    assert sweep.detected_at_utc_ms == on.close_utc_ms
    at_once = [event for bar, event in told if bar is on]
    assert [event.event_id.split("-")[0] for event in at_once] == ["BS", "LS", "OB"]
    broken, _, block = at_once
    assert (broken.price_levels["level"], broken.details["kind"]) == (182, "BOS")
    # The wave down to that low began at the high: its lower half is the order block.
    assert block.referenced_swings["start"]["price"] == 182
    assert block.price_levels == {"edge": 88, "middle": 135} and block.direction == "LONG"
    # The low becomes a swing later, at the same place and under its ordinary name.
    low = next(e for _, e in told if e.type == "SWING_CONFIRMED" and e.price_levels["level"] == 88)
    assert low.detected_at_utc_ms > on.close_utc_ms and low.details["label"] == "LL"


def test_the_client_s_chart_is_marked_as_the_client_drew_it() -> None:
    bars = to_bars(BEFORE + CHART)
    first = len(BEFORE)
    strategy = SmcV1Structure(timeframe="1H", start_utc_ms=0)
    by_close = {bar.close_utc_ms: at - first for at, bar in enumerate(bars)}
    marks: list[tuple[str, int, int]] = []  # what, on which bar of the chart, known on which
    for event in (event for bar in bars for event in strategy.on_bar("1H", bar)):
        known = by_close[event.detected_at_utc_ms]
        at = event.event_time_utc_ms // M5 - first
        if event.type == "SWING_CONFIRMED":
            marks.append((event.details.get("name") or event.details["label"], at, known))
        elif event.type == "ORDER_BLOCK":
            start = event.referenced_swings["start"]["time_utc_ms"] // M5 - first
            marks.append((f"OB from {start}", at, known))
        elif event.type == "ORDER_BLOCK_ENDED":
            of = event.referenced_swings["inducement"]["time_utc_ms"] // M5 - first
            marks.append((f"{event.reason_code} OB of {of}", at, known))
        else:
            level = event.referenced_swings["level"]["time_utc_ms"] // M5 - first
            marks.append((f"{event.details['kind']} of {level}", at, known))
            if "inducement" in event.referenced_swings:
                end = event.referenced_swings["inducement"]["time_utc_ms"] // M5 - first
                marks.append((event.details["inducement"], end, known))
    assert [mark for mark in marks if mark[2] >= 20] == [
        ("HH", 20, 23),
        ("CLOSED_BACK OB of 15", 26, 26),
        # Below the low of 15 and then above the high of 20.
        ("BOS of 20", 30, 30),
        ("LIQ_SWEEP of 15", 25, 30),
        ("IDM L", 25, 30),
        ("OB from 20", 25, 30),
        ("LL", 25, 31),
        ("HH", 30, 33),
        # The first time below the low of 25 says nothing, the second time is the CHoCH.
        ("LL", 32, 37),
        ("CHOCH of 32", 43, 43),
        ("NEW TREND", 36, 43),
        ("CLOSED_THROUGH OB of 25", 43, 43),
        # Above the NEW TREND and then below the low. Not above the HH of 30, so it is no HH.
        ("LL", 43, 46),
        ("LH", 51, 55),
        # Only the wick of 66 is below the low of 43, and the bar after it closes there.
        ("BOS of 43", 66, 67),
        ("LIQ_SWEEP of 36", 45, 67),
        ("IDM H", 51, 67),
        # The client's own box: the upper half of the wave from the low of 43 up to IDM H.
        ("OB from 43", 51, 67),
        # The down trend goes on, and has a sweep of its own.
        ("LL", 66, 68),
        ("BOS of 66", 68, 68),
        ("LH", 67, 69),
        # The bar of 77 closed inside the box, and this one below it.
        ("CLOSED_BACK OB of 51", 78, 78),
        ("LL", 68, 79),
        ("HH", 78, 84),
        ("BOS of 68", 85, 85),
        ("LIQ_SWEEP of 67", 77, 85),
        ("IDM H", 78, 85),
        ("OB from 68", 78, 85),
        ("LL", 86, 89),
        ("LH", 88, 91),
    ]


def test_every_inducement_brings_an_order_block_and_there_is_one_at_a_time() -> None:
    begun = again = 0
    ends: Counter[str] = Counter()
    for seed in range(21, 27):
        bars = walk(seed, 1200)
        strategy = SmcV1Structure(timeframe="5m", start_utc_ms=START)
        standing: StrategyEvent | None = None
        entered = False
        for bar in bars:
            told = strategy.on_bar("5m", bar)
            blocks = [e for e in told if e.type.startswith("ORDER_BLOCK")]
            named = [
                e.referenced_swings["inducement"] for e in told if e.event_id.startswith("LS-")
            ]
            for event in blocks:
                start, end = (event.referenced_swings[key] for key in ("start", "inducement"))
                sign = 1 if end["kind"] == "HIGH" else -1
                edge, middle = event.price_levels["edge"], event.price_levels["middle"]
                assert event.detected_at_utc_ms == bar.close_utc_ms
                assert event.direction == ("SHORT" if sign == 1 else "LONG")
                if event.type == "ORDER_BLOCK_ENDED":
                    # It says again which block it was, and ends the one there is.
                    assert standing is not None and event.price_levels == standing.price_levels
                    assert event.referenced_swings == standing.referenced_swings
                    assert event.details["began_at_utc_ms"] == standing.detected_at_utc_ms
                    if (bar.close - edge) * sign > 0:
                        assert event.reason_code == "CLOSED_THROUGH"
                    elif entered and (bar.close - middle) * sign < 0:
                        assert event.reason_code == "CLOSED_BACK"
                    else:
                        assert event.reason_code == "NEW_INDUCEMENT" and named
                    ends[event.reason_code] += 1
                    standing = None
                    continue
                assert standing is None and end in named
                assert start["kind"] != end["kind"] and start["time_utc_ms"] < end["time_utc_ms"]
                # From 0 % to 50 % of the wave, and nothing of the wave is beyond the inducement.
                assert edge == end["price"] and (edge - middle) * sign > 0
                assert abs(2 * middle - edge - start["price"]) <= 1
                wave = [
                    b for b in bars if start["time_utc_ms"] <= b.open_utc_ms <= end["time_utc_ms"]
                ]
                assert max(b.high * sign if sign == 1 else -b.low for b in wave) == edge * sign
                standing, entered, begun = event, False, begun + 1
            if standing is not None and standing.detected_at_utc_ms < bar.close_utc_ms:
                # Still there: no bar has closed inside it before, or this one did as well.
                sign = 1 if standing.direction == "SHORT" else -1
                edge, middle = (sign * standing.price_levels[key] for key in ("edge", "middle"))
                assert sign * bar.close <= edge and (not entered or sign * bar.close >= middle)
                entered = sign * bar.close >= middle
            again += len(named) > 0 and not blocks
    assert begun > 60 and again < 5
    assert len(ends) == 3 and min(ends.values()) > 5


def test_a_state_from_before_there_were_order_blocks_goes_on() -> None:
    _, whole = run()
    first, _ = run(400)
    saved = json.loads(json.dumps(first.state_json()))
    del saved["order_block"]
    second = SmcV1Structure.create(RunnerSettings("5m", "5m", START, 10**15, {}), saved)
    later = [event for bar in BARS[400:] for event in second.on_bar("5m", bar)]
    expected = [e for e in whole if e.detected_at_utc_ms > BARS[399].close_utc_ms]
    plain = [e for e in expected if not e.type.startswith("ORDER_BLOCK")]
    assert [e for e in later if not e.type.startswith("ORDER_BLOCK")] == plain
    # The block that stood by then is not known; soon they are the same.
    soon = BARS[600].close_utc_ms
    assert [e for e in later if e.detected_at_utc_ms > soon] == [
        e for e in expected if e.detected_at_utc_ms > soon
    ]


def test_a_new_trend_starts_from_the_bounce_before_the_change_of_character() -> None:
    """It is the level against the new trend until that has a break of structure. That one
    comes with a sweep of it, or names the pullback that stayed inside. The swing that was
    broken and the bar that broke it are not part of the bounce."""
    at = {bar.open_utc_ms: number for number, bar in enumerate(BARS)}
    bounces = pullbacks = swept = 0
    for seed in range(21, 29):
        bars = walk(seed, 1200)
        strategy = SmcV1Structure(timeframe="5m", start_utc_ms=START)
        start: dict[str, Any] | None = None
        for bar in bars:
            events = strategy.on_bar("5m", bar)
            kinds = {e.details["kind"]: e for e in events if "kind" in e.details}
            points = {e.reason_code: e.referenced_swings.get("swing") for e in events}
            if "BOS" in kinds and kinds["BOS"].details["past_start"]:
                start = None  # the turn was taken back
            if "LIQ_SWEEP" in kinds and start is not None:
                # Only the level the turn gave can be swept by the first break after it.
                assert kinds["LIQ_SWEEP"].referenced_swings["level"] == start
                assert "PULLBACK_BEFORE_BOS" not in points
                swept += 1
            elif "BOS" in kinds and start is not None:
                pullback = points["PULLBACK_BEFORE_BOS"]
                assert pullback is not None and pullback["kind"] == start["kind"]
                sign = 1 if start["kind"] == "HIGH" else -1
                assert (pullback["price"] - start["price"]) * sign <= 0
                pullbacks += 1
            if "BOS" in kinds:
                start = None
            if "CHOCH" in kinds:
                start = points["BOUNCE_BEFORE_CHOCH"]
                assert start is not None
                sign = 1 if start["kind"] == "HIGH" else -1
                assert kinds["CHOCH"].direction == ("SHORT" if sign == 1 else "LONG")
                broken = kinds["CHOCH"].referenced_swings["level"]
                between = bars[at[broken["time_utc_ms"]] + 1 : at[bar.open_utc_ms]]
                assert start["price"] * sign == max(
                    b.high if sign == 1 else -b.low for b in between
                )
                bounces += 1
    assert min(bounces, pullbacks, swept) > 10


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
    (pending,) = strategy.pending_swings()
    assert pending.timeframe == "5m"
    assert strategy.waiting_setups() == []
    assert "SIGNAL_READY" not in {e.type for e in events}
    described = registry.get_strategy(STRATEGY_ID, VERSION)
    assert described is not None and not described.gives_signals
    assert described.any_timeframe  # a chart of any timeframe can show its own structure
    assert described.timeframe_count == 1 and described.resolve_params(None) is None


def test_it_runs_behind_the_common_interface() -> None:
    runner = runners.build_runner(
        STRATEGY_ID, VERSION, RunnerSettings("5m", "5m", START, 10**15, {}), None
    )
    assert runner.feeds == ("5m",)
    _, expected = run()
    assert [event for bar in BARS for event in runner.on_bar("5m", bar)] == expected


def test_it_takes_the_bars_of_its_own_timeframe_only() -> None:
    assert SmcV1Structure(timeframe="1H", start_utc_ms=0).feeds == ("1H",)
    with pytest.raises(ValueError):
        SmcV1Structure(timeframe="5m", start_utc_ms=0).on_bar("1D", BARS[0])


def test_state_saved_with_several_timeframes_continues_on_the_session_s_own() -> None:
    """v0.1.10 and v0.1.11 stored four more timeframes with every session."""
    _, expected = run()
    first, events = run(400)
    own = first.state_json()
    saved = json.loads(
        json.dumps(
            {
                "frames": {
                    "5m": own,
                    "1H": SmcV1Structure(timeframe="1H", start_utc_ms=START).state_json(),
                }
            }
        )
    )
    second = SmcV1Structure.create(RunnerSettings("5m", "5m", START, 10**15, {}), saved)
    assert second.feeds == ("5m",)
    assert second.state_json() == own
    events += [event for bar in BARS[400:] for event in second.on_bar("5m", bar)]
    assert events == expected
