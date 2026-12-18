"""The risk-reward study against the cases named in spec 04 §6.4 (T12)."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction as F

import numpy as np
import pytest
from numpy.typing import NDArray

from app.domain.analytics import rr


@dataclass(frozen=True)
class Batch:
    ts_utc_ms: NDArray[np.int64]
    seq: NDArray[np.int64]
    bid: NDArray[np.int64]
    ask: NDArray[np.int64]


SPREAD = 2
GRID = rr.target_grid(F(1, 2), F(10), F(1, 2))


def ticks(bids: list[int], *, start_ms: int = 1000, spread: int = SPREAD) -> Batch:
    bid = np.array(bids, dtype=np.int64)
    n = len(bids)
    return Batch(
        np.arange(start_ms, start_ms + n * 1000, 1000, dtype=np.int64),
        np.zeros(n, dtype=np.int64),
        bid,
        bid + spread,
    )


def split(batch: Batch, at: int) -> list[Batch]:
    return [
        Batch(batch.ts_utc_ms[:at], batch.seq[:at], batch.bid[:at], batch.ask[:at]),
        Batch(batch.ts_utc_ms[at:], batch.seq[at:], batch.bid[at:], batch.ask[at:]),
    ]


# A long that buys at ask 1000 (bid 998) with its stop 100 points below: 1R = 100 points.
LONG = rr.Sample("L", "BUY", 1000, 900, 1000, 0)


def run(bids: list[int], sample: rr.Sample = LONG, targets: list[F] = GRID) -> rr.SampleResult:
    return rr.study([sample], [ticks(bids)], targets)[0]


def test_target_then_stop() -> None:
    result = run([998, 1100, 1210, 1000, 900, 1500])
    assert result.outcome(F(1)) == "HIT"
    assert result.outcome(F(2)) == "HIT"
    assert result.outcome(F(5, 2)) == "STOPPED"  # 2.1R was the most before the stop
    assert result.max_r_before_stop == F(21, 10)
    assert result.stopped_ts_ms == 5000
    assert result.max_r_until_end == F(5)


def test_stop_first_then_four_r_is_not_a_hit() -> None:
    result = run([998, 950, 900, 1400])
    assert all(result.outcome(target) == "STOPPED" for target in GRID)
    assert result.hits == {}
    assert result.max_r_before_stop == F(-2, 100)  # the entry tick itself: bid 998
    assert result.max_r_until_end == F(4)  # market description only
    assert result.stopped_r == F(-1)


def test_spec_example_actual_2r_then_3r_then_stop_then_4r() -> None:
    # The actual trade took profit at 2R; the study does not care and keeps observing.
    result = run([998, 1200, 1300, 950, 900, 1400])
    assert result.max_r_before_stop == F(3)
    assert result.max_r_before_stop_ts_ms == 3000
    assert result.max_r_until_end == F(4)
    assert result.max_r_until_end_ts_ms == 6000
    assert result.stopped_ts_ms == 5000
    assert result.outcome(F(3)) == "HIT"
    assert result.outcome(F(7, 2)) == "STOPPED"
    assert result.outcome(F(4)) == "STOPPED"


def test_unresolved_at_the_end_of_the_period() -> None:
    result = run([998, 1050, 1120, 1080])
    assert result.stopped_ts_ms is None
    assert result.outcome(F(1)) == "HIT"
    assert result.outcome(F(3, 2)) == "UNRESOLVED"
    assert result.alternative_r(F(3, 2)) is None
    assert result.max_r_before_stop == result.max_r_until_end == F(12, 10)


def test_gap_through_the_stop_and_through_a_target() -> None:
    # Target: the price jumps over 1R and 1.5R; they are hit at the tradable price, 1.7R.
    # Stop: the price jumps below the stop; the counterfactual loses more than 1R.
    result = run([998, 1170, 1000, 850])
    assert result.hits[F(1)] == (2000, F(17, 10))
    assert result.alternative_r(F(3, 2)) == F(17, 10)
    assert result.outcome(F(2)) == "STOPPED"
    assert result.stopped_r == F(-3, 2)
    assert result.alternative_r(F(2)) == F(-3, 2)


def test_target_and_stop_levels_are_inclusive() -> None:
    assert run([998, 1100]).outcome(F(1)) == "HIT"  # exactly 1R
    assert run([998, 1099]).outcome(F(1)) == "UNRESOLVED"
    assert run([998, 900]).stopped_ts_ms == 2000  # exactly on the stop
    assert run([998, 901]).stopped_ts_ms is None


def test_short_is_measured_on_the_ask() -> None:
    # Sells at bid 1000, stop 100 above. Ask = bid + 2.
    short = rr.Sample("S", "SELL", 1000, 1100, 1000, 0)
    result = run([1000, 900, 898, 1098, 1200], short)
    # ask: 1002, 902, 900, 1100, 1202 → R: -0.02, 0.98, 1.0, -1.0 (stop), ...
    assert result.outcome(F(1)) == "HIT"
    assert result.hits[F(1)][0] == 3000  # bid 898 → ask 900; bid 900 was not enough
    assert result.stopped_ts_ms == 4000  # ask 1100 touches the stop while bid is 1098
    assert result.stopped_r == F(-1)
    assert result.max_r_before_stop == F(1)


def test_observation_starts_on_the_entry_tick_not_before() -> None:
    # Earlier ticks would have hit 4R; they are before the entry and must be ignored.
    sample = rr.Sample("L", "BUY", 1000, 900, 3000, 0)
    result = rr.study([sample], [ticks([1400, 1400, 998, 1050])], GRID)[0]
    assert result.ticks == 2
    assert result.max_r_until_end == F(1, 2)
    assert result.outcome(F(1)) == "UNRESOLVED"


def test_entry_tick_sequence_orders_ticks_of_the_same_millisecond() -> None:
    batch = Batch(
        np.array([1000, 1000, 1000, 2000], dtype=np.int64),
        np.array([0, 1, 2, 0], dtype=np.int64),
        np.array([1500, 998, 1010, 1020], dtype=np.int64),
        np.array([1502, 1000, 1012, 1022], dtype=np.int64),
    )
    sample = rr.Sample("L", "BUY", 1000, 900, 1000, 1)
    result = rr.study([sample], [batch], GRID)[0]
    assert result.ticks == 3
    assert result.max_r_until_end == F(20, 100)


@pytest.mark.parametrize("at", [1, 2, 3, 4, 5])
def test_result_does_not_depend_on_how_ticks_are_chunked(at: int) -> None:
    bids = [998, 1200, 1300, 950, 900, 1400]
    whole = rr.study([LONG], [ticks(bids)], GRID)[0]
    parts = rr.study([LONG], split(ticks(bids), at), GRID)[0]
    assert parts == whole


def test_hit_counts_never_rise_with_the_target_and_rates_sum_to_one() -> None:
    rng = np.random.default_rng(7)
    walk = (1000 + np.cumsum(rng.integers(-40, 41, size=4000))).tolist()
    batch = ticks(walk)
    samples = []
    for i in range(0, 3600, 90):
        bid, ask = int(batch.bid[i]), int(batch.ask[i])
        if i % 2:
            samples.append(rr.Sample(f"s{i}", "BUY", ask, ask - 120, int(batch.ts_utc_ms[i]), 0))
        else:
            samples.append(rr.Sample(f"s{i}", "SELL", bid, bid + 120, int(batch.ts_utc_ms[i]), 0))
    results = rr.study(samples, split(batch, 1777), GRID)
    table = rr.target_table(results, GRID)
    hits = [row.hit for row in table]
    assert hits == sorted(hits, reverse=True)
    assert hits[0] > 0 and any(row.stopped for row in table)
    for row in table:
        assert row.hit + row.stopped + row.unresolved == len(samples)
    # Brute force, tick by tick, for every sample and target.
    for result in results:
        s = result.sample
        side = batch.bid if s.side == "BUY" else batch.ask
        start = int(np.searchsorted(batch.ts_utc_ms, s.entry_ts_ms))
        for target in GRID:
            expected = "UNRESOLVED"
            for price in side[start:].tolist():
                gain = (price - s.entry_points) * s.direction
                if gain >= target * s.risk_points:
                    expected = "HIT"
                    break
                if gain <= -s.risk_points:
                    expected = "STOPPED"
                    break
            assert result.outcome(target) == expected


def test_a_tick_that_reaches_target_and_stop_cannot_exist_but_target_wins_before_stop() -> None:
    # Target on one tick, stop on the next: order decides.
    assert run([998, 1100, 900]).outcome(F(1)) == "HIT"
    assert run([998, 900, 1100]).outcome(F(1)) == "STOPPED"


def test_target_table_threshold_and_expectancy() -> None:
    # Four long samples on the same ticks, entered at different prices.
    bids = [998, 1100, 1210, 1000, 880, 1300]
    samples = [
        rr.Sample("a", "BUY", 1000, 900, 1000, 0),  # 1R, 2R hit; then stopped at -1.2R
        rr.Sample("b", "BUY", 1000, 950, 1000, 0),  # risk 50: up to 4.2R; stopped at -2.4R
        rr.Sample("c", "BUY", 1000, 800, 1000, 0),  # risk 200: max 1.5R, never stopped
        rr.Sample("d", "BUY", 1300, 1250, 4000, 0),  # enters late at 1300; bid 1000: gap stop
    ]
    targets = [F(1), F(2), F(3)]
    results = rr.study(samples, [ticks(bids)], targets)
    table = rr.target_table(results, targets)
    one, two, three = table
    assert (one.hit, one.stopped, one.unresolved) == (3, 1, 0)
    assert (two.hit, two.stopped, two.unresolved) == (2, 1, 1)
    assert (three.hit, three.stopped, three.unresolved) == (1, 2, 1)
    # 1R: a hits at 1.0R (bid 1100), b at 2.0R (same tick), c at 1.05R (bid 1210), d -6R.
    assert one.mean_alternative_r == (F(1) + F(2) + F(105, 100) + F(-6)) / 4
    # 3R: a stopped -1.2R, b hit at 4.2R, c unresolved, d -6R → mean of the three finished.
    assert three.resolved == 3
    assert three.mean_alternative_r == (F(-12, 10) + F(42, 10) + F(-6)) / 3
    assert rr.largest_target_meeting(table, F(1, 2)) == F(2)  # 2/4 = 50 % qualifies
    assert rr.largest_target_meeting(table, F(3, 4)) == F(1)
    assert rr.largest_target_meeting(table, F(9, 10)) is None
    best = rr.best_mean_target(table)
    # Means: 1R → -0.4875, 2R → (2.1 + 2.0 - 6) / 3 = -0.6333, 3R → -1.0.
    assert two.mean_alternative_r == (F(21, 10) + F(2) + F(-6)) / 3
    assert best is not None and best.target == F(1)


def test_no_valid_samples_gives_no_rates() -> None:
    table = rr.target_table([], GRID)
    assert all(row.total == 0 and row.mean_alternative_r is None for row in table)
    assert rr.largest_target_meeting(table, F(1, 2)) is None
    assert rr.best_mean_target(table) is None


def test_invalid_risk_is_refused_not_studied() -> None:
    with pytest.raises(ValueError):
        rr.study([rr.Sample("x", "BUY", 1000, 1000, 1000, 0)], [ticks([998])], GRID)


def test_grid_limits() -> None:
    assert rr.target_grid(F(1, 2), F(10), F(1, 2))[-1] == F(10)
    assert len(rr.target_grid(F(1, 2), F(10), F(1, 2))) == 20
    assert rr.target_grid(F(1), F(2), F(3, 10)) == [F(1), F(13, 10), F(16, 10), F(19, 10)]
    for bad in [(F(0), F(1), F(1)), (F(1), F(1, 2), F(1)), (F(1), F(2), F(0))]:
        with pytest.raises(ValueError):
            rr.target_grid(*bad)
    with pytest.raises(ValueError):
        rr.target_grid(F(1, 100), F(10), F(1, 100))
