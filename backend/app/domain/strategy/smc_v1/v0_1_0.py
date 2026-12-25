"""SMC_v1 v0.1.0 — PROVISIONAL. The structure of one timeframe, built from
open-source rules rather than rules of our own:

* ``structure.zigzag``: swing highs and lows from the ZigZag Core pivot engine, told apart by
  the size of the move between them (1.5 average true ranges) and not by a number of bars
  (the client's rule). Only final swings are reported.
* Only the outer ones are used and reported: in an up trend its HH and the low of the
  pullback from it. Swings between the two are left out until price goes beyond one of them
  (the client's rule, in ``structure.breaks``).
* ``structure.labels``: HH / LH / HL / LL against the reported swing of the same kind before.
  Between a CHoCH down and the first BOS down after it, highs are named against the HH that
  the CHoCH ended instead (mirrored: lows against the LL). A low of an up trend is named against
  the lowest point between its last two BOS: HL until price goes below that, then LL.
* ``structure.breaks``: a bar whose wick goes through the latest swing high or low is a
  break. With the trend it can be a break of structure (BOS). The first one against the trend
  is not shown when it happens and turns nothing. If the trend then goes on (a BOS), it
  was a liquidity sweep, and the furthest wick of that move is the inducement, named IDM H
  or IDM L in place of its HH or LL; both appear on the bar of that BOS. Going beyond the
  swing that move ended at instead is the change of character (CHoCH). Only going below the
  lowest point between the last two BOS of an up trend is a break against it (mirrored: above the
  highest), so a low of the pullback alone never leads to a sweep, an IDM L or a CHoCH. In a
  trend that has an IDM L (IDM H), the end of that move also has to be a low below its latest one
  (a high above it), however far back that is.
  These rules and counting wicks are the client's choices. A swing is final some bars after it
  formed; when a wick went through it in between, the break is reported on the bar that made the
  swing final. An exception: after a first break against the trend, a wick beyond the point where
  that move began makes the point final at once, so the BOS is not late. (Only of use when
  ``DEPTH`` is more than 1: with 1, the detector has already accepted the point.)
* A bar that closes beyond the HH is a BOS at once. When only its wick is beyond, the bars after
  it say what it was (the client's rule): a BOS once one closes above the HH or goes above the
  wick, an INVALID BOS when a falling one closes back below the HH first. Nothing else changes
  with an invalid one: no Liq Sweep, IDM or order block. Mirrored below the LL.
* With a CHoCH, the furthest wick of the bounce before it is named NEW TREND (the client's
  rule). Until the new trend has its first BOS, that is the level against it. If price never
  went beyond it, that BOS names the furthest pullback before it as LH or HL.
* Until that first BOS there is no second CHoCH (the client's rule). Only a wick beyond the HH
  that the CHoCH ended takes the turn back. The up trend has gone on then: a BOS at that HH,
  and a liquidity sweep of the HL that was broken first, with IDM L at the low between.
* A move that goes beyond the point where a trend with a BOS of its own began is a CHoCH at once,
  without a second break: the whole of it has been taken back.
* ``structure.order_block``: with every inducement, the half of the pullback's last wave next
  to it (Fibonacci 0 % to 50 %) is the order block. Once a bar closed inside it, it ends
  at the next close outside it; if none does, when a new inducement is named (the client's).

The rules need the bars of one timeframe only and mean the same on every one, so a chart
of any timeframe can show that timeframe's own structure: a session runs its strategy on
its own timeframe, and the application runs it again on another when a chart asks.

This version describes structure only. It gives no signal and places no order.

The strategy only ever receives closed bars, oldest first. It cannot look ahead.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Final

from app.domain.strategy.events import Bar, StrategyEvent, Swing
from app.domain.strategy.runner import PendingSwing, RunnerSettings
from app.domain.strategy.structure.breaks import (
    BreakWatch,
    BreakWatchState,
    LevelPoint,
    LiquiditySweep,
    StructureBreak,
)
from app.domain.strategy.structure.labels import LabelledSwing, SwingLabeler, SwingLabelerState
from app.domain.strategy.structure.order_block import (
    EndedBlock,
    OrderBlock,
    OrderBlockState,
    OrderBlockWatch,
)
from app.domain.strategy.structure.true_range import TrueRangeWindow
from app.domain.strategy.structure.zigzag import (
    DEFAULT_ATR_MULTIPLE,
    DEFAULT_RANGE_LENGTH,
    FinalSwing,
    ZigZagDetector,
    ZigZagState,
)

STRATEGY_ID: Final = "smc_v1"
VERSION: Final = "0.1.0"

#: Swings are not told apart by counting bars (the client's rule), but by how far price moves
#: between them. So a high only has to stand out from the bar on each side of it, the least
#: that makes it one, and nothing is asked of the number of bars between two swings.
DEPTH: Final = 1
BACKSTEP: Final = 0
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
#: Swings between the trend's furthest one and the end of the pullback from it are not
#: reported and not used, so a break of structure goes beyond the HH or LL (the client's rule).
OUTER_ONLY: Final = True
#: The high of the bounce before a CHoCH down (mirrored: the low before one up) is the level
#: against the new trend until its first break of structure (the client's rule).
NEW_TREND: Final = True
#: A wick beyond the point where a whole trend began turns it without a second break.
PAST_START: Final = True
#: A bar that closes beyond the HH (LL) is a break of structure. With only its wick beyond, it is
#: one once a later bar goes beyond that wick, and an invalid one when a falling (rising) bar
#: closes back below (above) the HH (LL) first (the client's rule).
WICK_TEST: Final = True
#: Only going beyond the furthest point between the last two breaks of structure is a first break
#: against the trend (the client's rule): it alone can become a liquidity sweep with its
#: inducement, or lead to a change of character. A swing of the pullback going on is not enough.
BETWEEN_BREAKS: Final = True
#: A trend that has an inducement only turns once a swing against it is beyond its latest one, by
#: a break of that swing (the client's choice). One without has only the rule above.
PAST_INDUCEMENT: Final = True
#: History before the start that a backtest on a small timeframe still gets, so that charts
#: of larger ones have structure from the first screen: 100 bars of 4H. On real data a run
#: started later usually agreed with a longer one after about 50 bars.
WARMUP_HOURS_AT_LEAST: Final = 400


@dataclass(slots=True)
class State:
    zigzag: ZigZagState = field(default_factory=lambda: ZigZagState(TrueRangeWindow(RANGE_LENGTH)))
    labels: SwingLabelerState = field(default_factory=SwingLabelerState)
    breaks: BreakWatchState = field(default_factory=BreakWatchState)
    order_block: OrderBlockState = field(default_factory=OrderBlockState)

    def to_json(self) -> dict[str, Any]:
        return {
            "zigzag": self.zigzag.to_json(),
            "labels": self.labels.to_json(),
            "breaks": self.breaks.to_json(),
            "order_block": self.order_block.to_json(),
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> State:
        zigzag = ZigZagState.from_json(data["zigzag"])
        breaks = BreakWatchState.from_json(data["breaks"], zigzag.leg)
        return cls(
            zigzag=zigzag,
            labels=SwingLabelerState.from_json(data["labels"]),
            breaks=breaks,
            order_block=OrderBlockState.from_json(
                data.get("order_block"), (breaks.high, breaks.low, zigzag.final)
            ),
        )


class SmcV1Structure:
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
            wicks=BREAK_BY_WICK,
            sweep_first=SWEEP_FIRST,
            outer_only=OUTER_ONLY,
            new_trend=NEW_TREND,
            past_start=PAST_START,
            wick_test=WICK_TEST,
            between_breaks=BETWEEN_BREAKS,
            past_inducement=PAST_INDUCEMENT,
            state=self.state.breaks,
        )
        self._blocks = OrderBlockWatch(self.state.order_block)

    @classmethod
    def create(cls, settings: RunnerSettings, state: dict[str, Any] | None) -> SmcV1Structure:
        timeframe = settings.anchor_timeframe
        if state is not None and "frames" in state:
            # Saved when a session worked out several timeframes together. Only its own is
            # still the session's; the others are worked out when a chart asks.
            state = state["frames"][timeframe]
        return cls(
            timeframe=timeframe,
            start_utc_ms=settings.start_utc_ms,
            state=None if state is None else State.from_json(state),
        )

    # ------------------------------------------------------------------- runner

    @property
    def feeds(self) -> tuple[str, ...]:
        return (self.timeframe,)

    def on_bar(self, timeframe: str, bar: Bar) -> list[StrategyEvent]:
        if timeframe != self.timeframe:
            raise ValueError(f"not the timeframe of this strategy: {timeframe}")
        events: list[StrategyEvent] = []
        # Swings first: a swing and the bar that breaks it can become known together.
        for found in self._zigzag.add(bar):
            events.extend(self._on_swing(found))
        # A move against the trend is over once a wick goes beyond where it began: the trend
        # has gone on. That is told at once, without waiting for more bars.
        latest = self._zigzag.pending()
        if latest is not None and self._breaks.waits_for(latest, bar):
            for found in self._zigzag.settle(bar):
                events.extend(self._on_swing(found))
        breaks, swept = self._breaks.on_bar(bar), self._breaks.swept()
        events.extend(self._break_event(found) for found in breaks)
        events.extend(self._sweep_event(found, bar) for found in swept)
        events.extend(self._point_event(found) for found in self._breaks.points())
        events.extend(self._block_events(breaks, swept, bar))
        return events

    def warming_up(self) -> bool:
        """True until the first swing is final: before that there is no structure."""
        return self.state.zigzag.final is None

    def waiting_setups(self) -> list[dict[str, Any]]:
        return []  # this version has no setups

    def state_json(self) -> dict[str, Any]:
        return self.state.to_json()

    def pending_swings(self) -> list[PendingSwing]:
        pending = self._zigzag.pending()
        if pending is None:
            return []
        return [PendingSwing(self.timeframe, pending.kind, pending.time_utc_ms, pending.price)]

    # ------------------------------------------------------------------ helpers

    def _on_swing(self, found: FinalSwing) -> list[StrategyEvent]:
        """Nothing for an inner swing: it is not part of the structure. The last wave of a
        pullback can still begin at one."""
        self._blocks.on_swing(found.swing, self.state.zigzag.leg[:-1])
        breaks, swing = self._breaks, found.swing
        known = breaks.watches(swing)  # a break made it a level, and told of it
        start = breaks.named_against(swing)
        counts = breaks.on_swing(swing, found.passed, found.passed_at_utc_ms, found.away)
        if known or not counts:
            return []
        return [
            self._swing_event(
                swing,
                "ZIGZAG_HIGH_FINAL" if swing.kind == "HIGH" else "ZIGZAG_LOW_FINAL",
                {
                    "first_shown_at_utc_ms": found.first_shown_at_utc_ms,
                    "moves": found.moves,
                    "bars_to_final": found.bars_to_final,
                    "snapped": found.snapped,
                },
                start,
            )
        ]

    def _point_event(self, found: LevelPoint) -> StrategyEvent:
        """A swing that a break settled, without waiting for the detector. The detector's own
        swing at that place, if any, is not reported again. Rarely it was reported before: a new
        low of the old trend can be the low the new one starts from. So a NEW TREND point has an
        id of its own."""
        start = self._breaks.named_against(found.swing)
        if found.role == "PULLBACK":
            return self._swing_event(found.swing, "PULLBACK_BEFORE_BOS", {}, start)
        details = {"name": "NEW TREND"}
        event = self._swing_event(found.swing, "BOUNCE_BEFORE_CHOCH", details, start)
        return replace(event, event_id=event.event_id.replace("SW-", "NT-", 1))

    def _swing_event(
        self, swing: Swing, reason_code: str, details: dict[str, Any], start: Swing | None
    ) -> StrategyEvent:
        """``start``: what it is named against instead of the swing of its kind before."""
        previous = self._labels.latest(swing.time_utc_ms)
        labelled: LabelledSwing = self._labels.add(swing, start)
        swings = {"swing": swing.as_dict()}
        if previous is not None:
            swings["previous"] = previous.as_dict()
        if labelled.compared_to is not None:
            swings["compared_to"] = labelled.compared_to.as_dict()
        return StrategyEvent(
            event_id=f"SW-{self.timeframe}-{swing.kind[0]}-{swing.time_utc_ms}",
            type="SWING_CONFIRMED",
            timeframe=self.timeframe,
            event_time_utc_ms=swing.time_utc_ms,
            detected_at_utc_ms=swing.confirmed_at_utc_ms,
            reason_code=reason_code,
            referenced_swings=swings,
            price_levels={"level": swing.price},
            details={
                "warmup": swing.confirmed_at_utc_ms <= self.start_utc_ms,
                "label": labelled.label,
                **details,
            },
        )

    def _break_event(self, found: StructureBreak) -> StrategyEvent:
        level = found.level
        prefix = {"CHOCH": "CH", "BOS": "BS", "INVALID_BOS": "IB", "LIQ_SWEEP": "LS"}[found.kind]
        event_id = f"{prefix}-{self.timeframe}-{level.kind[0]}-{level.time_utc_ms}"
        details: dict[str, Any] = {}
        prices = {"level": level.price, "break": found.price, "close": found.close}
        if found.kind == "INVALID_BOS":
            event_id += f"-{found.bar_open_utc_ms}"  # the same level can be tried again
        if found.broke_at_utc_ms is not None:
            details["broke_at_utc_ms"] = found.broke_at_utc_ms
        if found.furthest is not None:
            prices["wick"] = found.furthest
        above = found.direction == "LONG"
        reason = "WENT_ABOVE_SWING_HIGH" if above else "WENT_BELOW_SWING_LOW"
        if found.kind == "INVALID_BOS":
            reason = "FELL_BACK_BELOW_SWING_HIGH" if above else "ROSE_BACK_ABOVE_SWING_LOW"
        return StrategyEvent(
            event_id=event_id,
            type="STRUCTURE_BREAK",
            timeframe=self.timeframe,
            event_time_utc_ms=found.bar_open_utc_ms,
            detected_at_utc_ms=found.known_at_utc_ms,
            direction=found.direction,
            reason_code=reason,
            referenced_swings={"level": level.as_dict()},
            price_levels=prices,
            details={
                "warmup": found.known_at_utc_ms <= self.start_utc_ms,
                "kind": found.kind,
                "by": "WICK" if BREAK_BY_WICK else "CLOSE",
                "passed_before_final": found.passed_before_known,
                "past_start": found.past_start,
                **details,
            },
        )

    def _sweep_event(self, found: LiquiditySweep, bar: Bar) -> StrategyEvent:
        """Known only now, though the level was gone through on an earlier bar. It names the
        point the move ended at. That point is a swing reported before, or one that becomes
        final some bars later under its ordinary name; this name stands for it either way."""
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

    def _block_events(
        self, breaks: list[StructureBreak], swept: list[LiquiditySweep], bar: Bar
    ) -> list[StrategyEvent]:
        events: list[StrategyEvent] = []
        closed = self._blocks.on_bar(bar)
        if closed is not None:
            events.append(self._block_end_event(closed))
        for sweep in swept:
            ended, block = self._blocks.on_inducement(sweep.inducement, bar, self._zigzag.pending())
            if ended is not None:
                events.append(self._block_end_event(ended))
            if block is not None:
                events.append(self._block_event(block))
        for found in breaks:
            if found.kind == "BOS":
                # The next pullback comes after the point this break went beyond.
                self._blocks.forget_before(found.level.time_utc_ms)
        return events

    def _block_event(self, block: OrderBlock) -> StrategyEvent:
        """Its id has the bar that named it: a point can be named again after its block ended."""
        inducement = block.inducement
        return StrategyEvent(
            event_id=f"OB-{self.timeframe}-{inducement.kind[0]}-{block.known_at_utc_ms}",
            type="ORDER_BLOCK",
            timeframe=self.timeframe,
            event_time_utc_ms=inducement.time_utc_ms,
            detected_at_utc_ms=block.known_at_utc_ms,
            direction=block.direction,
            reason_code="LAST_WAVE_TO_INDUCEMENT",
            referenced_swings={
                "start": block.start.as_dict(),
                "inducement": inducement.as_dict(),
            },
            price_levels={"edge": inducement.price, "middle": block.middle},
            details={"warmup": block.known_at_utc_ms <= self.start_utc_ms},
        )

    def _block_end_event(self, found: EndedBlock) -> StrategyEvent:
        """Names the block in full, so a chart can draw it without the event that began it."""
        event = self._block_event(found.block)
        return replace(
            event,
            event_id=event.event_id.replace("OB-", "OE-", 1),
            type="ORDER_BLOCK_ENDED",
            event_time_utc_ms=found.bar_open_utc_ms,
            detected_at_utc_ms=found.known_at_utc_ms,
            reason_code=found.reason,
            details={
                "warmup": found.known_at_utc_ms <= self.start_utc_ms,
                "began_at_utc_ms": found.block.known_at_utc_ms,
            },
        )
