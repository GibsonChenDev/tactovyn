"""SMC_v1 v0.1.0 — PROVISIONAL. The structure of one timeframe, built from
open-source rules rather than rules of our own:

* ``structure.zigzag``: swing highs and lows from the ZigZag Core pivot engine (depth 5,
  spacing 3, reversal of 1.5 average true ranges). Only final swings are reported.
* ``structure.labels``: HH / LH / HL / LL against the previous swing of the same kind.
* ``structure.breaks``: a bar whose wick goes through the latest swing high or low is a
  break. With the trend it is a break of structure (BOS). The first one against the trend
  is not shown when it happens and turns nothing. If the trend then goes on (a BOS), it
  was a liquidity sweep, and the swing it ended at is the inducement, named IDM H or IDM L
  in place of its HH or LL; both appear together. Going beyond that swing instead is the
  change of character (CHoCH). The sweep rule and counting wicks are the client's
  choices. A swing is final some bars after it formed; when a wick went through it in
  between, the break is reported on the bar that made the swing final.

The same rules run separately on several timeframes at once (``ALSO_SHOWN`` and the
session's own), each fed only its own closed bars, so a chart of any of them shows that
timeframe's own structure. The timeframes do not see each other.

This version describes structure only. It gives no signal and places no order.

The strategy only ever receives closed bars, oldest first. It cannot look ahead.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Final

from app.domain.strategy.events import Bar, StrategyEvent
from app.domain.strategy.runner import PendingSwing, RunnerSettings
from app.domain.strategy.structure.breaks import (
    BreakWatch,
    BreakWatchState,
    LiquiditySweep,
    StructureBreak,
)
from app.domain.strategy.structure.labels import LabelledSwing, SwingLabeler, SwingLabelerState
from app.domain.strategy.structure.true_range import TrueRangeWindow
from app.domain.strategy.structure.zigzag import (
    DEFAULT_ATR_MULTIPLE,
    DEFAULT_BACKSTEP,
    DEFAULT_DEPTH,
    DEFAULT_RANGE_LENGTH,
    FinalSwing,
    ZigZagDetector,
    ZigZagState,
)

STRATEGY_ID: Final = "smc_v1"
VERSION: Final = "0.1.0"

DEPTH: Final = DEFAULT_DEPTH
BACKSTEP: Final = DEFAULT_BACKSTEP
ATR_MULTIPLE: Final = DEFAULT_ATR_MULTIPLE
RANGE_LENGTH: Final = DEFAULT_RANGE_LENGTH
#: Closed bars read before the start, so that the structure at the start does not depend
#: on where the history began.
WARMUP_BARS: Final = 500
#: A wick beyond the level breaks it; the bar need not close there.
BREAK_BY_WICK: Final = True
#: The first break against the trend does not turn it, only one beyond the swing that move
#: ended at. When the trend goes on instead, it was a liquidity sweep (the client's rule).
SWEEP_FIRST: Final = True
#: Timeframes whose structure is always worked out, besides the session's own.
ALSO_SHOWN: Final = ("5m", "15m", "1H", "4H")
#: History before the start that a backtest on a small timeframe still reads, so that the
#: larger ones above have structure from the first screen: 100 bars of 4H. On real data a
#: run started later agreed with a longer one after at most about 110 bars, usually 50.
WARMUP_HOURS_AT_LEAST: Final = 400
_MINUTES: Final = {"m": 1, "H": 60, "D": 1440, "W": 10080}


def _minutes(timeframe: str) -> int:
    return int(timeframe[:-1]) * _MINUTES[timeframe[-1]]


@dataclass(slots=True)
class State:
    zigzag: ZigZagState = field(default_factory=lambda: ZigZagState(TrueRangeWindow(RANGE_LENGTH)))
    labels: SwingLabelerState = field(default_factory=SwingLabelerState)
    breaks: BreakWatchState = field(default_factory=BreakWatchState)

    def to_json(self) -> dict[str, Any]:
        return {
            "zigzag": self.zigzag.to_json(),
            "labels": self.labels.to_json(),
            "breaks": self.breaks.to_json(),
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> State:
        return cls(
            zigzag=ZigZagState.from_json(data["zigzag"]),
            labels=SwingLabelerState.from_json(data["labels"]),
            breaks=BreakWatchState.from_json(data["breaks"]),
        )


class _Frame:
    """The structure of one timeframe. Feed its closed bars in order."""

    def __init__(self, *, timeframe: str, start_utc_ms: int, state: State | None = None) -> None:
        self.timeframe = timeframe
        self.start_utc_ms = start_utc_ms
        self.state = state or State()
        self._zigzag = ZigZagDetector(
            depth=DEPTH,
            backstep=BACKSTEP,
            atr_multiple=ATR_MULTIPLE,
            range_length=RANGE_LENGTH,
            state=self.state.zigzag,
        )
        self._labels = SwingLabeler(self.state.labels)
        self._breaks = BreakWatch(
            wicks=BREAK_BY_WICK, sweep_first=SWEEP_FIRST, state=self.state.breaks
        )

    def on_bar(self, bar: Bar) -> list[StrategyEvent]:
        events: list[StrategyEvent] = []
        # Swings first: a swing and the bar that breaks it can become known together.
        for found in self._zigzag.add(bar):
            labelled = self._labels.add(found.swing)
            self._breaks.on_swing(found.swing, found.passed)
            events.append(self._swing_event(found, labelled))
        events.extend(self._break_event(found) for found in self._breaks.on_bar(bar))
        events.extend(self._sweep_event(found, bar) for found in self._breaks.swept())
        return events

    def warming_up(self) -> bool:
        return self.state.zigzag.final is None

    def pending_swings(self) -> list[PendingSwing]:
        pending = self._zigzag.pending()
        if pending is None:
            return []
        return [PendingSwing(self.timeframe, pending.kind, pending.time_utc_ms, pending.price)]

    # ------------------------------------------------------------------ helpers

    def _swing_event(self, found: FinalSwing, labelled: LabelledSwing) -> StrategyEvent:
        swing = found.swing
        swings = {"swing": swing.as_dict()}
        if found.previous is not None:
            swings["previous"] = found.previous.as_dict()
        if labelled.compared_to is not None:
            swings["compared_to"] = labelled.compared_to.as_dict()
        return StrategyEvent(
            event_id=f"SW-{self.timeframe}-{swing.kind[0]}-{swing.time_utc_ms}",
            type="SWING_CONFIRMED",
            timeframe=self.timeframe,
            event_time_utc_ms=swing.time_utc_ms,
            detected_at_utc_ms=swing.confirmed_at_utc_ms,
            reason_code="ZIGZAG_HIGH_FINAL" if swing.kind == "HIGH" else "ZIGZAG_LOW_FINAL",
            referenced_swings=swings,
            price_levels={"level": swing.price},
            details={
                "warmup": swing.confirmed_at_utc_ms <= self.start_utc_ms,
                "label": labelled.label,
                "first_shown_at_utc_ms": found.first_shown_at_utc_ms,
                "moves": found.moves,
                "bars_to_final": found.bars_to_final,
                "snapped": found.snapped,
            },
        )

    def _break_event(self, found: StructureBreak) -> StrategyEvent:
        level = found.level
        prefix = {"CHOCH": "CH", "BOS": "BS", "LIQ_SWEEP": "LS"}[found.kind]
        return StrategyEvent(
            event_id=f"{prefix}-{self.timeframe}-{level.kind[0]}-{level.time_utc_ms}",
            type="STRUCTURE_BREAK",
            timeframe=self.timeframe,
            event_time_utc_ms=found.bar_open_utc_ms,
            detected_at_utc_ms=found.known_at_utc_ms,
            direction=found.direction,
            reason_code="WENT_ABOVE_SWING_HIGH"
            if found.direction == "LONG"
            else "WENT_BELOW_SWING_LOW",
            referenced_swings={"level": level.as_dict()},
            price_levels={"level": level.price, "break": found.price, "close": found.close},
            details={
                "warmup": found.known_at_utc_ms <= self.start_utc_ms,
                "kind": found.kind,
                "by": "WICK" if BREAK_BY_WICK else "CLOSE",
                "passed_before_final": found.passed_before_known,
            },
        )

    def _sweep_event(self, found: LiquiditySweep, bar: Bar) -> StrategyEvent:
        """Known only now, though the level was gone through on an earlier bar. The swing it
        ended at was reported before and is not reported again: this carries its new name."""
        event = self._break_event(found.crossing)
        return replace(
            event,
            detected_at_utc_ms=bar.close_utc_ms,
            referenced_swings={
                **event.referenced_swings,
                "inducement": found.inducement.as_dict(),
            },
            details={
                **event.details,
                "warmup": bar.close_utc_ms <= self.start_utc_ms,
                "broke_at_utc_ms": found.crossing.known_at_utc_ms,
                "inducement": f"IDM {found.inducement.kind[0]}",
            },
        )


class SmcV1Structure:
    """Feed closed bars of each of ``feeds`` in order."""

    def __init__(
        self,
        *,
        timeframe: str,
        start_utc_ms: int,
        state: dict[str, State] | None = None,
    ) -> None:
        self.timeframe = timeframe
        self.start_utc_ms = start_utc_ms
        # The session's own first, then the others from small to large.
        names = [timeframe, *sorted(set(ALSO_SHOWN) - {timeframe}, key=_minutes)]
        saved = state or {}
        if state is not None:
            # A session continues with the timeframes it was saved with.
            names = [name for name in names if name in saved]
        self._frames = {
            name: _Frame(timeframe=name, start_utc_ms=start_utc_ms, state=saved.get(name))
            for name in names
        }

    @classmethod
    def create(cls, settings: RunnerSettings, state: dict[str, Any] | None) -> SmcV1Structure:
        return cls(
            timeframe=settings.anchor_timeframe,
            start_utc_ms=settings.start_utc_ms,
            state=_saved(settings.anchor_timeframe, state),
        )

    @property
    def state(self) -> State:
        """The state of the session's own timeframe."""
        return self._frames[self.timeframe].state

    # ------------------------------------------------------------------- runner

    @property
    def feeds(self) -> tuple[str, ...]:
        return tuple(self._frames)

    def on_bar(self, timeframe: str, bar: Bar) -> list[StrategyEvent]:
        frame = self._frames.get(timeframe)
        if frame is None:
            raise ValueError(f"not a timeframe of this session: {timeframe}")
        return frame.on_bar(bar)

    def warming_up(self) -> bool:
        """True until the first swing of the session's own timeframe is final: before
        that there is no structure."""
        return self._frames[self.timeframe].warming_up()

    def waiting_setups(self) -> list[dict[str, Any]]:
        return []  # this version has no setups

    def pending_swings(self) -> list[PendingSwing]:
        return [swing for frame in self._frames.values() for swing in frame.pending_swings()]

    def state_json(self) -> dict[str, Any]:
        return {"frames": {name: frame.state.to_json() for name, frame in self._frames.items()}}


def _saved(timeframe: str, state: dict[str, Any] | None) -> dict[str, State] | None:
    if state is None:
        return None
    if "frames" not in state:
        # Saved when only the session's own timeframe was worked out. It stays so: the
        # others would start in the middle of the session, with a different structure.
        return {timeframe: State.from_json(state)}
    return {name: State.from_json(frame) for name, frame in state["frames"].items()}
