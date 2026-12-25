"""Order blocks on their own, on bars small enough to follow by eye."""

from __future__ import annotations

import json

from app.domain.strategy.events import Bar, Swing, SwingKind
from app.domain.strategy.structure.order_block import OrderBlockState, OrderBlockWatch


def bar(at: int, open_: int, high: int, low: int, close: int) -> Bar:
    return Bar(at, at + 1, open_, high, low, close)


def swing(kind: SwingKind, at: int, price: int) -> Swing:
    return Swing(kind, at, price, at + 2)


def after_a_pullback() -> OrderBlockWatch:
    """A low of 100 at 0, a small high of 140 at 2, a low of 120 at 4 and up to 160 at 6."""
    watch = OrderBlockWatch()
    watch.on_swing(swing("LOW", 0, 100), [])
    watch.on_bar(bar(1, 110, 130, 108, 128))
    watch.on_bar(bar(2, 128, 140, 126, 130))
    watch.on_swing(swing("HIGH", 2, 140), [])
    watch.on_bar(bar(3, 130, 132, 122, 124))
    watch.on_bar(bar(4, 124, 126, 120, 125))
    watch.on_swing(swing("LOW", 4, 120), [])
    watch.on_bar(bar(5, 125, 150, 124, 148))
    watch.on_bar(bar(6, 148, 160, 146, 150))
    watch.on_bar(bar(7, 150, 151, 95, 96))
    return watch


def test_it_is_the_half_of_the_last_wave_next_to_the_inducement() -> None:
    watch = after_a_pullback()
    ended, block = watch.on_inducement(swing("HIGH", 6, 160), bar(7, 150, 151, 95, 96), None)
    assert ended is None and block is not None
    # From the low of 120, not from the 100 the whole pullback began at.
    assert (block.start.time_utc_ms, block.start.price) == (4, 120)
    assert (block.inducement.price, block.middle) == (160, 140)
    assert block.direction == "SHORT" and block.known_at_utc_ms == 8


def with_a_block() -> OrderBlockWatch:
    """From 140 to 160."""
    watch = after_a_pullback()
    watch.on_inducement(swing("HIGH", 6, 160), bar(7, 150, 151, 95, 96), None)
    return watch


def test_a_close_beyond_the_inducement_ends_it() -> None:
    watch = with_a_block()
    assert watch.on_bar(bar(8, 96, 170, 96, 160)) is None  # a wick beyond, and a close on it
    ended = watch.on_bar(bar(9, 160, 162, 150, 161))
    assert ended is not None and ended.reason == "CLOSED_THROUGH"
    assert (ended.block.inducement.price, ended.known_at_utc_ms) == (160, 10)
    assert watch.on_bar(bar(10, 161, 200, 160, 190)) is None  # there is none any more
    # The bar that touches it first can go all the way.
    ended = with_a_block().on_bar(bar(8, 96, 170, 96, 165))
    assert ended is not None and ended.reason == "CLOSED_THROUGH"


def test_once_a_bar_closed_inside_the_next_close_outside_ends_it() -> None:
    watch = with_a_block()
    assert watch.on_bar(bar(8, 96, 139, 96, 138)) is None
    assert watch.on_bar(bar(9, 138, 159, 120, 125)) is None  # a wick into it
    assert watch.on_bar(bar(10, 125, 126, 110, 115)) is None  # is not enough
    assert watch.state.phase == "WAITING"
    assert watch.on_bar(bar(11, 115, 150, 115, 140)) is None  # a close on the edge is inside
    ended = watch.on_bar(bar(12, 140, 145, 135, 139))
    assert ended is not None and (ended.reason, ended.known_at_utc_ms) == ("CLOSED_BACK", 13)
    # A later sweep can name the same point again: that block is over.
    again = watch.on_inducement(swing("HIGH", 6, 160), bar(13, 139, 140, 90, 91), None)
    assert again == (None, None) and watch.on_bar(bar(14, 91, 200, 91, 190)) is None


def test_a_new_inducement_takes_its_place_and_the_same_one_does_not() -> None:
    watch = after_a_pullback()
    first = swing("HIGH", 6, 160)
    _, block = watch.on_inducement(first, bar(7, 150, 151, 95, 96), None)
    assert watch.on_inducement(first, bar(8, 96, 98, 90, 92), None) == (None, None)
    assert watch.state.block == block and watch.state.phase == "WAITING"
    watch.on_swing(swing("LOW", 8, 90), [])
    watch.on_bar(bar(9, 92, 130, 92, 128))
    ended, new = watch.on_inducement(swing("HIGH", 9, 130), bar(10, 128, 129, 80, 82), None)
    assert ended is not None and (ended.block, ended.reason) == (block, "NEW_INDUCEMENT")
    assert new is not None and (new.start.price, new.middle) == (90, 110)


def test_the_wave_begins_at_the_wick_that_dipped_beyond_the_swing() -> None:
    watch = OrderBlockWatch()
    watch.on_swing(swing("LOW", 0, 100), [])
    watch.on_bar(bar(1, 110, 130, 108, 112))
    watch.on_bar(bar(2, 112, 114, 97, 111))  # a little below, and no swing of its own
    watch.on_bar(bar(3, 111, 150, 110, 149))
    watch.on_bar(bar(4, 149, 149, 80, 81))  # below after the wave had ended: not its beginning
    _, block = watch.on_inducement(swing("HIGH", 3, 150), bar(4, 149, 149, 80, 81), None)
    assert block is not None and (block.start.time_utc_ms, block.start.price) == (2, 97)


def test_it_can_begin_at_a_point_that_is_not_final_yet_but_not_at_a_later_one() -> None:
    known = bar(7, 150, 151, 95, 96)
    for at, begins_at in ((5, 122), (6, 120), (7, 120)):
        watch = after_a_pullback()
        _, block = watch.on_inducement(swing("HIGH", 6, 160), known, swing("LOW", at, 122))
        assert block is not None and block.start.price == begins_at


def test_down_is_up_upside_down_with_half_points_rounded_the_same_way() -> None:
    up, down = OrderBlockWatch(), OrderBlockWatch()
    up.on_swing(swing("LOW", 0, 100), [])
    down.on_swing(swing("HIGH", 0, -100), [])
    up.on_bar(bar(1, 101, 131, 101, 130))
    down.on_bar(bar(1, -101, -101, -131, -130))
    _, above = up.on_inducement(swing("HIGH", 1, 131), bar(2, 130, 130, 90, 91), None)
    _, below = down.on_inducement(swing("LOW", 1, -131), bar(2, -130, -90, -130, -91), None)
    assert above is not None and below is not None
    assert (above.middle, below.middle) == (115, -115) and below.direction == "LONG"


def test_waves_that_no_inducement_can_end_are_forgotten() -> None:
    def lows(watch: OrderBlockWatch) -> list[int]:
        return [w.swing.time_utc_ms for w in watch.state.waves if w.swing.kind == "LOW"]

    watch = OrderBlockWatch()
    watch.on_swing(swing("LOW", 0, 100), [bar(1, 101, 140, 101, 139)])
    watch.on_swing(swing("LOW", 2, 110), [bar(3, 111, 130, 111, 129)])
    watch.on_bar(bar(4, 129, 131, 120, 121))
    watch.on_bar(bar(5, 121, 141, 121, 140))
    assert lows(watch) == [0, 2]  # 140 was the furthest up to here: it can be an inducement
    watch.on_bar(bar(6, 140, 140, 130, 131))
    assert lows(watch) == [2]
    watch.on_swing(swing("LOW", 7, 90), [])
    watch.forget_before(7)
    assert lows(watch) == [2, 7]
    watch.forget_before(8)
    assert lows(watch) == [7]


def test_it_can_be_saved_and_goes_on_the_same() -> None:
    watch = after_a_pullback()
    watch.on_inducement(swing("HIGH", 6, 160), bar(7, 150, 151, 95, 96), None)
    for later in (bar(8, 96, 151, 96, 150), bar(9, 150, 151, 95, 96)):
        saved = json.loads(json.dumps(watch.state.to_json()))
        assert OrderBlockState.from_json(saved, ()) == watch.state
        watch.on_bar(later)
    assert watch.state.phase == "ENDED"
    # Saved by a version without order blocks: begins with the swings that are known.
    fresh = OrderBlockState.from_json(None, (swing("HIGH", 6, 160), None, swing("LOW", 4, 120)))
    assert fresh.block is None and [w.swing.time_utc_ms for w in fresh.waves] == [4, 6]
