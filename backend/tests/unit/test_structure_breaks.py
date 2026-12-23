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


def test_a_level_passed_before_it_was_known_breaks_on_the_bar_that_made_it_known() -> None:
    watch = BreakWatch(wicks=True)
    watch.on_swing(low(90, 0))
    assert kinds(watch, bar(3, 80)) == [("BOS", "SHORT")]
    # The high of 100 became known only now; a wick had already reached 104.
    watch.on_swing(high(100, 4), passed=104)
    (found,) = watch.on_bar(bar(8, 95))
    assert (found.kind, found.direction, found.price, found.close) == ("CHOCH", "LONG", 104, 95)
    assert found.passed_before_known
    # Once only.
    assert kinds(watch, bar(9, 110)) == []


def test_a_bar_that_goes_through_itself_is_not_marked_as_passed_before() -> None:
    watch = BreakWatch(wicks=True)
    watch.on_swing(high(100, 4), passed=104)
    (found,) = watch.on_bar(bar(8, 95, high=103))
    assert (found.price, found.passed_before_known) == (103, False)


def test_what_was_passed_does_not_carry_to_a_later_bar_or_count_for_closes() -> None:
    watch = BreakWatch()
    watch.on_swing(high(100, 4), passed=104)
    assert kinds(watch, bar(8, 95, high=103)) == []
    assert kinds(watch, bar(9, 101)) == [("BOS", "LONG")]


# --------------------------------------------------- first break against the trend


def gone_above() -> BreakWatch:
    """A down trend whose latest high, 132 at 30, was just gone above for the first time."""
    watch = BreakWatch(wicks=True, sweep_first=True)
    watch.on_swing(high(150, 0))
    watch.on_swing(low(125, 10))
    assert kinds(watch, bar(20, 120)) == [("BOS", "SHORT")]
    watch.on_swing(low(118, 22))
    watch.on_swing(high(132, 30))
    # Nothing is said yet: it can still turn out either way.
    assert kinds(watch, bar(40, 131, high=133)) == []
    assert watch.swept() == []
    return watch


def test_the_first_break_against_the_trend_does_not_turn_it_and_is_not_reported() -> None:
    watch = gone_above()
    assert watch.state.trend == "DOWN"
    # The level is used up, and price going further says nothing either.
    assert kinds(watch, bar(41, 135)) == []


def test_sweep_and_inducement_are_reported_together_when_the_trend_goes_on() -> None:
    watch = gone_above()
    watch.on_swing(high(136, 44))
    assert kinds(watch, bar(46, 125)) == [] and watch.swept() == []
    assert kinds(watch, bar(50, 117)) == [("BOS", "SHORT")]
    (sweep,) = watch.swept()
    assert sweep.inducement == high(136, 44)
    crossing = sweep.crossing
    assert (crossing.kind, crossing.direction, crossing.level) == (
        "LIQ_SWEEP",
        "LONG",
        high(132, 30),
    )
    # As it was on the bar that went through the level, not on the one that settled it.
    assert (crossing.bar_open_utc_ms, crossing.price, crossing.close) == (40, 133, 131)
    assert watch.swept() == []  # told once
    # That starts over: the next break up is again not believed.
    watch.on_swing(low(115, 52))
    watch.on_swing(high(126, 56))
    assert kinds(watch, bar(60, 127)) == []
    assert watch.state.trend == "DOWN"


def test_beyond_the_high_the_move_ended_at_the_trend_turns_and_there_was_no_sweep() -> None:
    watch = gone_above()
    watch.on_swing(high(136, 44))
    watch.on_swing(low(128, 48))
    assert kinds(watch, bar(50, 135, high=136)) == []  # exactly on it
    (found,) = watch.on_bar(bar(51, 135, high=137))
    assert (found.kind, found.direction, found.level) == ("CHOCH", "LONG", high(136, 44))
    assert watch.swept() == []
    assert watch.state.trend == "UP"
    # The other way round: down through a low, then on with the up trend.
    assert kinds(watch, bar(60, 127)) == []
    watch.on_swing(low(122, 64))
    watch.on_swing(high(134, 68))
    assert kinds(watch, bar(70, 135)) == [("BOS", "LONG")]
    (sweep,) = watch.swept()
    assert (sweep.crossing.level, sweep.inducement) == (low(128, 48), low(122, 64))


def test_a_break_of_structure_without_a_break_against_the_trend_before_it_is_no_sweep() -> None:
    watch = BreakWatch(wicks=True, sweep_first=True)
    watch.on_swing(low(125, 10))
    watch.on_bar(bar(20, 120))
    watch.on_swing(high(132, 22))
    watch.on_swing(low(118, 24))
    assert kinds(watch, bar(30, 117)) == [("BOS", "SHORT")]
    assert watch.swept() == []


def test_inner_swings_after_the_move_ended_are_gone_through_without_a_word() -> None:
    watch = gone_above()
    watch.on_swing(high(136, 44))
    watch.on_swing(low(128, 48))
    watch.on_swing(high(133, 52))
    assert kinds(watch, bar(60, 134)) == []
    assert watch.state.trend == "DOWN"
    found = watch.on_bar(bar(61, 137))  # where the move ended, though a newer high is known
    assert [(f.kind, f.level) for f in found] == [("CHOCH", high(136, 44))]


def test_a_swing_from_before_the_break_is_not_where_the_move_ended() -> None:
    watch = gone_above()  # on the bar at 40
    # Formed before it, final only now, and below the level.
    watch.on_swing(high(131, 36))
    assert watch.state.against is not None and watch.state.against.end is None
    watch.on_swing(high(136, 44))
    assert watch.state.against.end == high(136, 44)


def test_a_later_high_below_the_level_can_turn_the_trend_but_is_no_inducement() -> None:
    watch = gone_above()
    watch.on_swing(high(131, 44))  # the detector kept no swing at the move's own extreme
    assert kinds(watch, bar(50, 117)) == [("BOS", "SHORT")]
    assert watch.swept() == []
    watch = gone_above()
    watch.on_swing(high(131, 44))
    assert kinds(watch, bar(50, 134)) == [("CHOCH", "LONG")]


def test_a_sweep_waits_for_its_inducement_to_be_final() -> None:
    watch = gone_above()
    assert kinds(watch, bar(42, 117)) == [("BOS", "SHORT")]
    assert watch.swept() == []
    again = BreakWatch(
        wicks=True,
        sweep_first=True,
        state=BreakWatchState.from_json(json.loads(json.dumps(watch.state.to_json()))),
    )
    again.on_swing(high(136, 41))
    assert kinds(again, bar(48, 116)) == []
    (sweep,) = again.swept()
    assert (sweep.crossing.level, sweep.inducement) == (high(132, 30), high(136, 41))
    # That one is over: this high is an ordinary level again, and gone above for the first time.
    assert kinds(again, bar(50, 137)) == []
    assert again.state.trend == "DOWN"
    assert again.state.against is not None and again.state.unfinished is None


def test_a_high_formed_after_the_trend_went_on_is_no_inducement() -> None:
    watch = gone_above()
    assert kinds(watch, bar(42, 117)) == [("BOS", "SHORT")]
    watch.on_swing(high(136, 46))
    watch.on_bar(bar(50, 125))
    assert watch.swept() == [] and watch.state.unfinished is None


def test_the_end_passed_before_it_was_final_turns_the_trend_when_it_is() -> None:
    watch = gone_above()
    watch.on_swing(high(136, 44), passed=139)
    (found,) = watch.on_bar(bar(50, 130))
    assert (found.kind, found.price, found.passed_before_known) == ("CHOCH", 139, True)


def test_sweep_state_round_trips_and_older_states_still_load() -> None:
    watch = gone_above()
    watch.on_swing(high(136, 44))
    saved = json.loads(json.dumps(watch.state.to_json()))
    assert BreakWatchState.from_json(saved) == watch.state
    old = {
        key: saved[key] for key in ("trend", "high", "high_broken", "low", "low_broken")
    }  # as saved before sweeps existed
    loaded = BreakWatchState.from_json(old)
    assert loaded.trend == "DOWN"
    assert loaded.against is loaded.unfinished is None
