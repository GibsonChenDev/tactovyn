"""What a strategy reports. Events are facts about market structure, never chart objects
and never orders (spec 03 §2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Direction = Literal["LONG", "SHORT"]
SwingKind = Literal["HIGH", "LOW"]
EventType = Literal[
    "SWING_CONFIRMED",
    "ANCHOR_SETUP",
    "ANCHOR_OTHER_LEVEL_BREAK",
    "CHOCH_CONFIRMED",
    "SIGNAL_READY",
    "SETUP_EXPIRED",
    "SETUP_SUPERSEDED",
    # A close through a level of the structure itself, outside any setup. What kind of
    # break it is (e.g. a change of character) is in ``details["kind"]``.
    "STRUCTURE_BREAK",
    # A price zone the strategy marks, from the bar that made it known, and the end of it.
    # The second names the same zone in full, so it can be read without the first.
    "ORDER_BLOCK",
    "ORDER_BLOCK_ENDED",
]


@dataclass(frozen=True, slots=True)
class Bar:
    """A closed bar. Prices are integer points."""

    open_utc_ms: int
    close_utc_ms: int
    open: int
    high: int
    low: int
    close: int


@dataclass(frozen=True, slots=True)
class Swing:
    kind: SwingKind
    #: Open time of the pivot bar.
    time_utc_ms: int
    price: int
    #: Close time of the bar that confirmed it. Nothing may use the swing before this.
    confirmed_at_utc_ms: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "time_utc_ms": self.time_utc_ms,
            "price": self.price,
            "confirmed_at_utc_ms": self.confirmed_at_utc_ms,
        }


@dataclass(frozen=True, slots=True)
class StrategyEvent:
    event_id: str
    type: EventType
    timeframe: str
    #: When the thing happened in the market (a pivot bar's time may be earlier than
    #: the moment it could be known).
    event_time_utc_ms: int
    #: When it became known. It may be shown or acted on only from this moment.
    detected_at_utc_ms: int
    setup_id: str | None = None
    direction: Direction | None = None
    reason_code: str = ""
    #: Named swings the event refers to, e.g. {"L1": {...}, "L2": {...}, "H": {...}}.
    referenced_swings: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Named prices in points, e.g. {"level": 109700, "sl_reference": 109400}.
    price_levels: dict[str, int] = field(default_factory=dict)
    details: dict[str, Any] = field(default_factory=dict)
