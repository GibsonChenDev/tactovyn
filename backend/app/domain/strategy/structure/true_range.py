"""The sum of the last N true ranges, in integer points.

It is the average true range without the division: ``ATR = total / length``. Keeping the
sum lets every comparison against it stay in whole numbers, and because it only looks at
the last N bars it gives the same value wherever the history started. (The usual smoothed
ATR remembers every bar it has ever seen, so its value depends on the starting point.)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.domain.strategy.events import Bar


@dataclass(slots=True)
class TrueRangeWindow:
    length: int
    #: The last ``length`` true ranges, oldest first.
    ranges: list[int] = field(default_factory=list)
    previous_close: int | None = None

    def add(self, bar: Bar) -> None:
        true_range = bar.high - bar.low
        if self.previous_close is not None:
            true_range = max(
                true_range, abs(bar.high - self.previous_close), abs(bar.low - self.previous_close)
            )
        self.ranges.append(true_range)
        if len(self.ranges) > self.length:
            del self.ranges[0]
        self.previous_close = bar.close

    @property
    def ready(self) -> bool:
        return len(self.ranges) == self.length

    @property
    def total(self) -> int:
        """Sum of the window. Meaningful only when ``ready``."""
        return sum(self.ranges)

    def to_json(self) -> dict[str, Any]:
        return {
            "length": self.length,
            "ranges": list(self.ranges),
            "previous_close": self.previous_close,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> TrueRangeWindow:
        return cls(
            length=data["length"],
            ranges=list(data["ranges"]),
            previous_close=data["previous_close"],
        )
