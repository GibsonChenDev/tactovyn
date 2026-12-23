"""Break of structure and change of character: which is which, what counts as a break,
and that a level breaks once."""

from __future__ import annotations

import json

from app.domain.strategy.events import Bar, Swing
from app.domain.strategy.structure.breaks import BreakWatch, BreakWatchState


def high(price: int, at: int) -> Swing:
    return Swing("HIGH", at, price, at + 2)


def low(price: int, at: int) -> Swing:
    return Swing("LOW", at, price, at + 2)


def bar(
    at: int,
    close: int,
    *,
    open_: int | None = None,
    high: int | None = None,
    low: int | None = None,
) -> Bar:
    open_ = close if open_ is None else open_
    return Bar(
        at,
        at + 1,
        open_,
        max(open_, close) if high is None else high,
        min(open_, close) if low is None else low,
        close,
    )


def kinds(watch: BreakWatch, candle: Bar) -> list[tuple[str, str]]:
    return [(found.kind, found.direction) for found in watch.on_bar(candle)]


def test_the_first_break_sets_the_trend_and_is_a_break_of_structure() -> None:
    watch = BreakWatch()
    watch.on_swing(low(100, 0))
    watch.on_swing(high(150, 10))
    assert kinds(watch, bar(20, 140)) == []
    assert kinds(watch, bar(21, 151)) == [("BOS", "LONG")]
    assert watch.state.trend == "UP"


def test_a_break_against_the_trend_is_a_change_of_character_and_turns_it() -> None:
    watch = BreakWatch()
    watch.on_swing(low(100, 0))
    watch.on_swing(high(150, 10))
    watch.on_bar(bar(20, 151))  # trend up
    watch.on_swing(low(130, 30))
    found = watch.on_bar(bar(40, 129))
    assert [(f.kind, f.direction, f.level, f.close) for f in found] == [
        ("CHOCH", "SHORT", low(130, 30), 129)
    ]
    assert found[0].bar_open_utc_ms == 40 and found[0].known_at_utc_ms == 41
    assert watch.state.trend == "DOWN"
    # With the new trend the next break down is a break of structure.
    watch.on_swing(low(110, 50))
    assert kinds(watch, bar(60, 105)) == [("BOS", "SHORT")]
    # And a close back above the latest high turns it again.
    watch.on_swing(high(125, 70))
    assert kinds(watch, bar(80, 126)) == [("CHOCH", "LONG")]


def test_only_a_close_strictly_beyond_the_level_counts() -> None:
    watch = BreakWatch()
    watch.on_swing(high(150, 10))
    assert kinds(watch, bar(20, 149, high=200)) == []  # a wick through it
    assert kinds(watch, bar(21, 150)) == []  # a close exactly on it
    assert kinds(watch, bar(22, 151)) == [("BOS", "LONG")]


def test_with_wicks_the_high_or_low_of_the_bar_counts() -> None:
    watch = BreakWatch(wicks=True)
    watch.on_swing(high(150, 10))
    found = watch.on_bar(bar(20, 149, high=151))
    assert [(f.kind, f.price, f.close) for f in found] == [("BOS", 151, 149)]


def test_a_level_breaks_once_until_a_newer_swing_replaces_it() -> None:
    watch = BreakWatch()
    watch.on_swing(high(150, 10))
    assert kinds(watch, bar(20, 151)) == [("BOS", "LONG")]
    assert kinds(watch, bar(21, 160)) == []
    watch.on_swing(high(170, 30))
    assert kinds(watch, bar(40, 171)) == [("BOS", "LONG")]


def test_a_newer_swing_replaces_an_unbroken_level() -> None:
    watch = BreakWatch()
    watch.on_swing(high(150, 10))
    watch.on_swing(high(140, 30))
    found = watch.on_bar(bar(40, 145))
    assert [f.level for f in found] == [high(140, 30)]


def test_a_swing_and_the_close_beyond_it_can_be_known_together() -> None:
    watch = BreakWatch()
    watch.on_swing(high(150, 10))
    assert kinds(watch, bar(12, 155)) == [("BOS", "LONG")]


def test_state_round_trips_through_json() -> None:
    watch = BreakWatch()
    watch.on_swing(low(100, 0))
    watch.on_swing(high(150, 10))
    watch.on_bar(bar(20, 151))
    saved = json.loads(json.dumps(watch.state.to_json()))
    again = BreakWatch(state=BreakWatchState.from_json(saved))
    assert again.state == watch.state
    assert kinds(again, bar(30, 99)) == [("CHOCH", "SHORT")]
