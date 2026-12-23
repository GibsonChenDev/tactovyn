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
then ``on_bar`` with that bar: a level and the close that breaks it may become known at
the same close (a fast reversal that went through the level before the swing behind it
was final).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from app.domain.strategy.events import Bar, Direction, Swing

BreakKind = Literal["BOS", "CHOCH"]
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


@dataclass(slots=True)
class BreakWatchState:
    #: None until the first break.
    trend: Trend | None = None
    high: Swing | None = None
    high_broken: bool = False
    low: Swing | None = None
    low_broken: bool = False

    def to_json(self) -> dict[str, Any]:
        return {
            "trend": self.trend,
            "high": self.high.as_dict() if self.high else None,
            "high_broken": self.high_broken,
            "low": self.low.as_dict() if self.low else None,
            "low_broken": self.low_broken,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> BreakWatchState:
        return cls(
            trend=data["trend"],
            high=Swing(**data["high"]) if data["high"] else None,
            high_broken=data["high_broken"],
            low=Swing(**data["low"]) if data["low"] else None,
            low_broken=data["low_broken"],
        )


class BreakWatch:
    def __init__(self, *, wicks: bool = False, state: BreakWatchState | None = None) -> None:
        self.wicks = wicks
        self.state = state or BreakWatchState()

    def on_swing(self, swing: Swing) -> None:
        """A newly known swing becomes the watched level of its side."""
        if swing.kind == "HIGH":
            self.state.high, self.state.high_broken = swing, False
        else:
            self.state.low, self.state.low_broken = swing, False

    def on_bar(self, bar: Bar) -> list[StructureBreak]:
        """The watched levels this bar broke. A rising bar is asked about the high first,
        a falling bar about the low first."""
        found: list[StructureBreak] = []
        for direction in ("LONG", "SHORT") if bar.close >= bar.open else ("SHORT", "LONG"):
            broken = self._up(bar) if direction == "LONG" else self._down(bar)
            if broken is not None:
                found.append(broken)
        return found

    def _up(self, bar: Bar) -> StructureBreak | None:
        state = self.state
        price = bar.high if self.wicks else bar.close
        if state.high is None or state.high_broken or price <= state.high.price:
            return None
        kind: BreakKind = "CHOCH" if state.trend == "DOWN" else "BOS"
        state.high_broken, state.trend = True, "UP"
        return StructureBreak(
            kind, "LONG", state.high, bar.open_utc_ms, bar.close_utc_ms, price, bar.close
        )

    def _down(self, bar: Bar) -> StructureBreak | None:
        state = self.state
        price = bar.low if self.wicks else bar.close
        if state.low is None or state.low_broken or price >= state.low.price:
            return None
        kind: BreakKind = "CHOCH" if state.trend == "UP" else "BOS"
        state.low_broken, state.trend = True, "DOWN"
        return StructureBreak(
            kind, "SHORT", state.low, bar.open_utc_ms, bar.close_utc_ms, price, bar.close
        )
