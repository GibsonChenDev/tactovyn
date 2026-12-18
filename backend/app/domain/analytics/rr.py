"""Risk-reward study (spec 04 §6, decision D10).

Each sample is one entry with its original stop. From the tick of the entry to the end of
what may be observed, the executable exit price (Bid for a long, Ask for a short) is
followed in tick order, whatever happened to the actual trade:

* ``max_r_before_stop``: the largest R reached up to the first touch of the original stop,
  or to the end if the stop was never touched. This is the achievable target potential.
* ``max_r_until_end``: the largest R over the whole observation, including after the stop.
  It describes the market only and is never used for hit rates.
* For every target r: HIT if r was reached before the stop, STOPPED if the stop came
  first (a later recovery changes nothing), UNRESOLVED if neither happened in time.

R is measured on the fixed initial risk: entry to original stop. Everything is integer
points and exact fractions; ticks arrive in bounded chunks, so memory does not grow with
the length of the period.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Literal, Protocol

import numpy as np
from numpy.typing import NDArray

Side = Literal["BUY", "SELL"]
Outcome = Literal["HIT", "STOPPED", "UNRESOLVED"]
IntArray = NDArray[np.int64]

MAX_TARGETS = 100


class Ticks(Protocol):
    @property
    def ts_utc_ms(self) -> IntArray: ...
    @property
    def seq(self) -> IntArray: ...
    @property
    def bid(self) -> IntArray: ...
    @property
    def ask(self) -> IntArray: ...


@dataclass(frozen=True, slots=True)
class Sample:
    key: str
    side: Side
    entry_points: int
    sl_points: int
    #: The tick of the entry; observation starts on it.
    entry_ts_ms: int
    entry_tick_seq: int

    @property
    def direction(self) -> int:
        return 1 if self.side == "BUY" else -1

    @property
    def risk_points(self) -> int:
        return (self.entry_points - self.sl_points) * self.direction


@dataclass(slots=True)
class SampleResult:
    sample: Sample
    #: Ticks observed. Zero only when the period ended on the entry tick's own chunk edge.
    ticks: int = 0
    max_r_before_stop: Fraction | None = None
    max_r_before_stop_ts_ms: int | None = None
    max_r_until_end: Fraction | None = None
    max_r_until_end_ts_ms: int | None = None
    stopped_ts_ms: int | None = None
    #: R at the tick that touched the stop; below -1 when the market gapped through it.
    stopped_r: Fraction | None = None
    #: For each target, the time and R of the tick that first reached it before the stop.
    hits: dict[Fraction, tuple[int, Fraction]] = field(default_factory=dict)

    def outcome(self, target: Fraction) -> Outcome:
        if target in self.hits:
            return "HIT"
        return "STOPPED" if self.stopped_ts_ms is not None else "UNRESOLVED"

    def alternative_r(self, target: Fraction) -> Fraction | None:
        """R of the counterfactual trade that took profit at ``target``: the executable
        price when it was reached, or when the stop was. None while unresolved."""
        if target in self.hits:
            return self.hits[target][1]
        return self.stopped_r


def target_grid(low: Fraction, high: Fraction, step: Fraction) -> list[Fraction]:
    if low <= 0 or step <= 0 or high < low:
        raise ValueError("targets must be positive, in ascending order, with a positive step")
    count = (high - low) // step + 1
    if count > MAX_TARGETS:
        raise ValueError(f"at most {MAX_TARGETS} targets")
    return [low + step * i for i in range(int(count))]


def study(
    samples: list[Sample], chunks: Iterable[Ticks], targets: list[Fraction]
) -> list[SampleResult]:
    """Follow every sample through the ticks. ``chunks`` are consecutive, oldest first, and
    must start no later than the earliest entry and stop where observation must stop."""
    for sample in samples:
        if sample.risk_points <= 0:
            raise ValueError(f"sample {sample.key} has no valid initial risk")
    results = [SampleResult(sample) for sample in samples]
    for chunk in chunks:
        if len(chunk.ts_utc_ms) == 0:
            continue
        for result in results:
            _follow(result, chunk, targets)
    return results


def _follow(result: SampleResult, chunk: Ticks, targets: list[Fraction]) -> None:
    sample = result.sample
    ts = chunk.ts_utc_ms
    # First tick of this chunk at or after the entry tick, in (time, sequence) order.
    start = int(np.searchsorted(ts, sample.entry_ts_ms, side="left"))
    while (
        start < len(ts)
        and ts[start] == sample.entry_ts_ms
        and chunk.seq[start] < sample.entry_tick_seq
    ):
        start += 1
    if start >= len(ts):
        return
    direction, risk, entry = sample.direction, sample.risk_points, sample.entry_points
    # Favourable move in points on the executable exit side.
    exit_side = chunk.bid if sample.side == "BUY" else chunk.ask
    gain = (exit_side[start:] - entry) * direction
    times = ts[start:]
    result.ticks += len(gain)

    best = int(gain.argmax())
    whole = Fraction(int(gain[best]), risk)
    if result.max_r_until_end is None or whole > result.max_r_until_end:
        result.max_r_until_end, result.max_r_until_end_ts_ms = whole, int(times[best])
    if result.stopped_ts_ms is not None:
        return  # after the stop only the whole-period maximum is still followed

    touched = gain <= -risk
    stop_at = int(touched.argmax()) if touched.any() else None
    live = gain if stop_at is None else gain[: stop_at + 1]
    peak = int(live.argmax())
    before = Fraction(int(live[peak]), risk)
    if result.max_r_before_stop is None or before > result.max_r_before_stop:
        result.max_r_before_stop, result.max_r_before_stop_ts_ms = before, int(times[peak])

    pending = [target for target in targets if target not in result.hits]
    if pending:
        # The running maximum never falls, so the first tick reaching each level is found
        # by bisection for all targets at once.
        running = np.maximum.accumulate(live)
        levels = np.array([math.ceil(target * risk) for target in pending], dtype=np.int64)
        first = np.searchsorted(running, levels, side="left")
        for target, index in zip(pending, first, strict=True):
            if index < len(live):
                at = int(index)
                result.hits[target] = (int(times[at]), Fraction(int(live[at]), risk))
    if stop_at is not None:
        result.stopped_ts_ms = int(times[stop_at])
        result.stopped_r = Fraction(int(gain[stop_at]), risk)


@dataclass(frozen=True, slots=True)
class TargetRow:
    target: Fraction
    hit: int
    stopped: int
    unresolved: int
    #: Mean R of the counterfactual trades that finished (hit or stopped); None if none did.
    mean_alternative_r: Fraction | None

    @property
    def total(self) -> int:
        return self.hit + self.stopped + self.unresolved

    @property
    def resolved(self) -> int:
        return self.hit + self.stopped


def target_table(results: list[SampleResult], targets: list[Fraction]) -> list[TargetRow]:
    rows = []
    for target in targets:
        outcomes = [result.outcome(target) for result in results]
        finished = [r for result in results if (r := result.alternative_r(target)) is not None]
        rows.append(
            TargetRow(
                target=target,
                hit=outcomes.count("HIT"),
                stopped=outcomes.count("STOPPED"),
                unresolved=outcomes.count("UNRESOLVED"),
                mean_alternative_r=sum(finished, Fraction(0)) / len(finished) if finished else None,
            )
        )
    return rows


def largest_target_meeting(rows: list[TargetRow], threshold: Fraction) -> Fraction | None:
    """The largest target on the grid whose hit rate (hits over all valid samples) is at
    least ``threshold``. None when no target qualifies or there are no samples."""
    qualifying = [
        row.target for row in rows if row.total and Fraction(row.hit, row.total) >= threshold
    ]
    return max(qualifying) if qualifying else None


def best_mean_target(rows: list[TargetRow]) -> TargetRow | None:
    """The target with the highest mean counterfactual R among finished samples. A
    description of this history, not a recommendation."""
    scored = [row for row in rows if row.mean_alternative_r is not None]
    return max(scored, key=lambda row: (row.mean_alternative_r, -row.target)) if scored else None
