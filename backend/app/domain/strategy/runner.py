"""What every runnable strategy looks like to the rest of the program.

The application layer feeds bars, stores events and saves state through this interface
only. It never imports a strategy's own module, so adding a strategy or a new version
means writing its package and listing it in ``registry`` and ``runners``; nothing that
runs, stores or displays strategies has to change.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from app.domain.strategy.events import Bar, StrategyEvent, SwingKind


@dataclass(frozen=True, slots=True)
class RunnerSettings:
    """What a session fixes for its strategy when it is created."""

    #: The strategy's timeframe. A two-timeframe strategy confirms on ``confirm_timeframe``;
    #: a one-timeframe strategy ignores it.
    anchor_timeframe: str
    confirm_timeframe: str
    start_utc_ms: int
    end_exclusive_utc_ms: int
    #: The strategy's options as chosen for the session (``StrategyDescriptor.options``),
    #: already validated and with defaults filled in.
    params: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class PendingSwing:
    """An extreme the strategy is following that is not a swing yet. It can still move
    or never be confirmed, so it is shown but never stored, and no rule may use it."""

    timeframe: str
    kind: SwingKind
    #: Open time of the bar that made it.
    time_utc_ms: int
    price: int


class StrategyRunner(Protocol):
    @property
    def feeds(self) -> tuple[str, ...]:
        """The timeframes whose closed bars the strategy reads. Bars that close at the
        same moment are given in this order."""
        ...

    def on_bar(self, timeframe: str, bar: Bar) -> list[StrategyEvent]:
        """Take one closed bar of one of ``feeds`` and report what it made known."""
        ...

    def warming_up(self) -> bool:
        """True while the strategy has not seen enough history to apply its rules."""
        ...

    def waiting_setups(self) -> list[dict[str, Any]]:
        """Setups waiting for confirmation, for display."""
        ...

    def pending_swings(self) -> list[PendingSwing]:
        """Unconfirmed extremes at this moment, for display."""
        ...

    def state_json(self) -> dict[str, Any]:
        """The whole memory of the strategy, to continue later from exactly here."""
        ...


#: Builds a runner for a session, fresh or continuing from a saved ``state_json``.
RunnerFactory = Callable[[RunnerSettings, dict[str, Any] | None], StrategyRunner]
