"""Break of structure and change of character: which is which, what counts as a break,
and that a level breaks once."""

from __future__ import annotations

import json
from typing import Any

import pytest

from app.domain.strategy.events import Bar, Swing
from app.domain.strategy.structure.breaks import BreakWatch, BreakWatchState, OpenSweep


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


def test_sweep_and_inducement_are_reported_with_the_break_that_takes_the_trend_on() -> None:
    watch = gone_above()
    assert kinds(watch, bar(44, 134, high=136)) == []
    assert kinds(watch, bar(46, 125)) == [] and watch.swept() == []
    # No swing is final yet at the move's end, and none is needed.
    assert kinds(watch, bar(50, 117)) == [("BOS", "SHORT")]
    (sweep,) = watch.swept()
    assert sweep.inducement == Swing("HIGH", 44, 136, 51)
    crossing = sweep.crossing
    assert (crossing.kind, crossing.direction, crossing.level) == (
        "LIQ_SWEEP",
        "LONG",
        high(132, 30),
    )
    # As it was on the bar that went through the level, not on the one that settled it.
    assert (crossing.bar_open_utc_ms, crossing.price, crossing.close) == (40, 133, 131)
    assert watch.swept() == []  # told once
    # The detector catches up: nothing more is said of it, and the high is an ordinary level.
    watch.on_swing(high(136, 44))
    assert kinds(watch, bar(51, 116)) == [] and watch.swept() == []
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
    assert kinds(watch, bar(64, 123, low=122)) == []
    watch.on_swing(high(134, 68))
    assert kinds(watch, bar(70, 135)) == [("BOS", "LONG")]
    (sweep,) = watch.swept()
    assert sweep.crossing.level == low(128, 48)
    assert sweep.inducement == Swing("LOW", 64, 122, 71)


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
    (sweep,) = watch.swept()
    assert sweep.inducement == Swing("HIGH", 40, 133, 51)  # the wick that swept the level
    watch = gone_above()
    watch.on_swing(high(131, 44))
    assert kinds(watch, bar(50, 134)) == [("CHOCH", "LONG")]


def test_the_wick_of_the_bar_that_goes_on_counts_only_when_it_came_first() -> None:
    # A falling bar is taken to have made its high before its low, a rising one after.
    for open_, close, expected in ((130, 117, (50, 140)), (116, 119, (40, 133))):
        watch = gone_above()
        assert kinds(watch, bar(50, close, open_=open_, high=140, low=115)) == [("BOS", "SHORT")]
        (sweep,) = watch.swept()
        assert (sweep.inducement.time_utc_ms, sweep.inducement.price) == expected


def test_a_level_passed_before_it_was_known_is_swept_up_to_the_furthest_wick() -> None:
    watch = BreakWatch(wicks=True, sweep_first=True)
    watch.on_swing(low(125, 10))
    watch.on_bar(bar(20, 120))
    watch.on_swing(low(118, 22))
    watch.on_swing(high(132, 30), passed=138, passed_at=36)
    assert kinds(watch, bar(40, 131, high=133)) == []  # beyond it again, but less far
    assert kinds(watch, bar(50, 117)) == [("BOS", "SHORT")]
    (sweep,) = watch.swept()
    assert (sweep.inducement.time_utc_ms, sweep.inducement.price) == (36, 138)


def test_when_it_waits_for_the_point_the_move_began_at() -> None:
    watch = gone_above()
    watch.state.low_broken = True
    assert watch.waits_for(low(118, 22), bar(46, 125))
    assert not watch.waits_for(high(136, 44), bar(46, 125))
    # A bar that breaks the watched low says by itself that the trend has gone on.
    watch.state.low_broken = False
    assert watch.waits_for(low(118, 22), bar(46, 125))
    assert not watch.waits_for(low(118, 22), bar(46, 117))
    # Once the move has ended at a swing, that swing and the watched low decide.
    watch.on_swing(high(136, 44))
    assert not watch.waits_for(low(118, 22), bar(46, 125))
    assert not BreakWatch(wicks=True, sweep_first=True).waits_for(low(118, 22), bar(46, 125))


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
    assert loaded.against is loaded.untold is None


def as_saved_before(sweep: OpenSweep, *, went_on: int | None = None) -> dict[str, Any]:
    """An open sweep as v0.1.11 and v0.1.12 of the program saved it."""
    data = sweep.to_json()
    del data["furthest"]
    return {**data, "went_on_utc_ms": went_on}


def test_a_sweep_saved_by_an_older_version_gets_its_furthest_wick_from_the_bars() -> None:
    watch = gone_above()
    assert watch.state.against is not None
    seen = [bar(28, 139), bar(40, 131, high=133), bar(44, 134, high=136), bar(46, 125)]
    saved = {**watch.state.to_json(), "against": as_saved_before(watch.state.against)}
    state = BreakWatchState.from_json(json.loads(json.dumps(saved)), seen)
    again = BreakWatch(wicks=True, sweep_first=True, state=state)
    assert kinds(again, bar(50, 117)) == [("BOS", "SHORT")]
    (sweep,) = again.swept()
    assert (sweep.inducement.time_utc_ms, sweep.inducement.price) == (44, 136)


def test_a_sweep_an_older_version_still_waited_with_is_told_with_the_next_bar() -> None:
    watch = gone_above()
    assert watch.state.against is not None
    seen = [bar(40, 131, high=133), bar(44, 134, high=136), bar(46, 117), bar(48, 137)]
    waiting = as_saved_before(watch.state.against, went_on=46)
    saved = {**watch.state.to_json(), "against": None, "unfinished": waiting}
    state = BreakWatchState.from_json(json.loads(json.dumps(saved)), seen)
    again = BreakWatch(wicks=True, sweep_first=True, state=state)
    assert kinds(again, bar(50, 120)) == []
    (sweep,) = again.swept()
    assert (sweep.inducement.time_utc_ms, sweep.inducement.price) == (44, 136)
    assert "unfinished" not in again.state.to_json()
    again.on_bar(bar(51, 120))
    assert again.swept() == []


# ------------------------------------------- a break of structure beyond the extreme


def pulled_back() -> BreakWatch:
    """Outer swings only. An up trend: a high of 150 at 10, the pullback to 120, which was
    then gone below to 118, and that move's end, 110 at 24."""
    watch = BreakWatch(wicks=True, sweep_first=True, outer_only=True)
    watch.on_swing(high(130, 0))
    assert kinds(watch, bar(5, 131)) == [("BOS", "LONG")]
    assert watch.on_swing(low(105, 6)) and watch.on_swing(high(150, 10))
    assert watch.on_swing(low(120, 14))  # above the low before it: the pullback all the same
    assert kinds(watch, bar(20, 118)) == [] and watch.state.against is not None
    assert watch.on_swing(low(110, 24))
    return watch


def test_swings_between_the_high_and_the_pullback_do_not_count() -> None:
    watch = BreakWatch(wicks=True, sweep_first=True, outer_only=True)
    # Before the first break there is no trend, and every swing counts.
    assert watch.on_swing(high(130, 0)) and watch.on_swing(low(105, 2))
    assert watch.on_swing(high(125, 4)) and watch.on_swing(low(110, 6))
    watch.on_bar(bar(8, 131))
    assert watch.on_swing(high(150, 10)) and watch.on_swing(low(120, 14))
    for inner in (high(140, 18), low(125, 22), high(150, 26), low(120, 30)):
        assert not watch.on_swing(inner)
    assert (watch.state.high, watch.state.low) == (high(150, 10), low(120, 14))
    # Beyond either end they do.
    assert watch.on_swing(low(119, 34)) and watch.on_swing(high(151, 38))
    assert watch.on_swing(low(130, 42))  # the pullback from the new high


def test_above_an_inner_high_is_no_break_of_structure_only_above_the_higher_high() -> None:
    watch = pulled_back()
    assert not watch.on_swing(high(140, 30))
    assert kinds(watch, bar(40, 141)) == [] and watch.swept() == []
    assert kinds(watch, bar(41, 150)) == []  # exactly on the HH
    (found,) = watch.on_bar(bar(42, 151))
    assert (found.kind, found.direction, found.level) == ("BOS", "LONG", high(150, 10))
    (sweep,) = watch.swept()
    assert (sweep.crossing.level, sweep.inducement.price) == (low(120, 14), 118)


def test_an_inner_high_that_was_passed_before_it_was_final_says_nothing_either() -> None:
    watch = pulled_back()
    assert not watch.on_swing(high(142, 36), passed=145, passed_at=38)
    assert kinds(watch, bar(40, 141)) == [] and watch.state.high == high(150, 10)


def test_after_a_turn_no_high_counts_until_the_new_trend_has_a_low_of_its_own() -> None:
    watch = pulled_back()
    assert not watch.on_swing(high(140, 30))
    assert kinds(watch, bar(40, 109)) == [("CHOCH", "SHORT")]
    # Between the HH and the low that was broken: inner ones, before the turn and after it.
    assert not watch.on_swing(high(138, 34))
    assert watch.state.high == high(150, 10)
    assert kinds(watch, bar(41, 141)) == [] and watch.state.against is None
    assert watch.on_swing(low(105, 42)) and watch.on_swing(high(125, 46))
    # That is the first level against the new trend.
    assert kinds(watch, bar(50, 126)) == [] and watch.state.against is not None
    assert kinds(watch, bar(60, 104)) == [("BOS", "SHORT")]
    (sweep,) = watch.swept()
    assert sweep.crossing.level == high(125, 46)


def test_whose_turn_it_is_round_trips() -> None:
    watch = pulled_back()
    saved = json.loads(json.dumps(watch.state.to_json()))
    assert saved["extended"] is False and BreakWatchState.from_json(saved) == watch.state
    # Saved before it was kept: the last of the two swings says it.
    del saved["extended"]
    assert not BreakWatchState.from_json(saved).extended
    saved["high"] = high(160, 50).as_dict()
    assert BreakWatchState.from_json(saved).extended


def test_it_does_not_wait_for_an_inner_point() -> None:
    watch = BreakWatch(wicks=True, sweep_first=True, outer_only=True)
    watch.on_swing(high(130, 0))
    watch.on_swing(low(120, 2))
    watch.on_bar(bar(5, 131))
    watch.on_bar(bar(20, 118))
    assert watch.waits_for(high(150, 10), bar(24, 125))  # the HH above 130 is not final yet
    assert not watch.waits_for(high(128, 3), bar(24, 129))  # from before the break
    watch.on_swing(high(150, 10))
    assert not watch.waits_for(high(140, 22), bar(24, 125))


def test_a_high_from_before_the_break_that_is_final_only_after_it_is_no_new_level() -> None:
    watch = pulled_back()
    assert kinds(watch, bar(42, 151)) == [("BOS", "LONG")]
    # A high of 145 formed at 38, below the HH of 150 that has just been broken.
    assert not watch.on_swing(high(145, 38), passed=151, passed_at=42)
    assert kinds(watch, bar(43, 149)) == []
    assert watch.on_swing(high(155, 44))
    assert kinds(watch, bar(50, 156)) == [("BOS", "LONG")]


def test_after_a_turn_the_next_break_of_structure_is_beyond_the_one_that_turned_it() -> None:
    watch = pulled_back()
    assert kinds(watch, bar(40, 109)) == [("CHOCH", "SHORT")]  # below the low of 110
    assert not watch.on_swing(low(111, 38), passed=109, passed_at=40)
    assert kinds(watch, bar(42, 111)) == []
    assert watch.on_swing(low(105, 44))
    assert kinds(watch, bar(50, 104)) == [("BOS", "SHORT")]


# ----------------------------------------------------- where a new trend starts from


def fallen() -> BreakWatch:
    """An up trend to 150, and below its pullback of 120."""
    watch = BreakWatch(wicks=True, sweep_first=True, outer_only=True, new_trend=True)
    watch.on_swing(high(130, 0))
    watch.on_bar(bar(5, 131))
    watch.on_swing(low(105, 6))
    assert kinds(watch, bar(10, 148, high=150)) == []
    watch.on_swing(high(150, 10))
    watch.on_swing(low(120, 14))
    watch.on_bar(bar(20, 118))
    return watch


def bounced() -> BreakWatch:
    """It fell to 110, and a bounce has come to 131 so far."""
    watch = fallen()
    assert watch.on_swing(low(110, 24), away=high(131, 26))
    return watch


def turned() -> BreakWatch:
    """The bounce went on to 135, and then price fell below 110."""
    watch = bounced()
    watch.on_bar(bar(28, 133, high=135))
    assert watch.points() == []
    assert kinds(watch, bar(30, 109)) == [("CHOCH", "SHORT")]
    return watch


def test_the_bounce_before_the_turn_is_the_level_against_the_new_trend() -> None:
    watch = turned()
    (point,) = watch.points()
    assert (point.role, point.swing) == ("NEW_TREND", Swing("HIGH", 28, 135, 31))
    assert watch.points() == []  # told once
    assert watch.state.high == point.swing and not watch.state.high_broken
    # The detector has it later, and lower highs too: none of them counts, not even the
    # first one after the new trend's own low.
    assert not watch.on_swing(high(135, 28))
    assert watch.on_swing(low(100, 32), away=high(125, 34))
    assert not watch.on_swing(high(125, 34))
    assert kinds(watch, bar(38, 130)) == [] and watch.state.against is None
    # Beyond it is the first break against the trend; then below the low goes on with it.
    assert kinds(watch, bar(40, 136)) == [] and watch.state.against is not None
    assert watch.on_swing(high(140, 42))
    assert kinds(watch, bar(50, 99)) == [("BOS", "SHORT")]
    (sweep,) = watch.swept()
    assert sweep.crossing.level == point.swing and sweep.inducement.price == 136
    assert watch.points() == []


def test_the_bar_that_turns_the_trend_is_not_part_of_the_bounce() -> None:
    for open_, close in ((130, 109), (112, 120)):  # a falling one and a rising one
        watch = bounced()
        assert kinds(watch, bar(30, close, open_=open_, high=140, low=108)) == [("CHOCH", "SHORT")]
        (point,) = watch.points()
        assert (point.swing.time_utc_ms, point.swing.price) == (26, 131)
        # Its own wick beyond the level is not the break of it. That takes a later bar.
        assert watch.state.against is None and not watch.state.high_broken
        assert kinds(watch, bar(31, 132)) == [] and watch.state.against is not None


def test_no_second_change_of_character_before_the_new_trend_has_gone_on() -> None:
    watch = turned()
    watch.points()
    assert kinds(watch, bar(32, 104, low=100)) == []
    watch.on_swing(low(100, 32), away=high(125, 34))
    # Beyond NEW TREND, and beyond the high that this move ended at: a second break.
    assert kinds(watch, bar(40, 136)) == [] and watch.state.against is not None
    assert watch.on_swing(high(140, 42), away=low(121, 44))
    assert kinds(watch, bar(50, 141)) == [] and kinds(watch, bar(51, 150)) == []
    assert watch.points() == [] and watch.swept() == []
    assert watch.state.trend == "DOWN" and watch.state.turned
    # The new trend goes on: all of it was a sweep of NEW TREND.
    assert kinds(watch, bar(60, 99)) == [("BOS", "SHORT")]
    (sweep,) = watch.swept()
    assert (sweep.crossing.level.price, sweep.inducement.price) == (135, 150)
    assert not watch.state.turned and watch.state.ended is None


def test_beyond_the_high_that_the_turn_ended_the_trend_before_has_gone_on() -> None:
    watch = turned()
    watch.points()
    watch.on_bar(bar(32, 104, low=100))
    watch.on_swing(low(100, 32), away=high(125, 34))
    (found,) = watch.on_bar(bar(40, 149, high=151))
    assert (found.kind, found.direction, found.past_start) == ("BOS", "LONG", True)
    assert (found.level.time_utc_ms, found.level.price, found.price) == (10, 150, 151)
    # So the fall was a sweep of the pullback that it broke first, down to its lowest wick.
    (sweep,) = watch.swept()
    assert (sweep.crossing.level.price, sweep.crossing.bar_open_utc_ms) == (120, 20)
    assert sweep.inducement == Swing("LOW", 32, 100, 41)
    assert watch.points() == []
    # An up trend like any other from here: a new high, and the first pullback from it.
    assert watch.state.trend == "UP" and not watch.state.turned and watch.state.against is None
    assert not watch.on_swing(high(140, 36)) and watch.on_swing(high(155, 42))
    assert watch.on_swing(low(130, 44))
    assert kinds(watch, bar(50, 129)) == [] and watch.state.against is not None
    assert kinds(watch, bar(60, 156)) == [("BOS", "LONG")]


def test_the_bar_that_takes_the_turn_back_can_have_the_lowest_wick_itself() -> None:
    watch = turned()
    watch.on_bar(bar(32, 104, low=100))
    # A rising bar made its low first; below the level it would have gone on otherwise.
    assert kinds(watch, bar(40, 151, open_=105, low=97)) == [("BOS", "LONG")]
    (sweep,) = watch.swept()
    assert sweep.inducement == Swing("LOW", 40, 97, 41)


def test_the_lowest_wick_of_a_turn_taken_back_can_be_from_before_the_turn() -> None:
    watch = fallen()
    watch.on_bar(bar(22, 116, low=104))
    assert watch.on_swing(low(110, 24), away=high(131, 26))
    assert kinds(watch, bar(30, 109)) == [("CHOCH", "SHORT")]
    assert kinds(watch, bar(40, 151)) == [("BOS", "LONG")]
    (sweep,) = watch.swept()
    assert sweep.inducement == Swing("LOW", 22, 104, 41)


def test_a_pullback_that_stayed_inside_is_the_level_after_the_break_of_structure() -> None:
    watch = turned()
    watch.points()
    watch.on_swing(low(100, 32), away=high(125, 34))
    watch.on_bar(bar(40, 127))
    # A falling bar made its high before it went below the low, a rising one after.
    assert kinds(watch, bar(50, 99, open_=120, high=128)) == [("BOS", "SHORT")]
    assert watch.swept() == []
    (point,) = watch.points()
    assert (point.role, point.swing) == ("PULLBACK", Swing("HIGH", 50, 128, 51))
    assert not watch.state.turned and watch.state.pullback is None
    # From here on it is as after any break of structure: the pullback from a new low counts.
    assert not watch.on_swing(high(127, 40))
    assert watch.on_swing(low(90, 52)) and watch.on_swing(high(110, 56))
    assert kinds(watch, bar(60, 111)) == [] and watch.state.against is not None

    rising = turned()
    rising.points()
    rising.on_swing(low(100, 32), away=high(125, 34))
    assert kinds(rising, bar(50, 126, open_=105, low=99)) == [("BOS", "SHORT")]
    (point,) = rising.points()
    assert point.swing.price == 125


def test_a_turn_round_trips_and_states_from_before_it_still_load() -> None:
    watch = turned()
    watch.on_swing(low(100, 32), away=high(125, 34))
    saved = json.loads(json.dumps(watch.state.to_json()))
    assert BreakWatchState.from_json(saved) == watch.state
    assert watch.state.turned and watch.state.pullback == high(125, 34)
    watch = risen()
    saved = json.loads(json.dumps(watch.state.to_json()))
    assert BreakWatchState.from_json(saved) == watch.state
    assert watch.state.ended is not None and watch.state.ended.start is not None
    # A move against the trend saved before the bounce was kept: found again in the bars.
    watch = pulled_back()
    saved = json.loads(json.dumps(watch.state.to_json()))
    for key in ("turned", "pullback"):
        del saved[key]
    del saved["against"]["bounce"]
    bars = [bar(22, 140), bar(25, 121), bar(26, 128), bar(27, 125)]
    state = BreakWatchState.from_json(saved, bars)
    again = BreakWatch(wicks=True, sweep_first=True, outer_only=True, new_trend=True, state=state)
    assert kinds(again, bar(30, 109)) == [("CHOCH", "SHORT")]
    (point,) = again.points()
    assert (point.swing.time_utc_ms, point.swing.price) == (26, 128)


def test_a_new_trend_needs_the_rules_it_builds_on() -> None:
    with pytest.raises(ValueError):
        BreakWatch(wicks=True, sweep_first=True, new_trend=True)


# ------------------------------------------------- a move that takes back a whole trend


def falling() -> BreakWatch:
    """A down trend from 150 that has gone on, to 90 at 40. The pullback from there is 120."""
    watch = turned()
    watch.past_start = True
    watch.on_swing(low(100, 32), away=high(125, 34))
    assert kinds(watch, bar(36, 99)) == [("BOS", "SHORT")]
    assert kinds(watch, bar(40, 92, low=90)) == []
    assert watch.on_swing(low(90, 40)) and watch.on_swing(high(120, 44))
    watch.points()
    return watch


def risen() -> BreakWatch:
    """It turned up at 50, by a second break, with NEW TREND at 121. Then a high of 180."""
    watch = falling()
    assert kinds(watch, bar(46, 136)) == [] and watch.state.against is not None
    assert watch.on_swing(high(140, 48), away=low(121, 49))
    (found,) = watch.on_bar(bar(50, 141))
    assert (found.kind, found.level.price, found.past_start) == ("CHOCH", 140, False)
    (point,) = watch.points()
    assert (point.role, point.swing.kind, point.swing.price) == ("NEW_TREND", "LOW", 121)
    assert watch.state.start == Swing("LOW", 40, 90, 51)
    watch.on_bar(bar(60, 170, high=180))
    assert watch.on_swing(high(180, 60), away=low(165, 62))
    return watch


def rising_again() -> BreakWatch:
    """And the up trend has gone on, to 181. Below 165 is the first break against it."""
    watch = risen()
    assert kinds(watch, bar(64, 181)) == [("BOS", "LONG")]
    (point,) = watch.points()
    assert (point.role, point.swing.price) == ("PULLBACK", 165)
    return watch


def test_a_turn_taken_back_goes_on_from_where_the_trend_began() -> None:
    watch = risen()
    assert kinds(watch, bar(70, 89)) == [("BOS", "SHORT")]
    (sweep,) = watch.swept()
    assert (sweep.crossing.level.price, sweep.inducement.price) == (120, 180)
    # The down trend had begun at 150. It has been to 180 since, so that is where it begins now.
    assert watch.state.start == sweep.inducement
    lower = falling()
    lower.on_bar(bar(46, 136))
    lower.on_swing(high(140, 48), away=low(121, 49))
    assert kinds(lower, bar(50, 141)) == [("CHOCH", "LONG")]
    assert kinds(lower, bar(70, 89)) == [("BOS", "SHORT")]
    assert lower.state.start == Swing("HIGH", 10, 150, 31)


def test_beyond_the_point_the_trend_began_at_it_turns_on_the_first_break() -> None:
    watch = rising_again()
    # Below the pullback is the first break against the trend and says nothing yet.
    assert kinds(watch, bar(70, 110)) == [] and watch.state.against is not None
    assert kinds(watch, bar(71, 90)) == []  # just there
    (found,) = watch.on_bar(bar(72, 95, low=89, high=99))
    assert (found.kind, found.direction, found.past_start) == ("CHOCH", "SHORT", True)
    assert (found.level.time_utc_ms, found.level.price, found.price) == (40, 90, 89)
    # The furthest wick between the two ends of that line: the high of the trend that ended.
    (point,) = watch.points()
    assert (point.role, point.swing) == ("NEW_TREND", Swing("HIGH", 64, 181, 73))
    assert watch.swept() == [] and watch.state.against is None
    # It is the level against the new trend, and the next low has to be beyond the start.
    assert watch.state.turned and watch.state.high == point.swing
    assert not watch.on_swing(low(91, 71)) and watch.on_swing(low(89, 72), away=high(120, 74))
    assert not watch.on_swing(high(120, 74))
    assert kinds(watch, bar(80, 88)) == [("BOS", "SHORT")]
    assert watch.state.start == Swing("HIGH", 64, 181, 73)


def test_that_turn_is_taken_back_beyond_the_high_too() -> None:
    watch = rising_again()
    watch.on_bar(bar(70, 110))
    assert kinds(watch, bar(72, 89)) == [("CHOCH", "SHORT")]
    watch.points()
    assert kinds(watch, bar(80, 182)) == [("BOS", "LONG")]
    (sweep,) = watch.swept()
    assert (sweep.crossing.level.price, sweep.inducement.price) == (165, 89)
    assert watch.state.start == sweep.inducement  # beyond the 90 where it had begun


def test_one_bar_can_break_the_trend_and_go_beyond_where_it_began() -> None:
    watch = rising_again()
    # Its own wick above the high of 181 is not NEW TREND. But the trend it ends went as far as
    # that, so it is where the new one began.
    assert kinds(watch, bar(70, 85, open_=178, high=182, low=80)) == [("CHOCH", "SHORT")]
    (point,) = watch.points()
    assert (point.swing.time_utc_ms, point.swing.price) == (64, 181)
    assert watch.state.start is not None and watch.state.start.price == 182
    # Back above that on the next bar: its low is the lowest of the fall.
    assert kinds(watch, bar(71, 185, open_=84, low=78)) == [("BOS", "LONG")]
    (sweep,) = watch.swept()
    assert (sweep.inducement.time_utc_ms, sweep.inducement.price) == (71, 78)
    # And below that again: there is no bar between the two for a NEW TREND, so the trend turns
    # with the one after it at the earliest.
    assert kinds(watch, bar(72, 77, open_=184)) == []
    assert kinds(watch, bar(73, 76, high=100)) == [("CHOCH", "SHORT")]
    (point,) = watch.points()
    assert (point.swing.time_utc_ms, point.swing.price) == (72, 184)


def test_the_bar_a_trend_turned_on_can_have_the_lowest_wick_of_a_turn_taken_back() -> None:
    watch = rising_again()
    assert kinds(watch, bar(70, 85, open_=178, high=182, low=80)) == [("CHOCH", "SHORT")]
    assert kinds(watch, bar(71, 185, open_=84, low=82)) == [("BOS", "LONG")]
    (sweep,) = watch.swept()
    assert (sweep.inducement.time_utc_ms, sweep.inducement.price) == (70, 80)


def test_a_bar_that_takes_the_trend_on_does_not_turn_it_as_well() -> None:
    watch = risen()
    # A rising one made its low first: the pullback, beyond the start of 90.
    assert kinds(watch, bar(70, 185, open_=170, low=88)) == [("BOS", "LONG")]
    (point,) = watch.points()
    assert (point.role, point.swing.price) == ("PULLBACK", 88)
    # Below the start again it does turn. The low further out is the next level then.
    assert kinds(watch, bar(71, 89, high=100)) == [("CHOCH", "SHORT")]
    (point,) = watch.points()
    assert (point.role, point.swing.time_utc_ms, point.swing.price) == ("NEW_TREND", 70, 185)
    assert not watch.on_swing(low(88, 70))
    assert kinds(watch, bar(72, 87)) == [("BOS", "SHORT")]


def test_how_far_a_trend_has_come_counts_from_where_it_began() -> None:
    """Not from the bar that turned it: a low can be passed before it is known."""
    watch = fallen()
    assert kinds(watch, bar(28, 112, low=104)) == []
    assert watch.on_swing(low(110, 24), passed=104, passed_at=28, away=high(131, 26))
    assert kinds(watch, bar(30, 113)) == [("CHOCH", "SHORT")]
    assert watch.state.start == Swing("HIGH", 10, 150, 31)
    assert watch.state.furthest is not None
    assert (watch.state.furthest.time_utc_ms, watch.state.furthest.price) == (28, 104)


def test_a_second_break_before_the_start_turns_the_trend_as_ever() -> None:
    watch = rising_again()
    watch.on_bar(bar(70, 110))
    watch.on_swing(low(110, 70), away=high(130, 72))
    (found,) = watch.on_bar(bar(80, 100))
    assert (found.kind, found.level.price, found.past_start) == ("CHOCH", 110, False)


def test_a_trend_not_seen_from_its_beginning_has_no_start() -> None:
    watch = pulled_back()
    assert watch.state.start is None and watch.state.furthest is not None
    watch.new_trend = watch.past_start = True
    assert kinds(watch, bar(26, 1, high=2)) == [("CHOCH", "SHORT")]  # by the second break only
    # Where the trend began round-trips, and a state from before it was kept has none.
    watch = rising_again()
    saved = json.loads(json.dumps(watch.state.to_json()))
    assert BreakWatchState.from_json(saved) == watch.state
    for key in ("start", "furthest", "back", "ended"):
        del saved[key]
    state = BreakWatchState.from_json(saved, [bar(62, 170), bar(64, 181, high=183)])
    assert state.furthest == Swing("HIGH", 64, 183, 64)
    again = BreakWatch(
        wicks=True, sweep_first=True, outer_only=True, new_trend=True, past_start=True, state=state
    )
    assert kinds(again, bar(70, 85)) == [] and state.start is None
    with pytest.raises(ValueError):
        BreakWatch(wicks=True, sweep_first=True, outer_only=True, past_start=True)


def tested(state: BreakWatchState | None = None, *, between_breaks: bool = False) -> BreakWatch:
    """With a wick beyond the level on trial, on top of all the rules before."""
    return BreakWatch(
        wicks=True,
        sweep_first=True,
        outer_only=True,
        new_trend=True,
        past_start=True,
        wick_test=True,
        between_breaks=between_breaks,
        state=state,
    )


def pierced() -> BreakWatch:
    """An up trend with its high at 150, a pullback below the low before it, and a bar that went
    above the high and closed under it: its wick, 155, is on trial."""
    watch = tested()
    watch.on_swing(low(100, 0))
    watch.on_swing(high(120, 5))
    assert kinds(watch, bar(8, 125)) == [("BOS", "LONG")]
    watch.on_swing(high(150, 10))
    watch.on_swing(low(130, 15))
    assert kinds(watch, bar(20, 128, low=126)) == []  # the first break against the trend
    assert kinds(watch, bar(30, 145, open_=140, high=155)) == []
    assert watch.state.trial is not None and watch.swept() == []
    return watch


def test_a_bar_that_closes_beyond_the_level_is_a_break_of_structure_at_once() -> None:
    watch = pierced()
    for close, told in ((150, []), (151, [("BOS", "LONG")])):
        fresh = tested()
        fresh.on_swing(low(100, 0))
        fresh.on_swing(high(150, 10))
        assert kinds(fresh, bar(20, close, open_=140, high=155)) == told
    # One that opened there and fell back is no such bar.
    assert watch.state.trend == "UP" and watch.state.high_broken


@pytest.mark.parametrize(
    "after",
    [
        bar(31, 149, open_=146, high=156),  # above the wick; a rising bar may close back below
        bar(31, 150, open_=152, high=156),  # above it, and not back below the level
        bar(31, 151, open_=146, high=152),  # short of the wick, and closes above the level
    ],
)
def test_a_wick_becomes_a_break_of_structure(after: Bar) -> None:
    watch = pierced()
    if after.close == 149:
        # It has not made up its mind: the close is under the level, and it did not fall.
        assert watch.on_bar(after) == [] and watch.state.trial is not None
        assert watch.state.trial.furthest.price == 156
        after = bar(32, 154, open_=149, high=155)
    (found,) = watch.on_bar(after)
    assert (found.kind, found.direction, found.level.price) == ("BOS", "LONG", 150)
    # It is at the bar with the wick, and known on this one, with the sweep before it.
    assert (found.bar_open_utc_ms, found.broke_at_utc_ms) == (30, 31)
    assert found.known_at_utc_ms == after.close_utc_ms and found.price == 155
    (sweep,) = watch.swept()
    assert (sweep.crossing.level.price, sweep.inducement.price) == (130, 126)
    assert sweep.inducement.confirmed_at_utc_ms == after.close_utc_ms
    assert watch.state.trial is None and watch.state.against is None


@pytest.mark.parametrize(
    "after",
    [bar(31, 149, open_=151, high=152), bar(31, 140, open_=149, high=158)],
    ids=["back below the level", "back below it, after going above the wick"],
)
def test_a_wick_that_price_falls_back_from_is_an_invalid_break_of_structure(after: Bar) -> None:
    watch = pierced()
    (found,) = watch.on_bar(after)
    assert (found.kind, found.direction, found.level.price) == ("INVALID_BOS", "LONG", 150)
    assert (found.bar_open_utc_ms, found.broke_at_utc_ms) == (30, 31)
    assert (found.price, found.furthest) == (155, max(155, after.high))
    # The trend has not gone on: there is no sweep, and the break against it still counts.
    assert watch.swept() == [] and watch.points() == []
    assert watch.state.against is not None and not watch.state.high_broken
    # The next wick has to go beyond the one that failed. A close beyond the level does not.
    furthest = found.furthest
    assert furthest is not None
    assert kinds(watch, bar(40, 145, high=furthest)) == [] and watch.state.trial is None
    again = tested(BreakWatchState.from_json(json.loads(json.dumps(watch.state.to_json()))))
    assert kinds(watch, bar(41, 145, high=furthest + 1)) == [] and watch.state.trial is not None
    assert kinds(again, bar(41, 151)) == [("BOS", "LONG")]
    assert [s.inducement.price for s in again.swept()] == [126]


def test_the_wick_that_failed_is_the_level_once_it_is_a_swing() -> None:
    watch = pierced()
    assert kinds(watch, bar(31, 140, open_=151)) == [("INVALID_BOS", "LONG")]
    assert watch.on_swing(high(155, 30)) and watch.state.failed is None
    assert kinds(watch, bar(40, 152)) == []
    assert kinds(watch, bar(41, 156)) == [("BOS", "LONG")]


def test_a_wick_on_trial_round_trips_and_older_states_still_load() -> None:
    watch = pierced()
    saved = json.loads(json.dumps(watch.state.to_json()))
    state = BreakWatchState.from_json(saved)
    assert state == watch.state and state.trial is not None
    assert kinds(tested(state), bar(31, 156)) == [("BOS", "LONG")]
    for key in ("trial", "failed", "failed_start"):
        del saved[key]
    old = BreakWatchState.from_json(saved)
    assert old.trial is None and old.failed is None and old.failed_start is None


def test_a_wick_from_before_the_level_was_known_can_be_settled_on_that_bar() -> None:
    for close, told in ((140, "INVALID_BOS"), (150, None)):
        watch = tested()
        watch.on_swing(low(100, 0))
        watch.on_swing(high(150, 10), passed=155, passed_at=12)
        # The bar itself is not beyond the level: it fell to 140, or came up to the level.
        found = watch.on_bar(bar(20, close, open_=150 if close == 140 else 145))
        assert [b.kind for b in found] == ([told] if told else [])
        if found:
            assert found[0].passed_before_known and found[0].furthest == 155
        else:
            assert watch.state.trial is not None
    # When it is, the next wick still has to go beyond the furthest one.
    watch = tested()
    watch.on_swing(low(100, 0))
    watch.on_swing(high(150, 10), passed=155, passed_at=12)
    assert kinds(watch, bar(20, 145, open_=140, high=151)) == []
    assert kinds(watch, bar(21, 150, high=154)) == []
    assert kinds(watch, bar(22, 150, high=156)) == [("BOS", "LONG")]


def test_a_turn_of_the_trend_ends_the_trial() -> None:
    watch = tested(rising_again().state)
    assert watch.on_swing(high(181, 64))
    assert kinds(watch, bar(68, 178, open_=175, high=185)) == []
    trial = watch.state.trial
    assert trial is not None and trial.broken.level.price == 181
    # A rising bar that is back below the high, and below where the trend began.
    assert kinds(watch, bar(69, 179, open_=178, low=85)) == [
        ("INVALID_BOS", "LONG"),
        ("CHOCH", "SHORT"),
    ]
    assert watch.state.trial is None


def fallen_and_tested() -> BreakWatch:
    """A trend that turned down from a high at 181, and a wick up to 184 on trial."""
    watch = tested(rising_again().state)
    watch.on_bar(bar(70, 110))
    assert kinds(watch, bar(72, 89)) == [("CHOCH", "SHORT")]
    watch.points()
    assert kinds(watch, bar(80, 175, open_=170, high=184)) == []
    assert watch.state.turned and watch.state.trial is not None
    assert watch.state.trial.broken.past_start
    return watch


def test_a_wick_that_would_take_the_turn_back_is_on_trial_too() -> None:
    watch = fallen_and_tested()
    (found,) = watch.on_bar(bar(81, 183, open_=176))
    assert (found.kind, found.level.price, found.past_start) == ("BOS", 181, True)
    (sweep,) = watch.swept()
    assert (sweep.crossing.level.price, sweep.inducement.price) == (165, 89)
    assert not watch.state.turned


def test_when_it_fails_the_turn_stands_and_a_close_beyond_the_high_still_takes_it_back() -> None:
    watch = fallen_and_tested()
    (found,) = watch.on_bar(bar(81, 170, open_=176))
    assert (found.kind, found.furthest, found.past_start) == ("INVALID_BOS", 184, True)
    assert watch.swept() == [] and watch.state.turned
    assert kinds(watch, bar(82, 175, high=184)) == [] and watch.state.trial is None
    saved = json.dumps(watch.state.to_json())
    assert kinds(watch, bar(83, 182)) == [("BOS", "LONG")] and not watch.state.turned
    # Once the detector has a swing at that wick, that is the high to go beyond.
    watch = tested(BreakWatchState.from_json(json.loads(saved)))
    assert watch.on_swing(high(184, 80), away=low(165, 81))
    assert kinds(watch, bar(83, 182)) == []
    assert kinds(watch, bar(84, 185)) == [("BOS", "LONG")]
    # When the new trend goes on instead, that is where it began.
    watch = tested(BreakWatchState.from_json(json.loads(saved)))
    watch.on_swing(low(89, 72), away=high(184, 80))
    assert ("BOS", "SHORT") in kinds(watch, bar(83, 88))
    assert watch.state.start == Swing("HIGH", 80, 184, 84)
    assert watch.state.failed_start is None


def test_a_wick_test_needs_wicks() -> None:
    with pytest.raises(ValueError):
        BreakWatch(wick_test=True)


# ------------------------------------------- the lowest point between two breaks of structure


def between(*, between_breaks: bool = True) -> BreakWatch:
    """An up trend with highs at 150 and 170 and a break of each; 130 and 144 are the lows between
    them. Then a high of 190 and a pullback to 165."""
    watch = tested(between_breaks=between_breaks)
    watch.on_swing(low(100, 0))
    watch.on_swing(high(120, 5))
    assert kinds(watch, bar(8, 125)) == [("BOS", "LONG")]
    watch.on_swing(high(150, 10), away=low(142, 12))
    assert kinds(watch, bar(14, 135, low=130)) == []
    assert kinds(watch, bar(20, 151)) == [("BOS", "LONG")]
    watch.on_swing(high(170, 22), away=low(160, 23))
    assert kinds(watch, bar(26, 146, low=144)) == []
    assert kinds(watch, bar(30, 171)) == [("BOS", "LONG")]
    watch.on_swing(high(190, 32), away=low(172, 34))
    watch.on_swing(low(165, 36), away=high(180, 38))
    assert watch.swept() == []
    return watch


def test_a_low_of_the_pullback_is_not_swept_only_the_lowest_between_two_breaks() -> None:
    for rule in (False, True):
        watch = between(between_breaks=rule)
        assert kinds(watch, bar(40, 160, low=144)) == []  # as low as the one between
        assert kinds(watch, bar(44, 191)) == [("BOS", "LONG")]
        assert [(x.crossing.level.price, x.inducement.price) for x in watch.swept()] == (
            [] if rule else [(165, 144)]
        )
    watch = between()
    assert kinds(watch, bar(40, 150, low=143)) == []
    assert kinds(watch, bar(44, 191)) == [("BOS", "LONG")]
    (sweep,) = watch.swept()
    assert (sweep.crossing.level.time_utc_ms, sweep.crossing.level.price) == (26, 144)
    assert sweep.inducement == Swing("LOW", 40, 143, 45)


def test_nor_does_going_below_a_low_of_the_pullback_lead_to_a_turn() -> None:
    for rule in (False, True):
        watch = between(between_breaks=rule)
        assert kinds(watch, bar(40, 160)) == []
        assert watch.on_swing(low(158, 42), away=high(175, 44))
        assert kinds(watch, bar(46, 155)) == ([] if rule else [("CHOCH", "SHORT")])
    # Only once it is below 144 the move can end, and the trend turn.
    assert watch.on_swing(low(150, 48), away=high(168, 50))
    assert kinds(watch, bar(52, 143)) == []
    assert watch.on_swing(low(140, 54), away=high(162, 56))
    (found,) = watch.on_bar(bar(58, 139))
    assert (found.kind, found.level.price) == ("CHOCH", 140)
    assert [point.swing.price for point in watch.points()] == [162]


def test_after_a_sweep_its_inducement_is_the_lowest_between_the_two() -> None:
    watch = between()
    assert kinds(watch, bar(40, 150, low=138)) == []
    assert kinds(watch, bar(44, 191)) == [("BOS", "LONG")]
    assert [sweep.inducement.price for sweep in watch.swept()] == [138]
    watch.on_swing(high(210, 46), away=low(200, 48))
    watch.on_swing(low(180, 50), away=high(205, 52))
    assert kinds(watch, bar(54, 150, low=138)) == []
    assert watch.state.against is None
    assert kinds(watch, bar(56, 150, low=137)) == []
    assert watch.state.against is not None and watch.state.against.crossing.level.price == 138


def test_an_invalid_break_of_structure_is_not_one_of_the_two() -> None:
    watch = between()
    assert kinds(watch, bar(40, 182, open_=185, high=195)) == []
    assert kinds(watch, bar(41, 150, open_=182)) == [("INVALID_BOS", "LONG")]
    assert watch.state.against is None  # below 165, not below 144
    assert watch.on_swing(high(195, 40), away=low(150, 41))
    assert kinds(watch, bar(44, 196)) == [("BOS", "LONG")] and watch.swept() == []
    # Measured from the high of 190, the first one after the break before.
    assert watch.state.base is not None and watch.state.base.price == 150
    # And below 144 it is a sweep, whatever the wick did in between.
    watch = between()
    assert kinds(watch, bar(40, 182, open_=185, high=195)) == []
    assert kinds(watch, bar(41, 142, open_=182)) == [("INVALID_BOS", "LONG")]
    assert kinds(watch, bar(44, 196)) == [("BOS", "LONG")]
    assert [sweep.inducement.price for sweep in watch.swept()] == [142]


def test_a_pullback_while_a_wick_is_on_trial_counts_for_the_next_break() -> None:
    watch = between()
    assert kinds(watch, bar(40, 189, open_=185, high=195)) == []
    assert watch.on_swing(high(195, 40), away=low(188, 41))
    assert kinds(watch, bar(42, 189, low=183)) == []
    state = BreakWatchState.from_json(json.loads(json.dumps(watch.state.to_json())))
    assert state == watch.state and state.trial is not None
    assert state.trial.since is not None
    assert (state.trial.since.time_utc_ms, state.trial.since.price) == (42, 183)
    # The bar that settles it goes beyond the new high as well: that is the next break.
    again = tested(state, between_breaks=True)
    assert kinds(again, bar(44, 196, open_=190)) == [("BOS", "LONG"), ("BOS", "LONG")]
    assert again.state.base is not None and again.state.base.price == 183
    assert again.swept() == []


def test_a_new_trend_goes_by_its_own_point_and_one_taken_back_by_its_inducement() -> None:
    watch = between()
    assert kinds(watch, bar(40, 143)) == []
    assert watch.on_swing(low(140, 42), away=high(162, 44))
    assert kinds(watch, bar(46, 139)) == [("CHOCH", "SHORT")]
    assert watch.state.base is not None and watch.state.base.price == 162
    assert watch.state.base.kind == "HIGH"
    assert kinds(watch, bar(48, 163, low=135)) == []
    assert watch.state.against is not None  # beyond NEW TREND
    assert kinds(watch, bar(50, 191)) == [("BOS", "LONG")]
    assert [sweep.inducement.price for sweep in watch.swept()] == [135]
    assert watch.state.base.price == 135 and watch.state.base.kind == "LOW"


def test_swings_against_the_trend_are_named_against_the_low_between() -> None:
    watch = between()
    assert watch.named_against(low(158, 42)) == watch.state.base
    assert watch.named_against(high(200, 42)) is None  # the high before it, as ever
    # The low between two breaks can become a swing only after the second: against the one before.
    named = watch.named_against(low(144, 26))
    assert named is not None and named.price == 130
    assert between(between_breaks=False).named_against(low(158, 42)) is None


def test_the_low_between_round_trips_and_older_states_still_load() -> None:
    watch = between()
    saved = json.loads(json.dumps(watch.state.to_json()))
    state = BreakWatchState.from_json(saved)
    assert state == watch.state and state.base is not None and state.base.price == 144
    for key in ("base", "base_broken", "base_before"):
        del saved[key]
    old = tested(BreakWatchState.from_json(saved), between_breaks=True)
    # It goes by the low of the pullback until the next break of structure.
    assert kinds(old, bar(40, 160)) == []
    assert old.state.against is not None
    assert kinds(old, bar(44, 191)) == [("BOS", "LONG")]
    assert old.state.base is not None and old.state.base.price == 160


def test_the_low_between_two_breaks_needs_the_rules_it_builds_on() -> None:
    with pytest.raises(ValueError):
        BreakWatch(wicks=True, sweep_first=True, outer_only=True, between_breaks=True)


# ------------------------------------------- no turn before the latest inducement


def with_inducement(*, past_inducement: bool = True) -> BreakWatch:
    """An up trend with IDM L at 124. Then a high of 170, a pullback to 145, and a bar below it."""
    watch = tested()
    watch.past_inducement = past_inducement
    watch.on_swing(low(100, 0))
    watch.on_swing(high(120, 5))
    assert kinds(watch, bar(8, 125)) == [("BOS", "LONG")]
    watch.on_swing(high(150, 10))
    watch.on_swing(low(130, 15))
    assert kinds(watch, bar(20, 128, low=124)) == []
    assert kinds(watch, bar(30, 151)) == [("BOS", "LONG")]
    assert [sweep.inducement.price for sweep in watch.swept()] == [124]
    watch.on_swing(high(170, 32))
    watch.on_swing(low(145, 36))
    assert kinds(watch, bar(40, 143)) == []
    return watch


def test_below_the_higher_low_alone_there_is_no_change_of_character() -> None:
    """It takes a low below IDM L, and then price below that one."""
    for rule in (False, True):
        watch = with_inducement(past_inducement=rule)
        assert watch.on_swing(low(140, 42), away=high(150, 44))
        told = kinds(watch, bar(46, 139))
        assert told == ([] if rule else [("CHOCH", "SHORT")])
    assert watch.on_swing(low(132, 48), away=high(148, 50))
    assert kinds(watch, bar(52, 124)) == []
    assert watch.on_swing(low(124, 54), away=high(141, 56))  # as low as IDM L is not below it
    assert kinds(watch, bar(58, 122)) == []
    assert watch.on_swing(low(120, 60), away=high(139, 62))
    (found,) = watch.on_bar(bar(64, 119))
    assert (found.kind, found.level.price, found.past_start) == ("CHOCH", 120, False)
    assert [point.swing.price for point in watch.points()] == [139]
    assert watch.swept() == [] and watch.state.inducement is None


def test_when_the_trend_goes_on_the_low_between_is_the_next_inducement() -> None:
    watch = with_inducement()
    assert kinds(watch, bar(42, 142, low=140)) == []
    assert watch.on_swing(low(140, 42), away=high(150, 44))
    assert kinds(watch, bar(50, 171)) == [("BOS", "LONG")]
    (sweep,) = watch.swept()
    assert (sweep.crossing.level.price, sweep.inducement.price) == (145, 140)
    # Now a low below 140 will do.
    watch.on_swing(high(190, 52))
    watch.on_swing(low(160, 56))
    assert kinds(watch, bar(58, 137)) == []
    assert watch.on_swing(low(136, 60), away=high(150, 62))
    assert kinds(watch, bar(64, 135)) == [("CHOCH", "SHORT")]


def test_without_an_inducement_yet_the_higher_low_will_do() -> None:
    watch = tested()
    watch.past_inducement = True
    watch.on_swing(low(100, 0))
    watch.on_swing(high(150, 5))
    assert kinds(watch, bar(8, 151)) == [("BOS", "LONG")]
    watch.on_swing(high(170, 10))
    watch.on_swing(low(145, 15))
    assert kinds(watch, bar(20, 143)) == []
    assert watch.on_swing(low(140, 22), away=high(150, 24))
    assert kinds(watch, bar(26, 139)) == [("CHOCH", "SHORT")]


def test_a_new_trend_has_no_inducement_and_the_one_before_gets_its_own_back() -> None:
    watch = with_inducement()
    assert watch.on_swing(low(120, 42), away=high(139, 44))
    assert kinds(watch, bar(46, 119)) == [("CHOCH", "SHORT")]
    assert watch.state.inducement is None
    saved = json.loads(json.dumps(watch.state.to_json()))
    state = BreakWatchState.from_json(saved)
    assert state == watch.state and state.ended is not None and state.ended.inducement is not None
    assert state.ended.inducement.price == 124
    # Beyond the high of 170 the up trend has gone on, with a new one.
    assert kinds(watch, bar(60, 171)) == [("BOS", "LONG")]
    assert watch.state.inducement is not None and watch.state.inducement.price == 119


def test_an_inducement_round_trips_and_older_states_still_load() -> None:
    watch = with_inducement()
    saved = json.loads(json.dumps(watch.state.to_json()))
    state = BreakWatchState.from_json(saved)
    assert state == watch.state and state.inducement == Swing("LOW", 20, 124, 31)
    del saved["inducement"]
    old = BreakWatchState.from_json(saved)
    assert old.inducement is None  # goes by the higher low until the next one


def test_the_inducement_rule_needs_the_sweep_rule() -> None:
    with pytest.raises(ValueError):
        BreakWatch(past_inducement=True)
