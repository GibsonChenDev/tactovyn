"""HH / LH / HL / LL: each swing named by how it stands against the swing of the same
kind before it.

* A high above the previous high is a higher high (HH); any other high is a lower high (LH).
* A low below the previous low is a lower low (LL); any other low is a higher low (HL).

So a swing that only equals the previous one did not exceed it and takes the "inside"
name (LH or HL). The first high and the first low have nothing to be compared with and
get no label.

The labeller only compares; which points are swings is decided elsewhere (``zigzag``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from app.domain.strategy.events import Swing

StructureLabel = Literal["HH", "LH", "HL", "LL"]


@dataclass(frozen=True, slots=True)
class LabelledSwing:
    swing: Swing
    #: None for the first swing of its kind.
    label: StructureLabel | None
    #: The swing of the same kind it was compared with.
    compared_to: Swing | None


@dataclass(slots=True)
class SwingLabelerState:
    last_high: Swing | None = None
    last_low: Swing | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "last_high": self.last_high.as_dict() if self.last_high else None,
            "last_low": self.last_low.as_dict() if self.last_low else None,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> SwingLabelerState:
        return cls(
            last_high=Swing(**data["last_high"]) if data["last_high"] else None,
            last_low=Swing(**data["last_low"]) if data["last_low"] else None,
        )


class SwingLabeler:
    """Give it confirmed swings in the order they were confirmed."""

    def __init__(self, state: SwingLabelerState | None = None) -> None:
        self.state = state or SwingLabelerState()

    def latest(self, before_utc_ms: int) -> Swing | None:
        """The latest swing before a time, of either kind, among the last one of each."""
        last = (self.state.last_high, self.state.last_low)
        swings = [swing for swing in last if swing and swing.time_utc_ms < before_utc_ms]
        return max(swings, key=lambda swing: swing.time_utc_ms, default=None)

    def add(self, swing: Swing) -> LabelledSwing:
        state = self.state
        label: StructureLabel | None = None
        if swing.kind == "HIGH":
            previous = state.last_high
            if previous is not None:
                label = "HH" if swing.price > previous.price else "LH"
            state.last_high = swing
        else:
            previous = state.last_low
            if previous is not None:
                label = "LL" if swing.price < previous.price else "HL"
            state.last_low = swing
        return LabelledSwing(swing, label, previous)
