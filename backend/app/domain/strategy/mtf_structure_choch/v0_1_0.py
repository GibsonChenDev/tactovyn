"""MTF Structure CHoCH v0.1.0 — PROVISIONAL, not calibrated with the client (spec 03 §3).

The client's description is two short phrases. This version is one executable reading of
them so the platform can run end to end; every rule below is an engineering assumption
listed on the strategy page.

Long candidate (short is the mirror image):

1. Anchor timeframe: the last two confirmed swing lows L1, L2 with L2 above L1, and a
   confirmed swing high H formed after L2.
2. An anchor close crossing down through L2 starts a setup. While it waits, a close
   crossing up through H is recorded once as context; it is not required.
3. Confirmation timeframe, on bars closing after the setup started: the last two confirmed
   highs and the last two confirmed lows are both falling, and a close crosses up through
   the latest (lower) high. That is the change of character and the signal.

Rules shared by both timeframes:

* A swing needs two bars on each side, strictly lower/higher, and is known only when the
  second bar to its right has closed.
* A break is a close crossing a level that was already known; wicks and touches do not count.
* Each bar is judged with the swings confirmed before it; the swing it confirms itself
  becomes usable from the next bar.
* One waiting setup per direction; a new one replaces it. A pair of reference swings
  starts a setup at most once. A setup waits for ten anchor closes.

The strategy only ever receives closed bars, oldest first. It cannot look ahead, does not
know about the account, and decides no fill.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Final

from app.domain.strategy.events import Bar, Direction, StrategyEvent, Swing

STRATEGY_ID: Final = "mtf_structure_choch"
VERSION: Final = "0.1.0"

SWING_LEFT: Final = 2
SWING_RIGHT: Final = 2
SETUP_MAX_ANCHOR_BARS: Final = 10
#: Swings remembered per kind and timeframe. Only the latest few are ever consulted.
_SWINGS_KEPT: Final = 12
_WINDOW: Final = SWING_LEFT + SWING_RIGHT + 1


@dataclass(slots=True)
class _Structure:
    """Confirmed swings and the last close of one timeframe."""

    recent: list[Bar] = field(default_factory=list)  # the last _WINDOW bars
    highs: list[Swing] = field(default_factory=list)  # oldest first
    lows: list[Swing] = field(default_factory=list)
    last_close: int | None = None

    def add(self, bar: Bar) -> list[Swing]:
        """Record a closed bar; returns the swings it confirms (high first, then low)."""
        self.recent.append(bar)
        if len(self.recent) > _WINDOW:
            del self.recent[0]
        self.last_close = bar.close
        confirmed: list[Swing] = []
        if len(self.recent) == _WINDOW:
            pivot = self.recent[SWING_LEFT]
            others = self.recent[:SWING_LEFT] + self.recent[SWING_LEFT + 1 :]
            if all(pivot.high > other.high for other in others):
                confirmed.append(Swing("HIGH", pivot.open_utc_ms, pivot.high, bar.close_utc_ms))
            if all(pivot.low < other.low for other in others):
                confirmed.append(Swing("LOW", pivot.open_utc_ms, pivot.low, bar.close_utc_ms))
        for swing in confirmed:
            target = self.highs if swing.kind == "HIGH" else self.lows
            target.append(swing)
            if len(target) > _SWINGS_KEPT:
                del target[0]
        return confirmed


@dataclass(slots=True)
class _Setup:
    setup_id: str
    direction: Direction
    created_at_utc_ms: int
    #: The swing whose break started the setup (L2 for long, H2 for short).
    broken: Swing
    earlier: Swing
    #: The opposite swing formed after ``broken`` (H for long, L for short).
    other: Swing
    anchor_bars_waited: int = 0
    other_level_broken: bool = False


@dataclass(slots=True)
class State:
    anchor: _Structure = field(default_factory=_Structure)
    confirm: _Structure = field(default_factory=_Structure)
    waiting: dict[str, _Setup] = field(default_factory=dict)  # by direction
    #: Reference pairs that already started a setup: "LONG:<L1 time>:<L2 time>".
    used_references: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> State:
        def structure(raw: dict[str, Any]) -> _Structure:
            return _Structure(
                recent=[Bar(**bar) for bar in raw["recent"]],
                highs=[Swing(**swing) for swing in raw["highs"]],
                lows=[Swing(**swing) for swing in raw["lows"]],
                last_close=raw["last_close"],
            )

        def setup(raw: dict[str, Any]) -> _Setup:
            swings = {name: Swing(**raw[name]) for name in ("broken", "earlier", "other")}
            return _Setup(**{**raw, **swings})

        return cls(
            anchor=structure(data["anchor"]),
            confirm=structure(data["confirm"]),
            waiting={direction: setup(raw) for direction, raw in data["waiting"].items()},
            used_references=list(data["used_references"]),
        )


def _crossed_down(previous: int | None, close: int, level: int) -> bool:
    return previous is not None and previous >= level and close < level


def _crossed_up(previous: int | None, close: int, level: int) -> bool:
    return previous is not None and previous <= level and close > level


class MtfStructureChoch:
    """Feed closed bars in time order; at equal close times the anchor bar goes first."""

    def __init__(
        self,
        *,
        anchor_timeframe: str,
        confirm_timeframe: str,
        start_utc_ms: int,
        end_exclusive_utc_ms: int,
        state: State | None = None,
    ) -> None:
        self.anchor_timeframe = anchor_timeframe
        self.confirm_timeframe = confirm_timeframe
        self.start_utc_ms = start_utc_ms
        self.end_exclusive_utc_ms = end_exclusive_utc_ms
        self.state = state or State()

    # ------------------------------------------------------------------- status

    def warming_up(self) -> bool:
        """True until both timeframes have the two highs and two lows the rules compare."""
        s = self.state
        return any(len(swings) < 2 for swings in (s.anchor.highs, s.anchor.lows)) or any(
            len(swings) < 2 for swings in (s.confirm.highs, s.confirm.lows)
        )

    def waiting_setups(self) -> list[dict[str, Any]]:
        return [
            {
                "setup_id": setup.setup_id,
                "direction": setup.direction,
                "created_at_utc_ms": setup.created_at_utc_ms,
                "level": setup.broken.price,
                "anchor_bars_waited": setup.anchor_bars_waited,
                "anchor_bars_left": SETUP_MAX_ANCHOR_BARS - setup.anchor_bars_waited,
            }
            for setup in self.state.waiting.values()
        ]

    def _tradable(self, bar: Bar) -> bool:
        """Setups and signals belong to the backtest period only: warm-up bars build
        structure, and the bar closing exactly at the end may only confirm swings."""
        return self.start_utc_ms < bar.close_utc_ms < self.end_exclusive_utc_ms

    # ------------------------------------------------------------------- anchor

    def on_anchor_bar(self, bar: Bar) -> list[StrategyEvent]:
        events: list[StrategyEvent] = []
        structure = self.state.anchor
        previous = structure.last_close
        timeframe = self.anchor_timeframe

        # 1. Waiting setups age first, so one that expires on this bar is gone before
        #    anything else looks at it (spec 03 §3.4).
        for direction in ("LONG", "SHORT"):
            setup = self.state.waiting.get(direction)
            if setup is None:
                continue
            setup.anchor_bars_waited += 1
            if setup.anchor_bars_waited >= SETUP_MAX_ANCHOR_BARS:
                del self.state.waiting[direction]
                events.append(
                    self._setup_event(
                        "SETUP_EXPIRED", setup, timeframe, bar, reason="NO_CHOCH_IN_10_ANCHOR_BARS"
                    )
                )
                continue
            # 2. Context only: the saved opposite level is broken while waiting.
            crossed = (
                _crossed_up(previous, bar.close, setup.other.price)
                if direction == "LONG"
                else _crossed_down(previous, bar.close, setup.other.price)
            )
            if crossed and not setup.other_level_broken and self._tradable(bar):
                setup.other_level_broken = True
                events.append(
                    self._setup_event(
                        "ANCHOR_OTHER_LEVEL_BREAK",
                        setup,
                        timeframe,
                        bar,
                        reason="CLOSE_CROSSED_SAVED_HIGH"
                        if direction == "LONG"
                        else "CLOSE_CROSSED_SAVED_LOW",
                        levels={"level": setup.other.price},
                    )
                )

        # 3. A new setup, judged with the swings known before this bar.
        if self._tradable(bar):
            for direction in ("LONG", "SHORT"):
                created = self._try_anchor_setup(direction, bar, previous)  # type: ignore[arg-type]
                events.extend(created)

        # 4. Only now does the bar's own pivot become known.
        events.extend(self._swing_events(structure.add(bar), timeframe))
        return events

    def _try_anchor_setup(
        self, direction: Direction, bar: Bar, previous: int | None
    ) -> list[StrategyEvent]:
        structure = self.state.anchor
        same, opposite = (
            (structure.lows, structure.highs)
            if direction == "LONG"
            else (structure.highs, structure.lows)
        )
        if len(same) < 2:
            return []
        earlier, broken = same[-2], same[-1]
        rising = broken.price > earlier.price
        falling = broken.price < earlier.price
        if not (rising if direction == "LONG" else falling):
            return []
        after = [swing for swing in opposite if swing.time_utc_ms > broken.time_utc_ms]
        if not after:
            return []
        other = after[-1]
        crossed = (
            _crossed_down(previous, bar.close, broken.price)
            if direction == "LONG"
            else _crossed_up(previous, bar.close, broken.price)
        )
        if not crossed:
            return []
        reference = f"{direction}:{earlier.time_utc_ms}:{broken.time_utc_ms}"
        if reference in self.state.used_references:
            return []  # this pair of swings already started a setup
        self.state.used_references.append(reference)
        del self.state.used_references[:-64]

        events: list[StrategyEvent] = []
        replaced = self.state.waiting.pop(direction, None)
        setup = _Setup(
            setup_id=f"{direction[0]}-{self.anchor_timeframe}-{broken.time_utc_ms}-{bar.close_utc_ms}",
            direction=direction,
            created_at_utc_ms=bar.close_utc_ms,
            broken=broken,
            earlier=earlier,
            other=other,
        )
        if replaced is not None:
            events.append(
                self._setup_event(
                    "SETUP_SUPERSEDED",
                    replaced,
                    self.anchor_timeframe,
                    bar,
                    reason="NEWER_SETUP_SAME_DIRECTION",
                    details={"superseded_by": setup.setup_id},
                )
            )
        self.state.waiting[direction] = setup
        events.append(
            self._setup_event(
                "ANCHOR_SETUP",
                setup,
                self.anchor_timeframe,
                bar,
                reason="HIGHER_LOW_THEN_CLOSE_BELOW_IT"
                if direction == "LONG"
                else "LOWER_HIGH_THEN_CLOSE_ABOVE_IT",
                levels={"level": broken.price, "other_level": other.price},
                details={"expires_after_anchor_bars": SETUP_MAX_ANCHOR_BARS},
            )
        )
        return events

    # ------------------------------------------------------------- confirmation

    def on_confirm_bar(self, bar: Bar) -> list[StrategyEvent]:
        events: list[StrategyEvent] = []
        structure = self.state.confirm
        previous = structure.last_close
        if self._tradable(bar):
            for direction in ("LONG", "SHORT"):
                setup = self.state.waiting.get(direction)
                # Strictly after: a bar closing with the anchor bar that started the setup
                # cannot confirm it (spec 03 §3.4).
                if setup is None or bar.close_utc_ms <= setup.created_at_utc_ms:
                    continue
                events.extend(self._try_choch(setup, bar, previous))
        events.extend(self._swing_events(structure.add(bar), self.confirm_timeframe))
        return events

    def _try_choch(self, setup: _Setup, bar: Bar, previous: int | None) -> list[StrategyEvent]:
        highs, lows = self.state.confirm.highs, self.state.confirm.lows
        if len(highs) < 2 or len(lows) < 2:
            return []
        if setup.direction == "LONG":
            # Falling structure, then a close above the latest (lower) high.
            if not (highs[-1].price < highs[-2].price and lows[-1].price < lows[-2].price):
                return []
            level, stop_reference = highs[-1], lows[-1]
            if not _crossed_up(previous, bar.close, level.price):
                return []
            reason = "CLOSE_ABOVE_LOWER_HIGH"
        else:
            if not (highs[-1].price > highs[-2].price and lows[-1].price > lows[-2].price):
                return []
            level, stop_reference = lows[-1], highs[-1]
            if not _crossed_down(previous, bar.close, level.price):
                return []
            reason = "CLOSE_BELOW_HIGHER_LOW"
        del self.state.waiting[setup.direction]
        swings = {
            "choch_level": level.as_dict(),
            "sl_reference": stop_reference.as_dict(),
            "H1": highs[-2].as_dict(),
            "H2": highs[-1].as_dict(),
            "L1": lows[-2].as_dict(),
            "L2": lows[-1].as_dict(),
        }
        levels = {"level": level.price, "sl_reference": stop_reference.price, "close": bar.close}
        common: dict[str, Any] = {
            "timeframe": self.confirm_timeframe,
            "event_time_utc_ms": bar.close_utc_ms,
            "detected_at_utc_ms": bar.close_utc_ms,
            "setup_id": setup.setup_id,
            "direction": setup.direction,
            "referenced_swings": swings,
            "price_levels": levels,
        }
        return [
            StrategyEvent(
                event_id=f"{setup.setup_id}:CHOCH_CONFIRMED",
                type="CHOCH_CONFIRMED",
                reason_code=reason,
                **common,
            ),
            StrategyEvent(
                event_id=f"{setup.setup_id}:SIGNAL_READY",
                type="SIGNAL_READY",
                reason_code="ANCHOR_SETUP_AND_CHOCH",
                details={"anchor_setup_at_utc_ms": setup.created_at_utc_ms},
                **common,
            ),
        ]

    # ------------------------------------------------------------------ helpers

    def _setup_event(
        self,
        kind: Any,
        setup: _Setup,
        timeframe: str,
        bar: Bar,
        *,
        reason: str,
        levels: dict[str, int] | None = None,
        details: dict[str, Any] | None = None,
    ) -> StrategyEvent:
        first, second, other = ("L1", "L2", "H") if setup.direction == "LONG" else ("H1", "H2", "L")
        return StrategyEvent(
            event_id=f"{setup.setup_id}:{kind}",
            type=kind,
            timeframe=timeframe,
            event_time_utc_ms=bar.close_utc_ms,
            detected_at_utc_ms=bar.close_utc_ms,
            setup_id=setup.setup_id,
            direction=setup.direction,
            reason_code=reason,
            referenced_swings={
                first: setup.earlier.as_dict(),
                second: setup.broken.as_dict(),
                other: setup.other.as_dict(),
            },
            price_levels=levels or {"level": setup.broken.price},
            details=details or {},
        )

    def _swing_events(self, swings: list[Swing], timeframe: str) -> list[StrategyEvent]:
        return [
            StrategyEvent(
                event_id=f"SW-{timeframe}-{swing.kind[0]}-{swing.time_utc_ms}",
                type="SWING_CONFIRMED",
                timeframe=timeframe,
                event_time_utc_ms=swing.time_utc_ms,
                detected_at_utc_ms=swing.confirmed_at_utc_ms,
                reason_code="PIVOT_HIGH_2_2" if swing.kind == "HIGH" else "PIVOT_LOW_2_2",
                referenced_swings={"swing": swing.as_dict()},
                price_levels={"level": swing.price},
                details={"warmup": swing.confirmed_at_utc_ms <= self.start_utc_ms},
            )
            for swing in swings
        ]
