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

* The first break against the trend is not reported when it happens. The trend does not
  turn, and the move ends at the first swing of that side beyond the level.
* When the trend goes on after that (a break of structure), it was a liquidity sweep, and
  the swing it ended at was the inducement (IDM): the high between the two lows of a down
  trend, or the low between the two highs of an up trend. ``swept`` tells of both together,
  as soon as the trend has gone on and the swing is final.
* Price going beyond that swing instead is a change of character, and there was no sweep.
  Other, inner swings against the trend gone through in the meantime are not reported.
* A break of structure starts this over.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Any, Literal

from app.domain.strategy.events import Bar, Direction, Swing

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
    #: The swing it ended at.
    inducement: Swing


@dataclass(slots=True)
class OpenSweep:
    """A first break against the trend that is not known to be a sweep, or not yet with its
    inducement."""

    crossing: StructureBreak
    #: The swing it ended at, once final: the level whose break turns the trend.
    end: Swing | None = None
    #: The bar on which the trend went on. The end is still to become final then.
    went_on_utc_ms: int | None = None

    def ends_at(self, swing: Swing) -> bool:
        """Whether a newly final swing settles where the move ended."""
        level = self.crossing.level
        if self.end is not None or swing.kind != level.kind:
            return False
        # Formed before the break and only now final: the end is still to come.
        return _beyond(swing, level) or swing.time_utc_ms >= self.crossing.bar_open_utc_ms

    def swept(self, end: Swing) -> LiquiditySweep | None:
        """The sweep, unless the detector kept no swing at the move's own extreme before the
        trend went on. There is then no inducement to show it with."""
        late = self.went_on_utc_ms is not None and end.time_utc_ms > self.went_on_utc_ms
        if late or not _beyond(end, self.crossing.level):
            return None
        return LiquiditySweep(self.crossing, end)

    def to_json(self) -> dict[str, Any]:
        return {
            "crossing": asdict(self.crossing),
            "end": self.end.as_dict() if self.end else None,
            "went_on_utc_ms": self.went_on_utc_ms,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> OpenSweep:
        crossing = data["crossing"]
        return cls(
            crossing=StructureBreak(**{**crossing, "level": Swing(**crossing["level"])}),
            end=Swing(**data["end"]) if data["end"] else None,
            went_on_utc_ms=data["went_on_utc_ms"],
        )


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
    #: One after which the trend went on before the swing it ended at was final.
    unfinished: OpenSweep | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "trend": self.trend,
            "high": self.high.as_dict() if self.high else None,
            "high_broken": self.high_broken,
            "low": self.low.as_dict() if self.low else None,
            "low_broken": self.low_broken,
            "against": self.against.to_json() if self.against else None,
            "unfinished": self.unfinished.to_json() if self.unfinished else None,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> BreakWatchState:
        return cls(
            trend=data["trend"],
            high=Swing(**data["high"]) if data["high"] else None,
            high_broken=data["high_broken"],
            low=Swing(**data["low"]) if data["low"] else None,
            low_broken=data["low_broken"],
            # Absent in states saved before sweeps existed.
            against=OpenSweep.from_json(data["against"]) if data.get("against") else None,
            unfinished=OpenSweep.from_json(data["unfinished"]) if data.get("unfinished") else None,
        )


def _beyond(swing: Swing, level: Swing) -> bool:
    return swing.price > level.price if level.kind == "HIGH" else swing.price < level.price


class BreakWatch:
    def __init__(
        self,
        *,
        wicks: bool = False,
        sweep_first: bool = False,
        state: BreakWatchState | None = None,
    ) -> None:
        self.wicks = wicks
        self.sweep_first = sweep_first
        self.state = state or BreakWatchState()
        # Between ``on_swing`` and the ``on_bar`` of the same bar only: not saved.
        self._passed: dict[str, int] = {}
        self._swept: list[LiquiditySweep] = []

    def on_swing(self, swing: Swing, passed: int | None = None) -> None:
        """A newly known swing becomes the watched level of its side. ``passed`` is the
        furthest wick beyond it since it formed, if any; it counts only with ``wicks``."""
        state = self.state
        if swing.kind == "HIGH":
            state.high, state.high_broken = swing, False
        else:
            state.low, state.low_broken = swing, False
        self._passed.pop(swing.kind, None)
        if passed is not None and self.wicks:
            self._passed[swing.kind] = passed
        if state.unfinished and state.unfinished.ends_at(swing):
            self._report(state.unfinished.swept(swing))
            state.unfinished = None
        if state.against and state.against.ends_at(swing):
            state.against.end = swing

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
        price, earlier = reached, False
        if (reached - level.price) * sign <= 0 and level.kind in self._passed:
            price, earlier = self._passed[level.kind], True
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
            state.against = OpenSweep(replace(broken, kind="LIQ_SWEEP"))
            return None
        if kind == "BOS" and against is not None:
            if against.end is not None:
                self._report(against.swept(against.end))
            else:
                against.went_on_utc_ms = bar.open_utc_ms
                state.unfinished = against
        state.trend, state.against = trend, None
        return broken

    def _use_up(self, up: bool) -> None:
        if up:
            self.state.high_broken = True
        else:
            self.state.low_broken = True
