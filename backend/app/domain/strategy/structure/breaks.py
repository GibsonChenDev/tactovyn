"""Break of structure (BOS) and change of character (CHoCH) from a trend state.

The rule is the state machine of "market-structure-engine" by Kaya Solomon
(https://github.com/kayasolomon/market-structure-engine, src/engine.ts, MIT licence),
which is also the widely used definition of the two terms:

* The latest swing high and the latest swing low are the levels watched.
* A bar that closes above the watched high is a bullish break; a bar that closes below
  the watched low is a bearish break. Only the close counts by default, strictly beyond
  the level; with ``wicks`` the bar's high or low is used instead.
* A break against the current trend is a change of character and turns the trend. A
  break with the trend, or the first break of all, is a break of structure.
* A level is broken at most once. The next break on that side needs a newer swing.

It is fed swings from any detector. Call ``on_swing`` for the swings a bar made known,
then ``on_bar`` with that bar: a level and the bar that breaks it may become known at
the same close.

One addition of ours, for detectors that report a swing some bars after it formed: price
may have gone through the level in between. With ``wicks``, ``on_swing`` takes the
furthest wick beyond the swing so far (``passed``), and the break is then reported on the
bar that made the swing known, the first moment it can be known. Without this the level
would wait for price to come back to it, and be reported many bars after it was passed.

A second addition, ``sweep_first``, is the client's own rule: the first break against the
trend is not believed.

* The first break against the trend is not reported when it happens, and the trend does
  not turn.
* When the trend goes on after that (a break of structure), it was a liquidity sweep, and
  the furthest wick of the move against the trend is the inducement (IDM): the high between
  the two lows of a down trend, or the low between the two highs of an up trend. ``swept``
  tells of both together, on the bar of that break of structure. Nothing is left open: with
  price beyond the other end again, that wick cannot change any more.
* The move is taken to have ended at the first swing of that side beyond the level, once
  the detector has one. Price going beyond that swing before the trend goes on is a change
  of character, and there was no sweep. Other, inner swings against the trend gone through
  in the meantime are not reported.
* A break of structure starts this over.

A third, ``past_extreme``, is the client's choice too: a break of structure goes beyond the
furthest swing of the trend (the HH of an up trend, the LL of a down trend), not just the
latest one. A lower high inside an up trend does not replace the high above it as the level
watched, and price going above that lower high says nothing. Once a level is broken, the
next swing beyond it takes its place; one from before the break that becomes final only
after it does not. When the trend turns, the latest swing of the old
trend's side is the level again, as the first one a move against the new trend meets.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from typing import Any, Literal, Protocol

from app.domain.strategy.events import Bar, Direction, Swing, SwingKind

BreakKind = Literal["BOS", "CHOCH", "LIQ_SWEEP"]
Trend = Literal["UP", "DOWN"]


@dataclass(frozen=True, slots=True)
class StructureBreak:
    kind: BreakKind
    #: LONG above a swing high, SHORT below a swing low.
    direction: Direction
    #: The swing that was closed through.
    level: Swing
    #: The bar that broke it.
    bar_open_utc_ms: int
    known_at_utc_ms: int
    #: The price that counted as beyond the level: the close, or the wick with ``wicks``.
    price: int
    close: int
    #: True when price went through the level before the swing was known, on an earlier
    #: bar than this one. ``price`` is then the furthest wick beyond it up to this bar.
    passed_before_known: bool = False


@dataclass(frozen=True, slots=True)
class LiquiditySweep:
    #: The first break against the trend, on the bar where it happened.
    crossing: StructureBreak
    #: The furthest wick of that move. The detector may not have it as a swing yet.
    inducement: Swing


class SeenWicks(Protocol):
    @property
    def open_utc_ms(self) -> int: ...
    @property
    def high(self) -> int: ...
    @property
    def low(self) -> int: ...


@dataclass(slots=True)
class OpenSweep:
    """A first break against the trend that is not known to be a sweep."""

    crossing: StructureBreak
    #: The furthest wick beyond the level so far. None only in a state saved by an older
    #: version whose bars are gone.
    furthest: Swing | None
    #: The swing it ended at, once final: the level whose break turns the trend.
    end: Swing | None = None

    def ends_at(self, swing: Swing) -> bool:
        """Whether a newly final swing settles where the move ended."""
        level = self.crossing.level
        if self.end is not None or swing.kind != level.kind:
            return False
        # Formed before the break and only now final: the end is still to come.
        return _beyond(swing, level) or swing.time_utc_ms >= self.crossing.bar_open_utc_ms

    def reach(self, bar: Bar) -> None:
        """Take in a bar of the move."""
        kind = self.crossing.level.kind
        wick = Swing(kind, bar.open_utc_ms, _wick(bar, kind), bar.close_utc_ms)
        if self.furthest is None or _beyond(wick, self.furthest):
            self.furthest = wick

    def swept(self, known_at_utc_ms: int) -> LiquiditySweep | None:
        if self.furthest is None:
            return None
        return LiquiditySweep(
            self.crossing, replace(self.furthest, confirmed_at_utc_ms=known_at_utc_ms)
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "crossing": asdict(self.crossing),
            "furthest": self.furthest.as_dict() if self.furthest else None,
            "end": self.end.as_dict() if self.end else None,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any], bars: Iterable[SeenWicks]) -> OpenSweep:
        crossing = data["crossing"]
        level = Swing(**crossing["level"])
        end = Swing(**data["end"]) if data["end"] else None
        furthest = Swing(**data["furthest"]) if data.get("furthest") else None
        if "furthest" not in data:
            # Saved before the furthest wick was kept: found again in the latest bars.
            went_on = data.get("went_on_utc_ms")
            wicks = [
                Swing(level.kind, bar.open_utc_ms, _wick(bar, level.kind), bar.open_utc_ms)
                for bar in bars
                if level.time_utc_ms < bar.open_utc_ms
                and (went_on is None or bar.open_utc_ms < went_on)
            ]
            for wick in [end, *wicks] if end else wicks:
                if _beyond(wick, furthest or level):
                    furthest = wick
        return cls(StructureBreak(**{**crossing, "level": level}), furthest, end)


@dataclass(slots=True)
class BreakWatchState:
    #: None until the first break.
    trend: Trend | None = None
    high: Swing | None = None
    high_broken: bool = False
    low: Swing | None = None
    low_broken: bool = False
    #: With ``sweep_first`` only. The first break against the trend, until the trend goes
    #: on or turns.
    against: OpenSweep | None = None
    #: Only in a state saved by an older version: the trend has gone on after this one, and
    #: it has not been told of. The next bar tells of it.
    untold: OpenSweep | None = None
    #: With ``past_extreme`` only: the latest swing on the trend's side, when it did not
    #: reach the watched level and so did not replace it.
    inner: Swing | None = None
    inner_broken: bool = False

    def to_json(self) -> dict[str, Any]:
        return {
            "trend": self.trend,
            "high": self.high.as_dict() if self.high else None,
            "high_broken": self.high_broken,
            "low": self.low.as_dict() if self.low else None,
            "low_broken": self.low_broken,
            "against": self.against.to_json() if self.against else None,
            "inner": self.inner.as_dict() if self.inner else None,
            "inner_broken": self.inner_broken,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any], bars: Iterable[SeenWicks] = ()) -> BreakWatchState:
        """``bars``: the latest bars, to complete a state saved by an older version with."""
        seen = list(bars)
        against, untold = data.get("against"), data.get("unfinished")
        return cls(
            trend=data["trend"],
            high=Swing(**data["high"]) if data["high"] else None,
            high_broken=data["high_broken"],
            low=Swing(**data["low"]) if data["low"] else None,
            low_broken=data["low_broken"],
            against=OpenSweep.from_json(against, seen) if against else None,
            untold=OpenSweep.from_json(untold, seen) if untold else None,
            inner=Swing(**data["inner"]) if data.get("inner") else None,
            inner_broken=data.get("inner_broken", False),
        )


def _beyond(swing: Swing, level: Swing) -> bool:
    return swing.price > level.price if level.kind == "HIGH" else swing.price < level.price


def _wick(bar: SeenWicks, kind: SwingKind) -> int:
    return bar.high if kind == "HIGH" else bar.low


class BreakWatch:
    def __init__(
        self,
        *,
        wicks: bool = False,
        sweep_first: bool = False,
        past_extreme: bool = False,
        state: BreakWatchState | None = None,
    ) -> None:
        self.wicks = wicks
        self.sweep_first = sweep_first
        self.past_extreme = past_extreme
        self.state = state or BreakWatchState()
        # Between ``on_swing`` and the ``on_bar`` of the same bar only: not saved.
        self._passed: dict[str, tuple[int, int | None]] = {}
        self._swept: list[LiquiditySweep] = []

    def on_swing(
        self, swing: Swing, passed: int | None = None, passed_at: int | None = None
    ) -> None:
        """A newly known swing becomes the watched level of its side, except one that
        ``past_extreme`` keeps from replacing a level further out. ``passed`` is the
        furthest wick beyond it since it formed, if any, and ``passed_at`` the open time of
        the bar with that wick; it counts only with ``wicks``."""
        state = self.state
        if self._is_inner(swing):
            state.inner, state.inner_broken = swing, passed is not None and self.wicks
            return
        if self._with_trend(swing.kind):
            state.inner, state.inner_broken = None, False
        if swing.kind == "HIGH":
            state.high, state.high_broken = swing, False
        else:
            state.low, state.low_broken = swing, False
        self._passed.pop(swing.kind, None)
        if passed is not None and self.wicks:
            self._passed[swing.kind] = passed, passed_at
        if state.against and state.against.ends_at(swing):
            state.against.end = swing

    def _with_trend(self, kind: SwingKind) -> bool:
        return self.state.trend == ("UP" if kind == "HIGH" else "DOWN")

    def _is_inner(self, swing: Swing) -> bool:
        """Whether the swing leaves a level further out on the trend's side in place."""
        state = self.state
        if not self.past_extreme or not self._with_trend(swing.kind):
            return False
        up = swing.kind == "HIGH"
        level = state.high if up else state.low
        return level is not None and not _beyond(swing, level)

    def waits_for(self, kind: SwingKind, bar: Bar) -> bool:
        """Whether a first break against the trend is open and has not ended at a swing yet,
        and a point of this kind is where that move began: price beyond the point says that
        the trend has gone on. Not when the bar breaks the watched level of that side
        anyway, which says the same. With ``past_extreme`` an unbroken level of that side is
        further out than the point, and only the level counts."""
        state = self.state
        if state.against is None or state.against.end is not None:
            return False
        up = state.trend == "UP"
        if self.past_extreme:
            level, used = (state.high, state.high_broken) if up else (state.low, state.low_broken)
            if level is not None and not used:
                return False
        return kind == ("HIGH" if up else "LOW") and not self._goes_on(bar, up)

    def swept(self) -> list[LiquiditySweep]:
        """The liquidity sweeps that became known with the bar just given to ``on_bar``."""
        found, self._swept = self._swept, []
        return found

    def _report(self, sweep: LiquiditySweep | None) -> None:
        if sweep is not None:
            self._swept.append(sweep)

    def on_bar(self, bar: Bar) -> list[StructureBreak]:
        """The watched levels this bar broke. A rising bar is asked about the high first,
        a falling bar about the low first."""
        state = self.state
        if state.untold is not None:
            self._report(state.untold.swept(bar.close_utc_ms))
            state.untold = None
        open_before = state.against
        if open_before is not None and self._still_against(bar):
            open_before.reach(bar)
        found: list[StructureBreak] = []
        for sign in (1, -1) if bar.close >= bar.open else (-1, 1):
            broken = self._break(bar, sign)
            if broken is not None:
                found.append(broken)
        self._passed.clear()
        return found

    def _break(self, bar: Bar, sign: int) -> StructureBreak | None:
        """``sign`` 1: above a high; -1: below a low."""
        state = self.state
        up = sign == 1
        level = state.high if up else state.low
        if level is None:
            return None
        used = state.high_broken if up else state.low_broken
        reached = (bar.high if up else bar.low) if self.wicks else bar.close
        if state.inner is not None and self._with_trend(level.kind):
            state.inner_broken |= (reached - state.inner.price) * sign > 0
        price, earlier = reached, False
        if (reached - level.price) * sign <= 0 and level.kind in self._passed:
            price, earlier = self._passed[level.kind][0], True
        through = not used and (price - level.price) * sign > 0
        trend: Trend = "UP" if up else "DOWN"
        kind: BreakKind = "BOS" if state.trend in (None, trend) else "CHOCH"
        against = state.against
        if kind == "CHOCH" and against is not None and against.end != level:
            # An inner swing, or one from before the first break: gone through without a word.
            if through:
                self._use_up(up)
            if against.end is None:
                return None
            level, price, earlier = against.end, reached, False
            through = (price - level.price) * sign > 0
        if not through:
            return None
        self._use_up(up)
        broken = StructureBreak(
            kind,
            "LONG" if up else "SHORT",
            level,
            bar.open_utc_ms,
            bar.close_utc_ms,
            price,
            bar.close,
            earlier,
        )
        if kind == "CHOCH" and self.sweep_first and against is None:
            # A level only now known may have been passed before, and further than now.
            furthest, at = self._passed.get(level.kind, (price, None))
            state.against = OpenSweep(
                replace(broken, kind="LIQ_SWEEP"),
                Swing(level.kind, at or bar.open_utc_ms, furthest, bar.close_utc_ms),
            )
            return None
        if kind == "BOS" and against is not None:
            self._report(against.swept(bar.close_utc_ms))
        if kind == "CHOCH" and state.inner is not None:
            # The old trend's side is now the one against the trend: its latest swing counts.
            if up:
                state.low, state.low_broken = state.inner, state.inner_broken
            else:
                state.high, state.high_broken = state.inner, state.inner_broken
        if self.past_extreme:
            # What was broken is what the next swing of this side has to be beyond.
            if up:
                state.high = level
            else:
                state.low = level
        state.inner, state.inner_broken = None, False
        state.trend, state.against = trend, None
        return broken

    def _still_against(self, bar: Bar) -> bool:
        """Whether the bar's wick against the trend belongs to the move against it. Not when
        the bar takes the trend on and only then turned back: a falling bar is taken to have
        made its high first, a rising one its low."""
        up = self.state.trend == "UP"
        return not self._goes_on(bar, up) or (bar.close >= bar.open) == up

    def _goes_on(self, bar: Bar, up: bool) -> bool:
        """Whether the bar's wick breaks the watched level with the trend."""
        state = self.state
        level, used = (state.high, state.high_broken) if up else (state.low, state.low_broken)
        if level is None or used:
            return False
        return bar.high > level.price if up else bar.low < level.price

    def _use_up(self, up: bool) -> None:
        if up:
            self.state.high_broken = True
        else:
            self.state.low_broken = True
