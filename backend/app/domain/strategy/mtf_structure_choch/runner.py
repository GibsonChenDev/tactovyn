"""MTF Structure CHoCH as a ``StrategyRunner``. The released rules in ``v0_1_0`` are used
as they are; this only gives them the common shape."""

from __future__ import annotations

from typing import Any

from app.domain.strategy.events import Bar, StrategyEvent
from app.domain.strategy.mtf_structure_choch import v0_1_0
from app.domain.strategy.runner import PendingSwing, RunnerSettings


class MtfStructureChochRunner:
    def __init__(self, settings: RunnerSettings, state: dict[str, Any] | None) -> None:
        self._anchor = settings.anchor_timeframe
        self._confirm = settings.confirm_timeframe
        self._strategy = v0_1_0.MtfStructureChoch(
            anchor_timeframe=settings.anchor_timeframe,
            confirm_timeframe=settings.confirm_timeframe,
            start_utc_ms=settings.start_utc_ms,
            end_exclusive_utc_ms=settings.end_exclusive_utc_ms,
            state=v0_1_0.State.from_json(state) if state is not None else None,
        )

    @property
    def feeds(self) -> tuple[str, ...]:
        # The anchor bar first when both close together (spec 03 §3.4).
        return (self._anchor, self._confirm)

    def on_bar(self, timeframe: str, bar: Bar) -> list[StrategyEvent]:
        if timeframe == self._anchor:
            return self._strategy.on_anchor_bar(bar)
        if timeframe == self._confirm:
            return self._strategy.on_confirm_bar(bar)
        raise ValueError(f"not a timeframe of this session: {timeframe}")

    def warming_up(self) -> bool:
        return self._strategy.warming_up()

    def waiting_setups(self) -> list[dict[str, Any]]:
        return self._strategy.waiting_setups()

    def pending_swings(self) -> list[PendingSwing]:
        return []  # a pivot is either confirmed or not there

    def state_json(self) -> dict[str, Any]:
        return self._strategy.state.to_json()
