"""Order blocks: the half of the pullback's last wave next to its inducement.

The rule is the client's own. When a liquidity sweep has ended at an inducement (IDM H or
IDM L) and the trend has gone on, Fibonacci is drawn on the last wave of that pullback, from
where the wave began (100 %) to the inducement (0 %). The part from 0 % to 50 % is the order
block. In a down trend that is the upper half of the wave up to IDM H, in an up trend the
lower half of the wave down to IDM L.

* It is there from the bar that names the inducement, never earlier.
* The wave begins at the latest swing of the other side before the inducement. That is one of
  the detector's swings, which need not be one that the structure reports. When price dipped
  a little beyond it before the wave went on, it begins at that wick.
* Once a bar has closed inside it, it ends at the next close outside it, on either side. A
  wick into it is not enough. A close beyond the inducement ends it at once.
* It also ends when a new inducement is named, which brings a block of its own. So one that is
  never entered does not go on forever, and there is at most one at a time.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from app.domain.strategy.events import Bar, Direction, Swing, SwingKind

#: Beyond the inducement; outside again on the side price came from; or a new block began.
EndReason = Literal["CLOSED_THROUGH", "CLOSED_BACK", "NEW_INDUCEMENT"]
Phase = Literal["WAITING", "ENTERED", "ENDED"]


class Point(Protocol):
    """A swing, or a point that may become one."""

    @property
    def kind(self) -> SwingKind: ...
    @property
    def time_utc_ms(self) -> int: ...
    @property
    def price(self) -> int: ...


class SeenWicks(Protocol):
    @property
    def open_utc_ms(self) -> int: ...
    @property
    def high(self) -> int: ...
    @property
    def low(self) -> int: ...


@dataclass(slots=True)
class Wave:
    """What came after a swing: how far price went from it, and from where."""

    swing: Swing
    #: The furthest wick away from the swing so far.
    end: Swing | None = None
    #: Where price came from to get there: the swing, or a wick beyond it on the way.
    start: Swing | None = None
    #: The furthest wick on the swing's own side so far, when it is beyond the swing.
    dip: Swing | None = None

    def reach(self, bar: SeenWicks, *, dip_first: bool) -> None:
        if dip_first:
            self._dip(bar)
        kind: SwingKind = "LOW" if self.swing.kind == "HIGH" else "HIGH"
        if self.end is None or _reaches_beyond(bar, kind, self.end.price):
            self.end, self.start = _wick(bar, kind), self.dip or self.swing
        if not dip_first:
            self._dip(bar)

    def _dip(self, bar: SeenWicks) -> None:
        if _reaches_beyond(bar, self.swing.kind, (self.dip or self.swing).price):
            self.dip = _wick(bar, self.swing.kind)

    def to_json(self) -> dict[str, Any]:
        return {
            "swing": self.swing.as_dict(),
            "end": self.end.as_dict() if self.end else None,
            "start": self.start.as_dict() if self.start else None,
            "dip": self.dip.as_dict() if self.dip else None,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Wave:
        return cls(
            Swing(**data["swing"]),
            Swing(**data["end"]) if data["end"] else None,
            Swing(**data["start"]) if data["start"] else None,
            Swing(**data["dip"]) if data["dip"] else None,
        )


@dataclass(frozen=True, slots=True)
class OrderBlock:
    #: Where the last wave of the pullback began: 100 %.
    start: Swing
    #: Where it ended: 0 %.
    inducement: Swing
    #: Close time of the bar that made it known.
    known_at_utc_ms: int

    @property
    def direction(self) -> Direction:
        """The way of the trend it belongs to."""
        return "SHORT" if self.inducement.kind == "HIGH" else "LONG"

    @property
    def middle(self) -> int:
        """50 %. Half a point goes to the block: rounded away from the inducement."""
        total = self.start.price + self.inducement.price
        return total // 2 if self.inducement.kind == "HIGH" else -(-total // 2)

    def closed_through(self, bar: Bar) -> bool:
        if self.inducement.kind == "HIGH":
            return bar.close > self.inducement.price
        return bar.close < self.inducement.price

    def closed_back(self, bar: Bar) -> bool:
        """Outside it, on the side of the rest of the wave."""
        if self.inducement.kind == "HIGH":
            return bar.close < self.middle
        return bar.close > self.middle

    def to_json(self) -> dict[str, Any]:
        return {
            "start": self.start.as_dict(),
            "inducement": self.inducement.as_dict(),
            "known_at_utc_ms": self.known_at_utc_ms,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> OrderBlock:
        return cls(Swing(**data["start"]), Swing(**data["inducement"]), data["known_at_utc_ms"])


@dataclass(frozen=True, slots=True)
class EndedBlock:
    block: OrderBlock
    reason: EndReason
    bar_open_utc_ms: int
    known_at_utc_ms: int


@dataclass(slots=True)
class OrderBlockState:
    #: The latest one. It stays after it ended, because its inducement can be named again.
    block: OrderBlock | None = None
    phase: Phase = "ENDED"
    #: From every final swing that the last wave of a pullback can still begin at, oldest first.
    waves: list[Wave] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "block": self.block.to_json() if self.block else None,
            "phase": self.phase,
            "waves": [wave.to_json() for wave in self.waves],
        }

    @classmethod
    def from_json(
        cls, data: dict[str, Any] | None, known: Iterable[Swing | None]
    ) -> OrderBlockState:
        """``known``: swings to begin with when the state was saved before there were order
        blocks."""
        if data is None:
            swings = {(s.kind, s.time_utc_ms): s for s in known if s}
            return cls(waves=[Wave(s) for s in sorted(swings.values(), key=_time)])
        return cls(
            OrderBlock.from_json(data["block"]) if data["block"] else None,
            data["phase"],
            [Wave.from_json(wave) for wave in data["waves"]],
        )


def _time(swing: Swing) -> int:
    return swing.time_utc_ms


def _sign(swing: Swing) -> int:
    return 1 if swing.kind == "HIGH" else -1


def _reaches_beyond(bar: SeenWicks, kind: SwingKind, price: int) -> bool:
    return bar.high > price if kind == "HIGH" else bar.low < price


def _wick(bar: SeenWicks, kind: SwingKind) -> Swing:
    price = bar.high if kind == "HIGH" else bar.low
    return Swing(kind, bar.open_utc_ms, price, bar.open_utc_ms)


class OrderBlockWatch:
    """For every bar: first the swings it made final, then the bar, then the inducements."""

    def __init__(self, state: OrderBlockState | None = None) -> None:
        self.state = state or OrderBlockState()

    def on_swing(self, swing: Swing, since: Iterable[SeenWicks]) -> None:
        """``since``: the bars after the swing's own, up to the one before this."""
        wave = Wave(swing)
        for bar in since:
            wave.reach(bar, dip_first=False)
        self.state.waves.append(wave)

    def on_bar(self, bar: Bar) -> EndedBlock | None:
        """The block that ended with the close of this bar, if any."""
        self._drop_outdone()
        rising = bar.close >= bar.open  # a rising bar is taken to have made its low first
        for kind in ("HIGH", "LOW"):
            latest = next((w for w in reversed(self.state.waves) if w.swing.kind == kind), None)
            if latest is not None:
                latest.reach(bar, dip_first=rising == (kind == "LOW"))
        block, phase = self.state.block, self.state.phase
        if block is None or phase == "ENDED":
            return None
        if block.closed_through(bar):
            return self._end(block, "CLOSED_THROUGH", bar)
        if not block.closed_back(bar):
            self.state.phase = "ENTERED"
        elif phase == "ENTERED":
            return self._end(block, "CLOSED_BACK", bar)
        return None

    def on_inducement(
        self, inducement: Swing, bar: Bar, pending: Point | None
    ) -> tuple[EndedBlock | None, OrderBlock | None]:
        """A new inducement, named on this bar: what it ends and what it brings. ``pending``
        is the detector's latest point, not final yet: the wave can have begun there. The
        same point named again, by a later sweep of the same move, changes nothing."""
        block = self.state.block
        if block is not None and block.inducement.time_utc_ms == inducement.time_utc_ms:
            return None, None
        ended = None
        if block is not None and self.state.phase != "ENDED":
            ended = self._end(block, "NEW_INDUCEMENT", bar)
        start = self._start_of(inducement, pending)
        if start is None:
            return ended, None
        new = OrderBlock(
            Swing(start.kind, start.time_utc_ms, start.price, bar.close_utc_ms),
            inducement,
            bar.close_utc_ms,
        )
        self.state.block, self.state.phase = new, "WAITING"
        return ended, new

    def _start_of(self, inducement: Swing, pending: Point | None) -> Point | None:
        at = inducement.time_utc_ms
        waves = [
            wave
            for wave in self.state.waves
            if wave.swing.kind != inducement.kind and wave.swing.time_utc_ms < at
        ]
        latest = max(waves, key=lambda wave: wave.swing.time_utc_ms, default=None)
        if (
            pending is not None
            and pending.kind != inducement.kind
            and (latest.swing.time_utc_ms if latest else 0) < pending.time_utc_ms < at
        ):
            return pending
        if latest is None:
            return None
        if latest.start is not None and latest.end is not None and latest.end.time_utc_ms == at:
            return latest.start
        return latest.swing

    def forget_before(self, utc_ms: int) -> None:
        """No later inducement can be before this time. The latest swing of each side before it
        stays: a wave can have begun there."""
        latest = {w.swing.kind: w for w in self.state.waves if w.swing.time_utc_ms < utc_ms}
        self.state.waves = [
            w
            for w in self.state.waves
            if w.swing.time_utc_ms >= utc_ms or latest.get(w.swing.kind) is w
        ]

    def _drop_outdone(self) -> None:
        """An inducement is the furthest wick of its move, so never the end of a wave when a
        later one went further."""
        kept: list[Wave] = []
        furthest: dict[SwingKind, Swing] = {}
        for wave in reversed(self.state.waves):
            later = furthest.get(wave.swing.kind)
            if wave.end is not None:
                if later is not None and (later.price - wave.end.price) * _sign(later) > 0:
                    continue
                furthest[wave.swing.kind] = wave.end
            kept.append(wave)
        self.state.waves = kept[::-1]

    def _end(self, block: OrderBlock, reason: EndReason, bar: Bar) -> EndedBlock:
        self.state.phase = "ENDED"
        return EndedBlock(block, reason, bar.open_utc_ms, bar.close_utc_ms)
