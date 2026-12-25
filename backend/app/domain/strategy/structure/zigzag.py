"""Swing highs and lows by a filtered ZigZag.

The pivot engine is a port of "ZigZag Core" v2.2.2 by WavesUnchained
(https://github.com/casoon/pine-scripts, indicators/market_structure/zigzag_core, MIT
licence). A local high or low becomes a point of the ZigZag after four tests, in order:

1. Depth: its wick is not below any of the ``depth`` bars before it and is above every
   one of the ``depth`` bars after it (mirror for a low). So it can be known only
   ``depth`` bars later.
2. Alternation: a high follows a low and a low follows a high. A more extreme point of
   the same side as the latest one *replaces* it instead of adding a point.
3. Spacing: it is at least ``backstep`` bars after the latest point.
4. Reversal: it is at least ``atr_multiple`` average true ranges away from the latest
   point, measured with the range at that latest point's bar.

Because of rule 2 the latest point can still move. A point is final only when the
opposite point after it has been accepted. This detector reports *final* points only:
what it has reported never changes, and a strategy may use a swing only from the close of
the bar that made it final (``Swing.confirmed_at_utc_ms``). The latest, still movable
point is available from ``pending`` for display.

Where this differs from the Pine script, and why:

* Only the ATR reversal mode. The script's default adds a fixed 0.5 % floor, which makes
  the number of points depend on the timeframe and the instrument.
* The average true range is the plain average of the last ``range_length`` true ranges
  (``TrueRangeWindow``), not the smoothed one, so results do not depend on where the
  history starts, and every comparison is whole-number arithmetic.
* When a point becomes final it is moved to the true extreme of its leg: the highest
  wick (lowest for a low) between the final point before it and the opposite point that
  made it final. The script leaves it on the accepted pivot, which in a few per cent of
  legs is not the extreme and draws a line through the candles.
* ``settle``, on request only: once price has gone beyond the latest point again, the
  extreme in between is accepted without waiting for the rest of its ``depth`` bars.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from fractions import Fraction
from typing import Any, Final

from app.domain.strategy.events import Bar, Swing, SwingKind
from app.domain.strategy.structure.true_range import TrueRangeWindow

DEFAULT_DEPTH: Final = 5
DEFAULT_BACKSTEP: Final = 3
DEFAULT_ATR_MULTIPLE: Final = Fraction(3, 2)
DEFAULT_RANGE_LENGTH: Final = 14


@dataclass(frozen=True, slots=True)
class SeenBar:
    """What the detector keeps of a bar."""

    number: int
    open_utc_ms: int
    high: int
    low: int
    #: Sum of the true-range window at this bar's close; None while it was still filling.
    range_total: int | None


@dataclass(frozen=True, slots=True)
class Point:
    """An accepted point of the ZigZag that may still be replaced."""

    kind: SwingKind
    number: int
    time_utc_ms: int
    price: int
    range_total: int
    #: Close time of the bar at which a point first stood at this end of the leg.
    shown_at_utc_ms: int
    #: How many times a more extreme pivot of the same side replaced it.
    moves: int = 0


@dataclass(frozen=True, slots=True)
class FinalSwing:
    swing: Swing
    #: The final swing before it, of the opposite kind: the other end of the leg.
    previous: Swing | None
    #: Close time of the bar at which a point first stood at this end of the leg.
    first_shown_at_utc_ms: int
    #: How many times the point moved to a more extreme pivot before it became final.
    moves: int
    #: Closed bars from the swing's bar to the bar that made it final.
    bars_to_final: int
    #: True when the final point is not the last accepted pivot but a more extreme wick
    #: of the same leg.
    snapped: bool
    #: The furthest wick beyond the swing among the bars after it, up to and including
    #: the bar that made it final; None when no wick went beyond. A swing is final some
    #: bars after it formed, and price can go through it in between.
    passed: int | None = None
    #: Open time of the bar with that wick.
    passed_at_utc_ms: int | None = None
    #: The furthest wick of the other side among those same bars: how far the move away from
    #: the swing has come. Not a final swing itself.
    away: Swing | None = None


@dataclass(slots=True)
class ZigZagState:
    true_range: TrueRangeWindow
    bars_seen: int = 0
    #: The last ``2 * depth + 1`` bars, oldest first: the window a pivot is judged in.
    window: list[SeenBar] = field(default_factory=list)
    #: Every bar after the latest final swing's bar, oldest first: where a point that
    #: becomes final is moved to the true extreme of its leg.
    leg: list[SeenBar] = field(default_factory=list)
    #: Before the first two points: the most extreme pivot seen so far.
    seed: Point | None = None
    #: The latest accepted point. It can still be replaced.
    last: Point | None = None
    #: The latest final swing and the number of its bar.
    final: Swing | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "true_range": self.true_range.to_json(),
            "bars_seen": self.bars_seen,
            "window": [asdict(bar) for bar in self.window],
            "leg": [asdict(bar) for bar in self.leg],
            "seed": asdict(self.seed) if self.seed else None,
            "last": asdict(self.last) if self.last else None,
            "final": self.final.as_dict() if self.final else None,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> ZigZagState:
        return cls(
            true_range=TrueRangeWindow.from_json(data["true_range"]),
            bars_seen=data["bars_seen"],
            window=[SeenBar(**bar) for bar in data["window"]],
            leg=[SeenBar(**bar) for bar in data["leg"]],
            seed=Point(**data["seed"]) if data["seed"] else None,
            last=Point(**data["last"]) if data["last"] else None,
            final=Swing(**data["final"]) if data["final"] else None,
        )


def _sign(kind: SwingKind) -> int:
    return 1 if kind == "HIGH" else -1


class ZigZagDetector:
    """Feed closed bars of one timeframe, oldest first."""

    def __init__(
        self,
        *,
        depth: int = DEFAULT_DEPTH,
        backstep: int = DEFAULT_BACKSTEP,
        atr_multiple: Fraction = DEFAULT_ATR_MULTIPLE,
        range_length: int = DEFAULT_RANGE_LENGTH,
        state: ZigZagState | None = None,
    ) -> None:
        if depth < 1:
            raise ValueError("depth must be at least 1")
        if backstep < 0:
            raise ValueError("backstep must not be negative")
        if atr_multiple <= 0:
            raise ValueError("atr_multiple must be positive")
        self.depth = depth
        self.backstep = backstep
        self.atr_multiple = atr_multiple
        self.state = state or ZigZagState(TrueRangeWindow(range_length))
        if self.state.true_range.length != range_length:
            raise ValueError("saved state was made with a different range_length")

    def pending(self) -> Point | None:
        """The latest accepted point. It is not final: a more extreme pivot of the same
        side replaces it. None before the first two points."""
        return self.state.last

    def add(self, bar: Bar) -> list[FinalSwing]:
        """Record a closed bar; returns the swings it makes final, earliest first."""
        state = self.state
        state.true_range.add(bar)
        state.bars_seen += 1
        seen = SeenBar(
            number=state.bars_seen,
            open_utc_ms=bar.open_utc_ms,
            high=bar.high,
            low=bar.low,
            range_total=state.true_range.total if state.true_range.ready else None,
        )
        state.window.append(seen)
        state.leg.append(seen)
        size = 2 * self.depth + 1
        if len(state.window) > size:
            # More than one only right after a state saved with a larger ``depth``.
            del state.window[:-size]
        if len(state.window) < size:
            return []
        centre = state.window[self.depth]
        if centre.range_total is None:
            return []  # no range to measure a reversal from this bar with
        before = state.window[: self.depth]
        after = state.window[self.depth + 1 :]
        is_high = all(centre.high >= b.high for b in before) and all(
            centre.high > b.high for b in after
        )
        is_low = all(centre.low <= b.low for b in before) and all(centre.low < b.low for b in after)
        # An outside bar can be both. Which wick came first inside it is not known, so
        # the one that continues the alternation is taken and the other is dropped.
        latest = state.last.kind if state.last else None
        final: list[FinalSwing] = []
        if is_high and not (is_low and latest == "HIGH"):
            final += self._pivot("HIGH", centre, bar.close_utc_ms)
        if is_low and not (is_high and latest == "LOW"):
            final += self._pivot("LOW", centre, bar.close_utc_ms)
        return final

    def settle(self, bar: Bar) -> list[FinalSwing]:
        """Call after ``add`` with the same bar. When this bar goes beyond the latest point,
        the move away from that point is over: the extreme in between cannot change any
        more. If it is still waiting for its ``depth`` bars and passes every other test, it
        is accepted now, which makes the latest point final. ``add`` alone would do so some
        bars later, unless price fell back beyond the extreme before that."""
        state = self.state
        last = state.last
        if last is None:
            return []
        sign = _sign(last.kind)

        def out(seen: SeenBar) -> int:
            """How far the bar's wick reaches to the side of the latest point."""
            return sign * (seen.high if last.kind == "HIGH" else seen.low)

        def back(seen: SeenBar) -> int:
            return -sign * (seen.low if last.kind == "HIGH" else seen.high)

        *earlier, now = state.leg
        # The end of the leg so far: the point itself, or a further wick next to it.
        top = max(earlier, key=out, default=None)
        if top is None or out(now) <= out(top):
            return []
        between = [seen for seen in earlier if seen.number > top.number]
        # The latest of equal ones, as in the depth test.
        extreme = max(between, key=lambda seen: (back(seen), seen.number), default=None)
        if (
            extreme is None
            or back(now) >= back(extreme)  # this bar has both: which came first is not known
            or extreme.number <= now.number - self.depth  # judged by ``add`` already
            or extreme.range_total is None
        ):
            return []
        before = [s for s in state.window if 0 < extreme.number - s.number <= self.depth]
        if any(back(seen) > back(extreme) for seen in before):
            return []
        kind: SwingKind = "LOW" if last.kind == "HIGH" else "HIGH"
        return self._pivot(kind, extreme, bar.close_utc_ms)

    # ----------------------------------------------------------------- the engine

    def _pivot(self, kind: SwingKind, at: SeenBar, known_at: int) -> list[FinalSwing]:
        state = self.state
        assert at.range_total is not None
        price = at.high if kind == "HIGH" else at.low
        point = Point(kind, at.number, at.open_utc_ms, price, at.range_total, known_at)
        last = state.last
        if last is None:
            seed = state.seed
            if seed is None:
                state.seed = point
            elif seed.kind == kind:
                if (price - seed.price) * _sign(kind) > 0:
                    state.seed = point
            elif self._reverses(seed, point):
                # The seed and this pivot are the first two points. The seed is final at
                # once: the point after it is of the other side.
                state.seed = None
                state.last = point
                return [self._finalise(seed, point, known_at, snap=False)]
            return []
        if last.kind == kind:
            if (price - last.price) * _sign(kind) > 0:
                state.last = Point(
                    kind,
                    at.number,
                    at.open_utc_ms,
                    price,
                    at.range_total,
                    last.shown_at_utc_ms,
                    last.moves + 1,
                )
            return []
        if not self._reverses(last, point):
            return []
        state.last = point
        return [self._finalise(last, point, known_at, snap=True)]

    def _reverses(self, reference: Point, candidate: Point) -> bool:
        """Far enough after ``reference`` in bars and in price:
        move >= atr_multiple * range_total / length, kept in whole numbers."""
        if candidate.number - reference.number < self.backstep:
            return False
        move = (candidate.price - reference.price) * _sign(candidate.kind)
        length = self.state.true_range.length
        return (
            move * length * self.atr_multiple.denominator
            >= self.atr_multiple.numerator * reference.range_total
        )

    def _finalise(self, point: Point, after: Point, known_at: int, *, snap: bool) -> FinalSwing:
        """``point`` can no longer move: ``after``, of the other side, was accepted."""
        state = self.state
        number, time_utc_ms, price = point.number, point.time_utc_ms, point.price
        if snap:
            # The true extreme of the leg: between the final swing before and ``after``.
            for seen in state.leg:
                if seen.number >= after.number:
                    break
                wick = seen.high if point.kind == "HIGH" else seen.low
                if (wick - price) * _sign(point.kind) > 0:
                    number, time_utc_ms, price = seen.number, seen.open_utc_ms, wick
        swing = Swing(point.kind, time_utc_ms, price, known_at)
        state.leg = [seen for seen in state.leg if seen.number > number]
        sign = _sign(point.kind)
        beyond = [
            (seen.high if point.kind == "HIGH" else seen.low, seen.open_utc_ms)
            for seen in state.leg
        ]
        furthest, furthest_at = max(beyond, key=lambda w: w[0] * sign, default=(price, 0))
        passed = (furthest - price) * sign > 0
        far = max(
            state.leg, key=lambda seen: -sign * (seen.low if sign > 0 else seen.high), default=None
        )
        found = FinalSwing(
            swing=swing,
            previous=state.final,
            first_shown_at_utc_ms=point.shown_at_utc_ms,
            moves=point.moves,
            bars_to_final=state.bars_seen - number,
            snapped=number != point.number,
            passed=furthest if passed else None,
            passed_at_utc_ms=furthest_at if passed else None,
            away=None
            if far is None
            else Swing(after.kind, far.open_utc_ms, far.low if sign > 0 else far.high, known_at),
        )
        state.final = swing
        return found
