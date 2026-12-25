"""The ZigZag detector: which pivots become points, when a point is final, that nothing
reported ever changes, and that it agrees with a plain search over the stored bars."""

from __future__ import annotations

import json
from fractions import Fraction

import pytest

from app.domain.strategy.events import Bar
from app.domain.strategy.structure.zigzag import FinalSwing, ZigZagDetector, ZigZagState
from tests.unit.bars import M5, Quad, to_bars, walk

Found = tuple[str, int, int, int]  # kind, bar index, price, index of the bar that made it final


def run(bars: list[Bar], **options: object) -> list[FinalSwing]:
    detector = ZigZagDetector(**options)  # type: ignore[arg-type]
    return [found for bar in bars for found in detector.add(bar)]


def brief(found: list[FinalSwing]) -> list[Found]:
    return [
        (
            f.swing.kind,
            f.swing.time_utc_ms // M5,
            f.swing.price,
            f.swing.confirmed_at_utc_ms // M5 - 1,
        )
        for f in found
    ]


def search(
    bars: list[Bar],
    depth: int = 5,
    backstep: int = 3,
    multiple: Fraction = Fraction(3, 2),
    length: int = 14,
) -> list[Found]:
    """The same rules written the slow way, over the whole list of bars."""
    ranges = [
        max(b.high - b.low, abs(b.high - bars[i - 1].close), abs(b.low - bars[i - 1].close))
        if i
        else b.high - b.low
        for i, b in enumerate(bars)
    ]

    def total(i: int) -> int | None:
        return sum(ranges[i - length + 1 : i + 1]) if i >= length - 1 else None

    def far(ref: tuple[int, int, int], kind: int, j: int, price: int) -> bool:
        ref_total = total(ref[1])
        assert ref_total is not None
        return j - ref[1] >= backstep and (
            price - ref[2]
        ) * kind * length * multiple.denominator >= (multiple.numerator * ref_total)

    out: list[Found] = []
    seed: tuple[int, int, int] | None = None  # kind, index, price
    last: tuple[int, int, int] | None = None
    final_index = -1

    def finalise(point: tuple[int, int, int], after_index: int, at: int, snap: bool) -> None:
        nonlocal final_index
        kind, index, price = point
        if snap:
            for k in range(final_index + 1, after_index):
                wick = bars[k].high if kind == 1 else bars[k].low
                if (wick - price) * kind > 0:
                    index, price = k, wick
        out.append(("HIGH" if kind == 1 else "LOW", index, price, at))
        final_index = index

    for i in range(2 * depth, len(bars)):
        j = i - depth
        if total(j) is None:
            continue
        left, right = bars[j - depth : j], bars[j + 1 : i + 1]
        is_high = all(bars[j].high >= b.high for b in left) and all(
            bars[j].high > b.high for b in right
        )
        is_low = all(bars[j].low <= b.low for b in left) and all(bars[j].low < b.low for b in right)
        latest = last[0] if last else 0
        pivots = []
        if is_high and not (is_low and latest == 1):
            pivots.append((1, bars[j].high))
        if is_low and not (is_high and latest == -1):
            pivots.append((-1, bars[j].low))
        for kind, price in pivots:
            if last is None:
                if seed is None:
                    seed = (kind, j, price)
                elif seed[0] == kind:
                    if (price - seed[2]) * kind > 0:
                        seed = (kind, j, price)
                elif far(seed, kind, j, price):
                    finalise(seed, j, i, snap=False)
                    seed, last = None, (kind, j, price)
            elif last[0] == kind:
                if (price - last[2]) * kind > 0:
                    last = (kind, j, price)
            elif far(last, kind, j, price):
                finalise(last, j, i, snap=True)
                last = (kind, j, price)
    return out


@pytest.mark.parametrize("seed", range(12))
def test_it_agrees_with_a_plain_search_on_random_bars(seed: int) -> None:
    bars = walk(seed, 900)
    found = brief(run(bars))
    assert found == search(bars)
    assert len(found) > 20


@pytest.mark.parametrize(
    ("depth", "backstep", "multiple"),
    [(2, 0, Fraction(1)), (3, 5, Fraction(5, 2)), (8, 3, Fraction(1, 2))],
)
def test_it_agrees_with_the_search_for_other_settings(
    depth: int, backstep: int, multiple: Fraction
) -> None:
    bars = walk(99, 900)
    found = brief(run(bars, depth=depth, backstep=backstep, atr_multiple=multiple))
    assert found == search(bars, depth, backstep, multiple)
    assert found


@pytest.mark.parametrize("seed", range(6))
def test_final_swings_alternate_and_no_wick_before_them_in_the_leg_is_more_extreme(
    seed: int,
) -> None:
    bars = walk(seed, 900)
    found = brief(run(bars))
    for (kind_a, at_a, _, _), (kind_b, at_b, price_b, _) in zip(found, found[1:], strict=False):
        assert kind_a != kind_b and at_a < at_b
        leg = bars[at_a + 1 : at_b + 1]
        extreme = max(b.high for b in leg) if kind_b == "HIGH" else min(b.low for b in leg)
        assert price_b == extreme


def test_a_final_point_is_moved_to_the_true_extreme_of_its_leg() -> None:
    bars = walk(172, 900)
    found = run(bars)
    snapped = [f for f in found if f.snapped]
    assert len(snapped) == 5
    # Without the move, some accepted pivots are not the extreme of their leg; with it
    # nearly all are (the rest were passed only after they were final).
    brief_found = brief(found)
    off = 0
    for (_, at_a, _, _), (kind, _, price, _), (_, at_c, _, _) in zip(
        brief_found, brief_found[1:], brief_found[2:], strict=False
    ):
        inside = bars[at_a + 1 : at_c]
        off += price != (
            max(b.high for b in inside) if kind == "HIGH" else min(b.low for b in inside)
        )
    assert off <= 1


@pytest.mark.parametrize("seed", range(6))
def test_nothing_reported_changes_when_more_bars_arrive(seed: int) -> None:
    bars = walk(seed, 600)
    whole = brief(run(bars))
    for cut in (150, 300, 450, 599):
        part = brief(run(bars[:cut]))
        assert part == [f for f in whole if f[3] < cut]


def test_a_swing_is_usable_only_after_its_bar_and_the_bars_that_judged_it() -> None:
    found = run(walk(3, 900))
    for f in found:
        # At least `depth` bars to see the opposite pivot that made it final.
        assert f.swing.confirmed_at_utc_ms > f.swing.time_utc_ms + 5 * M5
        assert f.first_shown_at_utc_ms <= f.swing.confirmed_at_utc_ms
    assert any(f.moves for f in found)


def test_it_tells_how_far_the_move_away_from_a_swing_has_come() -> None:
    bars = walk(3, 900)
    for f in run(bars):
        after = [
            bar
            for bar in bars
            if f.swing.time_utc_ms < bar.open_utc_ms < f.swing.confirmed_at_utc_ms
        ]
        high = f.swing.kind == "LOW"
        assert f.away is not None and f.away.kind == ("HIGH" if high else "LOW")
        assert f.away.price == (
            max(bar.high for bar in after) if high else min(bar.low for bar in after)
        )


def test_a_state_saved_with_a_larger_depth_goes_on_with_a_smaller_one() -> None:
    bars = walk(8, 500)
    first = ZigZagDetector()
    for bar in bars[:250]:
        first.add(bar)
    saved = json.loads(json.dumps(first.state.to_json()))
    second = ZigZagDetector(depth=3, backstep=2, state=ZigZagState.from_json(saved))
    later = [f.swing for bar in bars[250:] for f in second.add(bar)]
    assert len(second.state.window) == 7
    # From the second swing on they are those of a detector that always had it.
    always = [f.swing for f in run(bars, depth=3, backstep=2)]
    assert len(later) > 10 and later[1:] == always[-len(later) + 1 :]


def test_the_latest_point_is_shown_but_not_reported() -> None:
    bars = walk(5, 400)
    detector = ZigZagDetector()
    assert detector.pending() is None
    found: list[FinalSwing] = []
    for bar in bars:
        found += detector.add(bar)
    pending = detector.pending()
    assert pending is not None
    assert pending.kind != found[-1].swing.kind
    assert pending.time_utc_ms > found[-1].swing.time_utc_ms


def test_state_can_be_saved_and_continued_at_any_bar() -> None:
    bars = walk(8, 500)
    expected = brief(run(bars))
    for cut in (7, 60, 250):
        first = ZigZagDetector()
        found = [f for bar in bars[:cut] for f in first.add(bar)]
        saved = json.loads(json.dumps(first.state.to_json()))
        second = ZigZagDetector(state=ZigZagState.from_json(saved))
        found += [f for bar in bars[cut:] for f in second.add(bar)]
        assert brief(found) == expected


def test_one_bar_cannot_be_both_ends_of_a_leg() -> None:
    flat: list[Quad] = [(1000, 1005, 995, 1000)] * 20
    quiet: list[Quad] = [(1000, 1004, 996, 1000)] * 6
    outside: Quad = (1000, 1005, 900, 1000)  # a local high and a local low at once
    quads = [*flat, outside, *quiet, (1000, 1100, 995, 1000), *quiet, (1000, 1005, 990, 1000)]
    quads += [*quiet, (1000, 1150, 995, 1000), *quiet]
    found = brief(run(to_bars(quads)))
    # Bar 20 seeds a high; its own low is 0 bars away, less than the spacing, so it is
    # not the next point. The seed then moves up to the 1100 wick.
    assert [f[:3] for f in found] == [("HIGH", 27, 1100), ("LOW", 34, 990)]


def test_bad_settings_are_refused() -> None:
    with pytest.raises(ValueError):
        ZigZagDetector(depth=0)
    with pytest.raises(ValueError):
        ZigZagDetector(backstep=-1)
    with pytest.raises(ValueError):
        ZigZagDetector(atr_multiple=Fraction(0))


def test_a_final_swing_says_how_far_price_went_beyond_it_meanwhile() -> None:
    bars = walk(21, 1200)
    detector = ZigZagDetector()
    some = 0
    for index, candle in enumerate(bars):
        for found in detector.add(candle):
            swing = found.swing
            sign = 1 if swing.kind == "HIGH" else -1
            since = [
                (bar.high if swing.kind == "HIGH" else bar.low)
                for bar in bars[: index + 1]
                if bar.open_utc_ms > swing.time_utc_ms
            ]
            furthest = max(since, key=lambda price: price * sign)
            assert found.passed == (furthest if (furthest - swing.price) * sign > 0 else None)
            some += found.passed is not None
    assert some > 0
