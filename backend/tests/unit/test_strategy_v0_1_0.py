"""T04: MTF Structure CHoCH v0.1.0 — confirmation delay, close-only breaks, timeframe
order, expiry, supersede, warm-up, and no repainting. Three positive and more than three
negative cases per direction; every short case is the mirror image of a long one."""

from __future__ import annotations

import json
import random
from dataclasses import asdict
from typing import Any

import pytest

from app.domain.strategy.events import Bar, StrategyEvent
from app.domain.strategy.mtf_structure_choch.v0_1_0 import MtfStructureChoch, State

H1 = 3_600_000
M30 = 1_800_000
FAR = 10**15
Triple = tuple[int, int, int]  # high, low, close


def legs(start: int, *targets: int, steps: int = 3) -> list[Triple]:
    """Bars walking from ``start`` through each target in ``steps`` bars per leg.

    The bar that ends a leg gets a 2-point wick beyond its close, which makes it a strict
    pivot once the next leg turns back.
    """
    bars: list[Triple] = []
    price = start
    for target in targets:
        for i in range(1, steps + 1):
            close = price + (target - price) * i // steps if i < steps else target
            previous = bars[-1][2] if bars else start
            high, low = max(previous, close), min(previous, close)
            if i == steps:
                high, low = (high + 2, low) if target > price else (high, low - 2)
            bars.append((high, low, close))
        price = target
    return bars


def flat(price: int, count: int) -> list[Triple]:
    return [(price, price, price)] * count


def mirror(bars: list[Triple], around: int = 300) -> list[Triple]:
    return [(around - low, around - high, around - close) for high, low, close in bars]


def to_bars(triples: list[Triple], timeframe_ms: int, first_open_ms: int = 0) -> list[Bar]:
    bars, previous = [], triples[0][2]
    for i, (high, low, close) in enumerate(triples):
        open_ms = first_open_ms + i * timeframe_ms
        bars.append(Bar(open_ms, open_ms + timeframe_ms, previous, high, low, close))
        previous = close
    return bars


def run(
    anchor: list[Triple],
    confirm: list[Triple],
    *,
    start_ms: int = -1,
    end_ms: int = FAR,
    strategy: MtfStructureChoch | None = None,
    reload_each_step: bool = False,
) -> list[StrategyEvent]:
    """Feed both timeframes in time order, the anchor bar first when two close together."""
    strategy = strategy or MtfStructureChoch(
        anchor_timeframe="1H",
        confirm_timeframe="30m",
        start_utc_ms=start_ms,
        end_exclusive_utc_ms=end_ms,
    )
    feed = [(bar.close_utc_ms, 0, bar) for bar in to_bars(anchor, H1)] if anchor else []
    feed += [(bar.close_utc_ms, 1, bar) for bar in to_bars(confirm, M30)] if confirm else []
    events: list[StrategyEvent] = []
    for _, role, bar in sorted(feed, key=lambda item: item[:2]):
        if reload_each_step:  # what the application does between requests
            strategy.state = State.from_json(json.loads(json.dumps(strategy.state.to_json())))
        events += strategy.on_anchor_bar(bar) if role == 0 else strategy.on_confirm_bar(bar)
    return events


def kinds(events: list[StrategyEvent], *, swings: bool = False) -> list[str]:
    return [e.type for e in events if swings or e.type != "SWING_CONFIRMED"]


def one(events: list[StrategyEvent], kind: str) -> StrategyEvent:
    (event,) = [e for e in events if e.type == kind]
    return event


# Anchor (1H): low 78, higher low 88, a high 132 after it, then a close below 88.
LONG_ANCHOR = legs(100, 80, 120, 90, 130, 85)
SETUP_AT = len(LONG_ANCHOR) * H1  # the bar closing at 85 is the last one
# Confirmation (30m): highs 192 then 180, lows 168 then 158, then a close above 180.
FALLING = legs(200, 180, 190, 170, 178, 160)
CHOCH = legs(160, 187)


def long_confirm(lead: int = 14) -> list[Triple]:
    """Flat bars first, so the change of character happens after the anchor setup."""
    return flat(200, lead) + FALLING + CHOCH


def both(
    case: str, anchor: list[Triple], confirm: list[Triple]
) -> tuple[list[Triple], list[Triple]]:
    return (anchor, confirm) if case == "LONG" else (mirror(anchor), mirror(confirm))


DIRECTIONS = pytest.mark.parametrize("direction", ["LONG", "SHORT"])


# ------------------------------------------------------------------ positives


@DIRECTIONS
def test_setup_then_change_of_character_gives_one_signal(direction: str) -> None:
    anchor, confirm = both(direction, LONG_ANCHOR, long_confirm())
    events = run(anchor, confirm)
    assert kinds(events) == ["ANCHOR_SETUP", "CHOCH_CONFIRMED", "SIGNAL_READY"]

    setup = one(events, "ANCHOR_SETUP")
    assert (setup.direction, setup.timeframe, setup.detected_at_utc_ms) == (
        direction,
        "1H",
        SETUP_AT,
    )
    names = ("L1", "L2", "H") if direction == "LONG" else ("H1", "H2", "L")
    prices = [setup.referenced_swings[name]["price"] for name in names]
    assert prices == ([78, 88, 132] if direction == "LONG" else [222, 212, 168])
    assert setup.price_levels["level"] == prices[1]
    # Every swing it refers to was known before the bar that broke the level.
    assert all(s["confirmed_at_utc_ms"] < SETUP_AT for s in setup.referenced_swings.values())

    signal = one(events, "SIGNAL_READY")
    assert (signal.direction, signal.timeframe, signal.setup_id) == (
        direction,
        "30m",
        setup.setup_id,
    )
    assert signal.detected_at_utc_ms == len(confirm) * M30 > SETUP_AT
    assert signal.price_levels["level"] == (180 if direction == "LONG" else 120)
    assert signal.price_levels["sl_reference"] == (158 if direction == "LONG" else 142)
    assert one(events, "CHOCH_CONFIRMED").price_levels == signal.price_levels


@DIRECTIONS
def test_breaking_the_saved_opposite_level_is_recorded_once_and_not_required(
    direction: str,
) -> None:
    # After the setup the anchor closes back above the saved high 132, twice.
    anchor = LONG_ANCHOR + legs(85, 140, 120, 141)
    anchor, confirm = both(direction, anchor, long_confirm(lead=40))
    events = run(anchor, confirm)
    assert kinds(events) == [
        "ANCHOR_SETUP",
        "ANCHOR_OTHER_LEVEL_BREAK",
        "CHOCH_CONFIRMED",
        "SIGNAL_READY",
    ]
    context = one(events, "ANCHOR_OTHER_LEVEL_BREAK")
    assert context.price_levels["level"] == (132 if direction == "LONG" else 168)
    assert context.setup_id == one(events, "ANCHOR_SETUP").setup_id


@DIRECTIONS
def test_swings_known_before_the_setup_may_be_used_but_the_break_must_come_after(
    direction: str,
) -> None:
    # The falling structure is complete before the anchor setup; only the break is later.
    confirm = FALLING + flat(160, 16) + CHOCH
    assert (len(FALLING) + 3) * M30 < SETUP_AT < len(confirm) * M30
    anchor, confirm = both(direction, LONG_ANCHOR, confirm)
    events = run(anchor, confirm)
    assert kinds(events) == ["ANCHOR_SETUP", "CHOCH_CONFIRMED", "SIGNAL_READY"]
    signal = one(events, "SIGNAL_READY")
    assert all(s["confirmed_at_utc_ms"] < SETUP_AT for s in signal.referenced_swings.values())


# ------------------------------------------------------------------ negatives


@DIRECTIONS
def test_a_wick_through_the_level_is_not_a_break(direction: str) -> None:
    anchor = LONG_ANCHOR[:-1] + [(100, 80, 89)]  # low 80 is under 88, the close 89 is not
    anchor, confirm = both(direction, anchor, long_confirm())
    assert kinds(run(anchor, confirm)) == []


@DIRECTIONS
def test_closing_exactly_on_the_level_is_not_a_break(direction: str) -> None:
    anchor = LONG_ANCHOR[:-1] + [(100, 86, 88)]
    anchor, confirm = both(direction, anchor, long_confirm())
    assert kinds(run(anchor, confirm)) == []
    # ...and neither is a confirmation close exactly on the lower high.
    confirm_touch = flat(200, 14) + FALLING + [(169, 160, 169), (178, 169, 178), (180, 178, 180)]
    anchor, confirm = both(direction, LONG_ANCHOR, confirm_touch)
    assert kinds(run(anchor, confirm)) == ["ANCHOR_SETUP"]


@DIRECTIONS
def test_the_second_low_must_be_higher_than_the_first(direction: str) -> None:
    for second_low_close in (80, 70):  # an equal low (78) and a lower one (68)
        anchor = legs(100, 80, 120, second_low_close, 130, second_low_close - 10)
        anchor, confirm = both(direction, anchor, long_confirm())
        assert "ANCHOR_SETUP" not in kinds(run(anchor, confirm))


@DIRECTIONS
def test_the_high_after_the_second_low_must_be_confirmed_before_the_break(direction: str) -> None:
    # Straight down from the peak: the break comes one bar after it, before two bars
    # have closed to its right.
    anchor = legs(100, 80, 120, 90, 130) + [(130, 80, 85)]
    anchor, confirm = both(direction, anchor, long_confirm())
    assert kinds(run(anchor, confirm)) == []


@DIRECTIONS
def test_equal_highs_or_lows_are_not_swings(direction: str) -> None:
    triples = [(10, 5, 8), (11, 6, 9), (15, 7, 12), (15, 8, 11), (12, 6, 9), (11, 5, 8), (10, 4, 7)]
    bars = triples if direction == "LONG" else mirror(triples, 20)
    assert kinds(run(bars, []), swings=True) == []
    triples[3] = (14, 8, 11)  # now the middle high stands alone
    bars = triples if direction == "LONG" else mirror(triples, 20)
    (swing,) = run(bars, [])
    assert swing.type == "SWING_CONFIRMED"
    assert swing.price_levels["level"] == (15 if direction == "LONG" else 5)
    # Known two bars after the pivot bar, not before.
    assert (swing.event_time_utc_ms, swing.detected_at_utc_ms) == (2 * H1, 5 * H1)


@DIRECTIONS
def test_a_confirmation_bar_closing_with_the_setup_cannot_confirm_it(direction: str) -> None:
    # 12 flat bars put the crossing bar's close exactly on the anchor bar's close.
    confirm = flat(200, 12) + FALLING + CHOCH
    assert len(confirm) * M30 == SETUP_AT
    anchor, confirm = both(direction, LONG_ANCHOR, confirm)
    events = run(anchor, confirm)
    assert kinds(events) == ["ANCHOR_SETUP"]
    # The crossing is over; staying above the level later is not a new crossing.
    more = confirm + (flat(187, 6) if direction == "LONG" else mirror(flat(187, 6)))
    assert kinds(run(anchor, more)) == ["ANCHOR_SETUP"]


@DIRECTIONS
def test_no_signal_unless_both_highs_and_lows_are_falling(direction: str) -> None:
    rising_high = legs(200, 180, 190, 170, 196, 160)  # second high 198 is above 192
    rising_low = legs(200, 180, 190, 170, 178, 172)  # second low 170 is above 168
    # Two quiet bars confirm that second low before the close above the latest high (180).
    after_low = [(176, 172, 175), (177, 173, 176), *legs(176, 187)]
    for structure, crossing in ((rising_high, legs(160, 199)), (rising_low, after_low)):
        anchor, confirm = both(direction, LONG_ANCHOR, flat(200, 14) + structure + crossing)
        assert kinds(run(anchor, confirm)) == ["ANCHOR_SETUP"]


@DIRECTIONS
def test_a_setup_expires_on_the_tenth_anchor_close(direction: str) -> None:
    anchor = LONG_ANCHOR + flat(85, 12)
    late = long_confirm(lead=14 + 22)  # the change of character comes after the expiry
    anchor, confirm = both(direction, anchor, late)
    events = run(anchor, confirm)
    assert kinds(events) == ["ANCHOR_SETUP", "SETUP_EXPIRED"]
    expired = one(events, "SETUP_EXPIRED")
    assert expired.detected_at_utc_ms == SETUP_AT + 10 * H1
    assert expired.setup_id == one(events, "ANCHOR_SETUP").setup_id


@DIRECTIONS
def test_expiry_is_handled_before_a_confirmation_closing_at_the_same_time(direction: str) -> None:
    anchor = LONG_ANCHOR + flat(85, 10)
    lead = 14 + 18  # the crossing bar closes exactly with the tenth anchor bar
    confirm = long_confirm(lead=lead)
    assert len(confirm) * M30 == SETUP_AT + 10 * H1
    anchor_bars, confirm_bars = both(direction, anchor, confirm)
    assert kinds(run(anchor_bars, confirm_bars)) == ["ANCHOR_SETUP", "SETUP_EXPIRED"]
    # One confirmation bar earlier it is still in time.
    anchor_bars, confirm_bars = both(direction, anchor, long_confirm(lead=lead - 1))
    assert kinds(run(anchor_bars, confirm_bars)) == [
        "ANCHOR_SETUP",
        "CHOCH_CONFIRMED",
        "SIGNAL_READY",
    ]


@DIRECTIONS
def test_crossing_the_same_level_again_does_not_start_another_setup(direction: str) -> None:
    # Back above 88 and below it again, with the same reference swings.
    anchor = (
        LONG_ANCHOR + [(95, 85, 95), (95, 84, 84)] + flat(84, 12) + [(95, 84, 95), (95, 83, 83)]
    )
    anchor, _ = both(direction, anchor, [])
    events = run(anchor, [])
    assert kinds(events).count("ANCHOR_SETUP") == 1


@DIRECTIONS
def test_a_newer_setup_replaces_the_waiting_one(direction: str) -> None:
    # After the first setup: low 83, a higher low 93, a high 117 after it, then a close
    # below 93 nine bars after the first setup.
    anchor = LONG_ANCHOR + legs(85, 110, 95, 115, steps=2) + legs(115, 90)
    anchor, _ = both(direction, anchor, [])
    events = run(anchor, [])
    assert kinds(events) == ["ANCHOR_SETUP", "SETUP_SUPERSEDED", "ANCHOR_SETUP"]
    first, replaced, second = (e for e in events if e.type != "SWING_CONFIRMED")
    assert replaced.setup_id == first.setup_id != second.setup_id
    assert replaced.details["superseded_by"] == second.setup_id
    assert second.detected_at_utc_ms - first.detected_at_utc_ms < 10 * H1  # it had not expired


# ----------------------------------------------------- period, warm-up, replay


@DIRECTIONS
def test_warm_up_builds_structure_but_starts_nothing(direction: str) -> None:
    anchor, confirm = both(direction, LONG_ANCHOR, long_confirm())
    # The period starts exactly when the breaking bar closes: that bar is still warm-up.
    events = run(anchor, confirm, start_ms=SETUP_AT)
    assert kinds(events) == []
    swings = [e for e in events if e.type == "SWING_CONFIRMED"]
    assert swings and all(e.details["warmup"] == (e.detected_at_utc_ms <= SETUP_AT) for e in swings)
    # One millisecond earlier the same bar belongs to the period.
    assert kinds(run(anchor, confirm, start_ms=SETUP_AT - 1)) == [
        "ANCHOR_SETUP",
        "CHOCH_CONFIRMED",
        "SIGNAL_READY",
    ]


@DIRECTIONS
def test_nothing_is_signalled_on_the_bar_that_closes_at_the_end(direction: str) -> None:
    anchor, confirm = both(direction, LONG_ANCHOR, long_confirm())
    signal_at = len(confirm) * M30
    assert kinds(run(anchor, confirm, end_ms=signal_at)) == ["ANCHOR_SETUP"]
    assert kinds(run(anchor, confirm, end_ms=signal_at + 1))[-1] == "SIGNAL_READY"


def test_warming_up_until_both_timeframes_have_two_highs_and_two_lows() -> None:
    strategy = MtfStructureChoch(
        anchor_timeframe="1H", confirm_timeframe="30m", start_utc_ms=-1, end_exclusive_utc_ms=FAR
    )
    assert strategy.warming_up()
    run(LONG_ANCHOR, [], strategy=strategy)
    assert strategy.warming_up()  # the confirmation timeframe has nothing yet
    fresh = MtfStructureChoch(
        anchor_timeframe="1H", confirm_timeframe="30m", start_utc_ms=-1, end_exclusive_utc_ms=FAR
    )
    run(LONG_ANCHOR, FALLING + CHOCH, strategy=fresh)
    assert not fresh.warming_up()


def random_bars(rng: random.Random, count: int) -> list[Triple]:
    bars, price = [], 1000
    for _ in range(count):
        close = price + rng.randint(-12, 12)
        bars.append(
            (max(price, close) + rng.randint(0, 4), min(price, close) - rng.randint(0, 4), close)
        )
        price = close
    return bars


def as_json(events: list[StrategyEvent]) -> list[dict[str, Any]]:
    return [asdict(event) for event in events]


def test_random_series_cover_every_outcome() -> None:
    seen: set[str] = set()
    for seed in range(12):
        rng = random.Random(seed)
        seen |= set(kinds(run(random_bars(rng, 400), random_bars(rng, 800))))
    assert {"ANCHOR_SETUP", "SIGNAL_READY", "SETUP_EXPIRED"} <= seen


@pytest.mark.parametrize("seed", range(12))
def test_history_is_never_repainted_and_survives_being_reloaded(seed: int) -> None:
    rng = random.Random(seed)
    anchor, confirm = random_bars(rng, 400), random_bars(rng, 800)
    full = run(anchor, confirm)
    assert "ANCHOR_SETUP" in kinds(full), "scenario too quiet"

    # Saving and restoring the state between every bar changes nothing.
    assert as_json(run(anchor, confirm, reload_each_step=True)) == as_json(full)

    # Whatever happens later, what was reported up to a moment stays exactly the same.
    for cut in (37, 120, 251):
        until = cut * H1
        known = [e for e in as_json(full) if e["detected_at_utc_ms"] <= until]
        other_future = anchor[:cut] + random_bars(rng, 400 - cut)
        other_confirm = confirm[: cut * 2] + random_bars(rng, 800 - cut * 2)
        replay = [
            e for e in as_json(run(other_future, other_confirm)) if e["detected_at_utc_ms"] <= until
        ]
        assert replay == known

    # Nothing refers to a swing that was not yet confirmed, and ids are unique.
    for event in full:
        assert event.event_time_utc_ms <= event.detected_at_utc_ms
        if event.type != "SWING_CONFIRMED":
            for swing in event.referenced_swings.values():
                assert swing["confirmed_at_utc_ms"] < event.detected_at_utc_ms
    assert len({e.event_id for e in full}) == len(full)
