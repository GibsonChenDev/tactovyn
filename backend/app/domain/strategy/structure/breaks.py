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
then ``on_bar`` with that bar: a level and the bar that breaks it may become known at
the same close.

One addition of ours, for detectors that report a swing some bars after it formed: price
may have gone through the level in between. With ``wicks``, ``on_swing`` takes the
furthest wick beyond the swing so far (``passed``), and the break is then reported on the
bar that made the swing known, the first moment it can be known. Without this the level
would wait for price to come back to it, and be reported many bars after it was passed.

A second addition, ``sweep_first``, is the client's own rule: the first break against the
trend is not believed.

* The first break against the trend is not reported when it happens, and the trend does
  not turn.
* When the trend goes on after that (a break of structure), it was a liquidity sweep, and
  the furthest wick of the move against the trend is the inducement (IDM): the high between
  the two lows of a down trend, or the low between the two highs of an up trend. ``swept``
  tells of both together, on the bar of that break of structure. Nothing is left open: with
  price beyond the other end again, that wick cannot change any more.
* The move is taken to have ended at the first swing of that side beyond the level, once
  the detector has one. Price going beyond that swing before the trend goes on is a change
  of character, and there was no sweep. Other, inner swings against the trend gone through
  in the meantime are not reported.
* A break of structure starts this over.

A third, ``outer_only``, is the client's choice too: only the outer swings of a move count.
In an up trend those are its high (HH) and the low of the pullback from it (HL). Until price
goes beyond one of the two, the swings formed between them are inner ones: ``on_swing``
turns them down, and nothing about them is reported.

* A swing with the trend counts when it is beyond the last level of its side. So a break of
  structure goes beyond the furthest swing of the trend, never just a lower high inside it.
  Once that is broken, a high from before the break that becomes final only after it is
  still an inner one.
* The first swing of the other side after it counts wherever it is: the pullback. After
  that, only one beyond the pullback's own end does.
* When the trend turns, the same goes for the new trend, from the level that turned it.

A fourth, ``new_trend``, is the client's rule for the time right after a turn. It needs the
two before it.

* The furthest wick between the swing whose break turns the trend and the bar that breaks it,
  neither of the two included, becomes the level against the new trend at once: the high of
  the bounce when the trend turns down. ``points`` tells of it.
* It stays that level until the first break of structure of the new trend. Swings against
  the trend that do not reach beyond it are inner ones, the first pullback too. Going beyond
  it is the first break against the trend, with all that ``sweep_first`` says of one.
* When that break of structure comes without price having been beyond it, the furthest wick
  of the pullback before is the next level against the trend, and ``points`` tells of it.
* Until that break of structure, only one thing takes the turn back: going beyond the point
  where the new trend began, the high (HH) of the up trend that turned down. No second change
  of character is told in between. The old trend has gone on then, so it is a break of
  structure at that high, and the move against it was a sweep after all, with its inducement.

A fifth, ``past_start``, is for a move that takes back all of a trend which has had a break of
structure. It needs the one before it.

* Going beyond the point where the trend began turns it at once, on the first break against it
  as well. The furthest wick of the trend that ended is then between the two ends of that line,
  and is the level against the new trend, as after any other turn.

A sixth, ``wick_test``, is the client's rule for a bar that goes beyond the level with the trend
and does not close there: that is not a break of structure yet. It needs ``wicks``. A bar that
closes beyond the level is one at once, whatever came before. For a wick above a high, mirrored
below a low:

* The wick is on trial until the bars after it settle it. One that closes above the level or
  goes above the wick makes it a break of structure. A falling one that closes back below the
  level first makes it an invalid one (``INVALID_BOS``), also when its own wick went higher. So
  does a turn of the trend.
* A break of structure is told on the bar that settled it, with what comes with it (the sweep,
  its inducement, the next level against the trend). All of that is as the wick found it.
* After an invalid one the trend has not gone on: a break against it still counts. The level
  stays, and the next wick has to go beyond the one that failed too. Once the detector has a
  swing there, that is the level.
* This goes for every break of structure, one that takes a turn back too. When that one is
  invalid and the new trend goes on, the wick that failed is the point where that one began.

A seventh, ``between_breaks``, is the client's rule for which low an up trend has to lose for a
first break against it: the lowest point between the last two breaks of structure, never just a
low of the pullback going on. It needs ``new_trend`` and the two before that. Mirrored in a down
trend, for an up trend:

* The level against the trend is the furthest wick between its high (HH) and the bar that broke
  it. It becomes that on the break of structure. The first high after the break before is where
  it is measured from, so nothing between the two breaks is left out.
* Going below it is the first break against the trend, with all that ``sweep_first`` says of one.
  Lows of the pullback above it gone through before that say nothing: no sweep, no inducement,
  and no change of character.
* A break of structure after a sweep has its inducement for that level, which is the lowest point
  between the two breaks then. So an inducement always comes from below the one of the two before.
* An invalid break of structure is none: the level stays, and what comes after it still counts.
* Right after a turn the level is the one that turn gave (NEW TREND). When the turn is taken back
  it is as after any break of structure.

An eighth, ``past_inducement``, is the client's rule for what a change of character needs: price
beyond the latest inducement of the trend, however far back that is. It needs ``sweep_first``. In
an up trend with an inducement low, IDM L:

* The move against the trend is not taken to have ended at a swing low that is not below IDM L.
  So a first break against it alone never leads to a change of character. The first swing low
  below IDM L is the one whose break turns the trend.
* When the trend goes on instead, nothing is different: that was a sweep, and the low of the move
  is the next inducement.
* A trend that has no inducement of its own yet goes by the level of the first break against it, as
  without this rule. A new trend starts with none, and one that takes the turn back has its own
  again.
* ``past_start`` needs nothing more: a trend's inducement is never beyond the point it began at.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from typing import Any, Literal, Protocol

from app.domain.strategy.events import Bar, Direction, Swing, SwingKind

BreakKind = Literal["BOS", "INVALID_BOS", "CHOCH", "LIQ_SWEEP"]
Trend = Literal["UP", "DOWN"]
LevelRole = Literal["NEW_TREND", "PULLBACK"]


@dataclass(frozen=True, slots=True)
class StructureBreak:
    kind: BreakKind
    #: LONG above a swing high, SHORT below a swing low.
    direction: Direction
    #: The swing that was closed through.
    level: Swing
    #: The bar that broke it.
    bar_open_utc_ms: int
    #: Close time of that bar, or with ``wick_test`` of the one that settled what it was.
    known_at_utc_ms: int
    #: The price that counted as beyond the level: the close, or the wick with ``wicks``.
    price: int
    close: int
    #: True when price went through the level before the swing was known, on an earlier
    #: bar than this one. ``price`` is then the furthest wick beyond it up to this bar.
    passed_before_known: bool = False
    #: With ``new_trend`` only: the level is where the trend that it ended had begun. A CHOCH
    #: turned that one; a BOS took back the turn it began with.
    past_start: bool = False
    #: With ``wick_test`` only, for the two that it tells apart: close time of the bar that
    #: broke the level, and the furthest wick beyond it until this was settled.
    broke_at_utc_ms: int | None = None
    furthest: int | None = None


@dataclass(frozen=True, slots=True)
class LevelPoint:
    """With ``new_trend`` only: a wick that a break made the level against the trend, without
    waiting for the detector."""

    #: NEW_TREND on a change of character, PULLBACK on the break of structure after it.
    role: LevelRole
    swing: Swing


@dataclass(frozen=True, slots=True)
class LiquiditySweep:
    #: The first break against the trend, on the bar where it happened.
    crossing: StructureBreak
    #: The furthest wick of that move. The detector may not have it as a swing yet.
    inducement: Swing


class Point(Protocol):
    """A swing, or a point that may become one."""

    @property
    def kind(self) -> SwingKind: ...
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
class OpenSweep:
    """A first break against the trend that is not known to be a sweep."""

    crossing: StructureBreak
    #: The furthest wick beyond the level so far. None only in a state saved by an older
    #: version whose bars are gone.
    furthest: Swing | None
    #: The swing it ended at, once final: the level whose break turns the trend.
    end: Swing | None = None
    #: The furthest wick back since that swing.
    bounce: Swing | None = None

    def ends_at(self, swing: Swing) -> bool:
        """Whether a newly final swing settles where the move ended."""
        level = self.crossing.level
        if self.end is not None or swing.kind != level.kind:
            return False
        # Formed before the break and only now final: the end is still to come.
        return _beyond(swing, level) or swing.time_utc_ms >= self.crossing.bar_open_utc_ms

    def reach(self, bar: Bar) -> None:
        """Take in a bar of the move."""
        self.furthest = _further(self.furthest, bar, self.crossing.level.kind)

    def swept(self, known_at_utc_ms: int) -> LiquiditySweep | None:
        if self.furthest is None:
            return None
        return LiquiditySweep(
            self.crossing, replace(self.furthest, confirmed_at_utc_ms=known_at_utc_ms)
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "crossing": asdict(self.crossing),
            "furthest": self.furthest.as_dict() if self.furthest else None,
            "end": self.end.as_dict() if self.end else None,
            "bounce": self.bounce.as_dict() if self.bounce else None,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any], bars: Iterable[SeenWicks]) -> OpenSweep:
        crossing = data["crossing"]
        level = Swing(**crossing["level"])
        end = Swing(**data["end"]) if data["end"] else None
        furthest = Swing(**data["furthest"]) if data.get("furthest") else None
        if "furthest" not in data:
            # Saved before the furthest wick was kept: found again in the latest bars.
            went_on = data.get("went_on_utc_ms")
            wicks = [
                Swing(level.kind, bar.open_utc_ms, _wick(bar, level.kind), bar.open_utc_ms)
                for bar in bars
                if level.time_utc_ms < bar.open_utc_ms
                and (went_on is None or bar.open_utc_ms < went_on)
            ]
            for wick in [end, *wicks] if end else wicks:
                if _beyond(wick, furthest or level):
                    furthest = wick
        bounce = Swing(**data["bounce"]) if data.get("bounce") else None
        if "bounce" not in data and end:
            # Saved before it was kept: as far as the latest bars go back.
            for bar in bars:
                if bar.open_utc_ms > end.time_utc_ms:
                    bounce = _further(bounce, bar, _other(level.kind))
        return cls(StructureBreak(**{**crossing, "level": level}), furthest, end, bounce)


@dataclass(slots=True)
class Trial:
    """A wick beyond the level with the trend that is not known to be a break of structure."""

    broken: StructureBreak
    #: The furthest wick beyond the level so far.
    furthest: Swing
    #: The move against the trend and the pullback, as they were when the wick was made.
    against: OpenSweep | None
    pullback: Swing | None
    #: With ``between_breaks`` only: the furthest wick back since the first swing with the trend
    #: after that, for the next level against it.
    since: Swing | None = None

    def told(self, kind: BreakKind, bar: Bar) -> StructureBreak:
        return replace(
            self.broken,
            kind=kind,
            known_at_utc_ms=bar.close_utc_ms,
            broke_at_utc_ms=self.broken.known_at_utc_ms,
            furthest=self.furthest.price,
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "broken": asdict(self.broken),
            "furthest": self.furthest.as_dict(),
            "against": self.against.to_json() if self.against else None,
            "pullback": self.pullback.as_dict() if self.pullback else None,
            "since": self.since.as_dict() if self.since else None,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Trial:
        broken = data["broken"]
        return cls(
            StructureBreak(**{**broken, "level": Swing(**broken["level"])}),
            Swing(**data["furthest"]),
            OpenSweep.from_json(data["against"], ()) if data["against"] else None,
            Swing(**data["pullback"]) if data["pullback"] else None,
            Swing(**data["since"]) if data.get("since") else None,
        )


@dataclass(frozen=True, slots=True)
class EndedTrend:
    """What a trend goes on from if the turn that ended it is taken back."""

    #: Where it began.
    start: Swing | None
    #: The move against it, from the first break.
    against: OpenSweep | None
    #: Its latest inducement.
    inducement: Swing | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "start": self.start.as_dict() if self.start else None,
            "against": self.against.to_json() if self.against else None,
            "inducement": self.inducement.as_dict() if self.inducement else None,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> EndedTrend:
        return cls(
            Swing(**data["start"]) if data["start"] else None,
            OpenSweep.from_json(data["against"], ()) if data["against"] else None,
            Swing(**data["inducement"]) if data.get("inducement") else None,
        )


@dataclass(slots=True)
class BreakWatchState:
    #: None until the first break.
    trend: Trend | None = None
    high: Swing | None = None
    high_broken: bool = False
    low: Swing | None = None
    low_broken: bool = False
    #: With ``sweep_first`` only. The first break against the trend, until the trend goes
    #: on or turns.
    against: OpenSweep | None = None
    #: Only in a state saved by an older version: the trend has gone on after this one, and
    #: it has not been told of. The next bar tells of it.
    untold: OpenSweep | None = None
    #: With ``outer_only`` only: the trend has made a new swing of its own side, and none of
    #: the other side has counted since. The next one is the pullback, wherever it is.
    extended: bool = False
    #: With ``new_trend`` only: the trend has turned and not gone on since. Until then the
    #: level against it is the one the turn gave it.
    turned: bool = False
    #: While ``turned``: the furthest wick back since the new trend's latest swing. With
    #: ``between_breaks`` always, and since its first one after the last break of structure.
    pullback: Swing | None = None
    #: While ``turned``: the trend before.
    ended: EndedTrend | None = None
    #: Where the trend began: the furthest wick of the one before it.
    start: Swing | None = None
    #: The furthest wick of the trend since then, and the furthest one back since that.
    furthest: Swing | None = None
    back: Swing | None = None
    #: With ``wick_test`` only: the wick on trial, and the furthest one that failed since the
    #: watched level with the trend is the one it is.
    trial: Trial | None = None
    failed: Swing | None = None
    #: While ``turned``: the same for ``start``, the level that takes the turn back.
    failed_start: Swing | None = None
    #: With ``sweep_first`` only: the latest inducement of this trend.
    inducement: Swing | None = None
    #: With ``between_breaks`` only: the furthest wick between the last two breaks of structure,
    #: which is the level against the trend, whether it is broken, and the one before it.
    base: Swing | None = None
    base_broken: bool = False
    base_before: Swing | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "trend": self.trend,
            "high": self.high.as_dict() if self.high else None,
            "high_broken": self.high_broken,
            "low": self.low.as_dict() if self.low else None,
            "low_broken": self.low_broken,
            "against": self.against.to_json() if self.against else None,
            "extended": self.extended,
            "turned": self.turned,
            "pullback": self.pullback.as_dict() if self.pullback else None,
            "ended": self.ended.to_json() if self.ended else None,
            "start": self.start.as_dict() if self.start else None,
            "furthest": self.furthest.as_dict() if self.furthest else None,
            "back": self.back.as_dict() if self.back else None,
            "trial": self.trial.to_json() if self.trial else None,
            "failed": self.failed.as_dict() if self.failed else None,
            "failed_start": self.failed_start.as_dict() if self.failed_start else None,
            "inducement": self.inducement.as_dict() if self.inducement else None,
            "base": self.base.as_dict() if self.base else None,
            "base_broken": self.base_broken,
            "base_before": self.base_before.as_dict() if self.base_before else None,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any], bars: Iterable[SeenWicks] = ()) -> BreakWatchState:
        """``bars``: the latest bars, to complete a state saved by an older version with."""
        seen = list(bars)
        against, untold = data.get("against"), data.get("unfinished")
        high = Swing(**data["high"]) if data["high"] else None
        low = Swing(**data["low"]) if data["low"] else None
        extended = data.get("extended")
        if extended is None:
            # Saved before this was kept: which of the two came last says it.
            latest = max((s for s in (high, low) if s), key=lambda s: s.time_utc_ms, default=None)
            extended = latest is not None and latest.kind == (
                "HIGH" if data["trend"] == "UP" else "LOW"
            )
        furthest = Swing(**data["furthest"]) if data.get("furthest") else None
        if "furthest" not in data and data["trend"]:
            # Saved before it was kept: the latest swing with the trend, or a bar beyond it.
            furthest = high if data["trend"] == "UP" else low
            for bar in seen:
                if furthest and bar.open_utc_ms > furthest.time_utc_ms:
                    furthest = _further(furthest, bar, furthest.kind)
        return cls(
            trend=data["trend"],
            high=high,
            high_broken=data["high_broken"],
            low=low,
            low_broken=data["low_broken"],
            against=OpenSweep.from_json(against, seen) if against else None,
            untold=OpenSweep.from_json(untold, seen) if untold else None,
            extended=extended,
            turned=data.get("turned", False),
            pullback=Swing(**data["pullback"]) if data.get("pullback") else None,
            ended=EndedTrend.from_json(data["ended"]) if data.get("ended") else None,
            # Saved before it was kept: the next turn finds a start again.
            start=Swing(**data["start"]) if data.get("start") else None,
            furthest=furthest,
            back=Swing(**data["back"]) if data.get("back") else None,
            trial=Trial.from_json(data["trial"]) if data.get("trial") else None,
            failed=Swing(**data["failed"]) if data.get("failed") else None,
            failed_start=Swing(**data["failed_start"]) if data.get("failed_start") else None,
            inducement=Swing(**data["inducement"]) if data.get("inducement") else None,
            base=Swing(**data["base"]) if data.get("base") else None,
            base_broken=data.get("base_broken", False),
            base_before=Swing(**data["base_before"]) if data.get("base_before") else None,
        )


def _beyond(point: Point, level: Swing) -> bool:
    return point.price > level.price if level.kind == "HIGH" else point.price < level.price


def _wick(bar: SeenWicks, kind: SwingKind) -> int:
    return bar.high if kind == "HIGH" else bar.low


def _other(kind: SwingKind) -> SwingKind:
    return "LOW" if kind == "HIGH" else "HIGH"


def _further(so_far: Swing | None, bar: SeenWicks, kind: SwingKind) -> Swing:
    """The bar's wick of that side when it is beyond ``so_far``, else ``so_far``."""
    wick = Swing(kind, bar.open_utc_ms, _wick(bar, kind), bar.open_utc_ms)
    return wick if so_far is None or _beyond(wick, so_far) else so_far


def _furthest_of(one: Swing | None, other: Swing | None) -> Swing | None:
    """The same, when there may be none yet."""
    if one is None or other is None:
        return one or other
    return _furthest(one, other)


def _furthest(one: Swing, other: Swing) -> Swing:
    return other if _beyond(other, one) else one


class BreakWatch:
    def __init__(
        self,
        *,
        wicks: bool = False,
        sweep_first: bool = False,
        outer_only: bool = False,
        new_trend: bool = False,
        past_start: bool = False,
        wick_test: bool = False,
        past_inducement: bool = False,
        between_breaks: bool = False,
        state: BreakWatchState | None = None,
    ) -> None:
        if new_trend and not (sweep_first and outer_only):
            raise ValueError("new_trend needs sweep_first and outer_only")
        if past_start and not new_trend:
            raise ValueError("past_start needs new_trend")
        if wick_test and not wicks:
            raise ValueError("wick_test needs wicks")
        if past_inducement and not sweep_first:
            raise ValueError("past_inducement needs sweep_first")
        if between_breaks and not new_trend:
            raise ValueError("between_breaks needs new_trend")
        self.wicks = wicks
        self.sweep_first = sweep_first
        self.outer_only = outer_only
        self.new_trend = new_trend
        self.past_start = past_start
        self.wick_test = wick_test
        self.past_inducement = past_inducement
        self.between_breaks = between_breaks
        self.state = state or BreakWatchState()
        # Between ``on_swing`` and the ``on_bar`` of the same bar only: not saved.
        self._passed: dict[str, tuple[int, int | None]] = {}
        self._swept: list[LiquiditySweep] = []
        self._points: list[LevelPoint] = []
        self._cut_short: Trial | None = None

    def on_swing(
        self,
        swing: Swing,
        passed: int | None = None,
        passed_at: int | None = None,
        away: Swing | None = None,
    ) -> bool:
        """A newly known swing becomes the watched level of its side. False when
        ``outer_only`` turns it down as an inner one, which changes nothing. ``passed`` is the
        furthest wick beyond it since it formed, if any, and ``passed_at`` the open time of
        the bar with that wick; it counts only with ``wicks``. ``away`` is the furthest wick
        of the other side since it formed; only ``new_trend`` needs it."""
        if self.is_inner(swing):
            return False
        state = self.state
        state.extended = self._with_trend(swing.kind)
        if swing.kind == "HIGH":
            state.high, state.high_broken = swing, False
        else:
            state.low, state.low_broken = swing, False
        if state.failed is not None and state.failed.kind == swing.kind:
            state.failed = None
        start, failed = state.start, state.failed_start
        if start and failed and failed.kind == swing.kind and _beyond(swing, start):
            state.start, state.failed_start = _furthest(swing, failed), None
        self._passed.pop(swing.kind, None)
        if passed is not None and self.wicks:
            self._passed[swing.kind] = passed, passed_at
        if state.against and state.against.ends_at(swing) and self._can_turn(swing):
            state.against.end, state.against.bounce = swing, away
        if state.extended and self.between_breaks:
            state.pullback = _furthest_of(state.pullback, away)
            if state.trial is not None:
                state.trial.since = _furthest_of(state.trial.since, away)
        elif state.turned and state.extended:
            state.pullback = away
        return True

    def _can_turn(self, end: Swing) -> bool:
        """Whether going beyond this end of a move against the trend turns the trend."""
        inducement = self.state.inducement if self.past_inducement else None
        return inducement is None or _beyond(end, inducement)

    def _with_trend(self, kind: SwingKind) -> bool:
        return self.state.trend == ("UP" if kind == "HIGH" else "DOWN")

    def is_inner(self, point: Point) -> bool:
        """Whether ``outer_only`` turns down a swing at this point, as things stand."""
        state = self.state
        if not self.outer_only or state.trend is None:
            return False
        if state.extended and not state.turned and not self._with_trend(point.kind):
            return False
        level = state.high if point.kind == "HIGH" else state.low
        return level is not None and not _beyond(point, level)

    def watches(self, swing: Swing) -> bool:
        """Whether this wick is a watched level already."""
        level = self.state.high if swing.kind == "HIGH" else self.state.low
        return level is not None and level.time_utc_ms == swing.time_utc_ms

    def took_over_from(self, kind: SwingKind) -> Swing | None:
        """Right after a turn, for points of the side against the new trend: where it began,
        the only one that taking the turn back is measured by."""
        start = self.state.start if self.state.turned else None
        return start if start is not None and start.kind == kind else None

    def named_against(self, swing: Swing) -> Swing | None:
        """What a swing is named against (HH, LH, HL, LL), when it is not the one of its kind
        before: right after a turn, where the new trend began; with ``between_breaks``, for a
        swing against the trend, the level against it."""
        state = self.state
        start = self.took_over_from(swing.kind)
        if start is not None or state.trend is None or self._with_trend(swing.kind):
            return start
        base = state.base
        if base is not None and base.time_utc_ms == swing.time_utc_ms:
            base = state.base_before
        return base if base is not None and base.kind == swing.kind else None

    def waits_for(self, point: Point, bar: Bar) -> bool:
        """Whether a first break against the trend is open and has not ended at a swing yet,
        and this point, not final yet, is where that move began: price beyond it says that
        the trend has gone on. Not when the bar breaks the watched level of that side
        anyway, which says the same, nor when the point is an inner one."""
        state = self.state
        if state.against is None or state.against.end is not None or self.is_inner(point):
            return False
        if state.trial is not None:
            return False  # it is beyond the level already
        return self._with_trend(point.kind) and not self._goes_on(bar, state.trend == "UP")

    def swept(self) -> list[LiquiditySweep]:
        """The liquidity sweeps that became known with the bar just given to ``on_bar``."""
        found, self._swept = self._swept, []
        return found

    def points(self) -> list[LevelPoint]:
        """The wicks that the bar just given to ``on_bar`` made a level against the trend."""
        found, self._points = self._points, []
        return found

    def _report(self, sweep: LiquiditySweep | None) -> None:
        if sweep is not None:
            self._swept.append(sweep)
            self.state.inducement = sweep.inducement

    def on_bar(self, bar: Bar) -> list[StructureBreak]:
        """The watched levels this bar broke. A rising bar is asked about the high first,
        a falling bar about the low first."""
        state = self.state
        if state.untold is not None:
            self._report(state.untold.swept(bar.close_utc_ms))
            state.untold = None
        settled = self._settle(bar)
        if state.trial is not None and state.trial.since is not None:
            state.trial.since = _further(state.trial.since, bar, state.trial.since.kind)
        open_before = state.against
        if open_before is not None:
            if self._still_against(bar):
                open_before.reach(bar)
        elif state.pullback is not None and self._still_against(bar):
            state.pullback = _further(state.pullback, bar, state.pullback.kind)
        found: list[StructureBreak] = []
        on_trial = state.trial
        for sign in (1, -1) if bar.close >= bar.open else (-1, 1):
            broken = self._break(bar, sign)
            if broken is None and not found:
                broken = self._break_start(bar, sign)
            if broken is not None:
                found.append(broken)
                if self._points and broken.kind == "CHOCH":
                    break  # going beyond NEW TREND takes a later bar
        if state.trial is not None and state.trial is not on_trial:
            # If the wick fails, all of its bar belongs to the move against the trend.
            if state.against is not None:
                state.against.reach(bar)
            elif state.pullback is not None:
                state.pullback = _further(state.pullback, bar, state.pullback.kind)
        if state.against is not None and state.against.end is not None:
            # After the breaks: the bar that turns the trend is not part of the bounce.
            kind = _other(state.against.end.kind)
            state.against.bounce = _further(state.against.bounce, bar, kind)
        self._follow(
            bar,
            turned=any(broken.kind == "CHOCH" for broken in found),
            invalid=settled is not None and settled.kind == "INVALID_BOS",
        )
        self._passed.clear()
        if self._cut_short is not None:
            found.insert(0, self._cut_short.told("INVALID_BOS", bar))
            self._cut_short = None
        return [settled, *found] if settled is not None else found

    def _break(self, bar: Bar, sign: int) -> StructureBreak | None:
        """``sign`` 1: above a high; -1: below a low."""
        state = self.state
        up = sign == 1
        level = state.high if up else state.low
        used = state.high_broken if up else state.low_broken
        base = state.base
        against_first = state.trend == ("DOWN" if up else "UP") and state.against is None
        by_base = against_first and base is not None and base.kind == ("HIGH" if up else "LOW")
        if by_base:
            level, used = base, state.base_broken
        if level is None:
            return None
        reached = (bar.high if up else bar.low) if self.wicks else bar.close
        price, earlier = reached, False
        if not by_base and (reached - level.price) * sign <= 0 and level.kind in self._passed:
            price, earlier = self._passed[level.kind][0], True
        trend: Trend = "UP" if up else "DOWN"
        kind: BreakKind = "BOS" if state.trend in (None, trend) else "CHOCH"
        against = state.against
        if kind == "BOS" and state.trial is not None:
            return None  # one at a time
        to_beat = level.price
        if kind == "BOS" and state.failed is not None and state.failed.kind == level.kind:
            to_beat = state.failed.price
        closed = (bar.close - level.price) * sign > 0
        through = not used and ((price - to_beat) * sign > 0 or closed)
        if kind == "CHOCH" and against is not None and state.turned and state.start is not None:
            return None  # the start only: see ``_break_start``
        if kind == "CHOCH" and against is not None and against.end != level:
            # An inner swing, or one from before the first break: gone through without a word.
            if through:
                self._use_up(up)
            if against.end is None:
                return None
            level, price, earlier = against.end, reached, False
            through = (price - level.price) * sign > 0
        if not through:
            return None
        if by_base:
            state.base_broken = True
        else:
            self._use_up(up)
        broken = StructureBreak(
            kind,
            "LONG" if up else "SHORT",
            level,
            bar.open_utc_ms,
            bar.close_utc_ms,
            price,
            bar.close,
            earlier,
        )
        if kind == "CHOCH" and self.sweep_first and against is None:
            # A level only now known may have been passed before, and further than now.
            furthest, at = self._passed.get(level.kind, (price, None))
            state.against = OpenSweep(
                replace(broken, kind="LIQ_SWEEP"),
                Swing(level.kind, at or bar.open_utc_ms, furthest, bar.close_utc_ms),
            )
            return None
        if kind == "BOS" and self.wick_test and not closed:
            return self._try(broken, self._passed.get(level.kind), bar)
        self._go(broken, against, state.pullback, bar)
        return broken

    def _go(
        self, broken: StructureBreak, against: OpenSweep | None, pullback: Swing | None, bar: Bar
    ) -> None:
        """The trend goes on, or turns: what that changes. ``against`` and ``pullback`` are
        the move against the trend at the time of the break."""
        state, level, kind = self.state, broken.level, broken.kind
        up = broken.direction == "LONG"
        if kind == "BOS" and against is not None:
            self._report(against.swept(bar.close_utc_ms))
        pulled_back = False
        if kind == "BOS":
            self._set_base(against.furthest if against is not None else pullback)
        if self.new_trend:
            turned = False
            state.ended = None
            if kind == "CHOCH" and against is not None:
                turned = self._set_against("NEW_TREND", against.bounce, bar)
                state.ended = EndedTrend(state.start, against, state.inducement)
                state.inducement = None
            elif state.turned and against is None:
                pulled_back = self._set_against("PULLBACK", pullback, bar)
            state.turned, state.pullback = turned, None
            if state.failed_start is not None:
                state.start = replace(state.failed_start, confirmed_at_utc_ms=bar.close_utc_ms)
                state.failed_start = None
        if self.outer_only:
            # What was broken is what the next swing of this side has to be beyond. After a
            # turn, that can be another level than the latest swing. While a wick was on trial
            # there can have been a swing beyond it already.
            watched = state.high if up else state.low
            if kind == "CHOCH" or watched is None or not _beyond(watched, level):
                if up:
                    state.high = level
                else:
                    state.low = level
                if kind == "CHOCH" or pulled_back:
                    state.extended = False
        state.trend = "UP" if up else "DOWN"
        if against is not None:
            state.against = None  # else one that began while the wick was on trial: a new one
        if kind == "CHOCH":
            self._cut_short, state.trial = state.trial, None
        state.failed = None

    def _try(
        self, broken: StructureBreak, passed: tuple[int, int | None] | None, bar: Bar
    ) -> StructureBreak | None:
        """Put a wick beyond the level on trial. ``passed``: the furthest one from before the
        level was known. When there was none on this bar, it can settle that one already."""
        state, kind = self.state, broken.level.kind
        wick = Swing(kind, bar.open_utc_ms, broken.price, bar.close_utc_ms)
        if passed is not None:
            price, at = passed
            wick = _furthest(Swing(kind, at or bar.open_utc_ms, price, bar.close_utc_ms), wick)
        state.trial = Trial(
            broken, wick, replace(state.against) if state.against else None, state.pullback
        )
        return self._settle(bar) if broken.passed_before_known else None

    def _settle(self, bar: Bar) -> StructureBreak | None:
        """What the wick on trial turned out to be, if this bar says so."""
        state, trial = self.state, self.state.trial
        if trial is None:
            return None
        up = trial.broken.direction == "LONG"
        sign = 1 if up else -1
        level, before = trial.broken.level, trial.furthest
        trial.furthest = _further(before, bar, level.kind)
        if (bar.close - level.price) * sign < 0:
            if (bar.close - bar.open) * sign >= 0:
                return None  # on its way back to the level
            state.trial = None
            watched = state.high if up else state.low
            if trial.broken.past_start:
                state.failed_start = trial.furthest
                if watched is not None and _beyond(watched, level):
                    # The detector has a swing there already.
                    state.start = _furthest(watched, trial.furthest)
                    state.failed_start = None
            elif watched == level:
                state.failed = trial.furthest
                if up:
                    state.high_broken = False
                else:
                    state.low_broken = False
            return trial.told("INVALID_BOS", bar)
        if trial.furthest is before and bar.close == level.price:
            return None
        state.trial = None
        told = trial.told("BOS", bar)
        told = replace(told, furthest=before.price)
        if told.past_start:
            self._go_from_start(told, bar)
        else:
            self._go(told, trial.against, trial.pullback, bar)
        state.pullback = trial.since
        return told

    def _break_start(self, bar: Bar, sign: int) -> StructureBreak | None:
        """The break of the point where the trend began. Right after a turn it takes the turn
        back: the trend before has gone on."""
        state = self.state
        up = sign == 1
        level = state.start
        if level is None or level.kind != ("HIGH" if up else "LOW"):
            return None
        if not state.turned:
            furthest = state.furthest
            if not self.past_start or furthest is None:
                return None
            if furthest.time_utc_ms == level.time_utc_ms:
                return None  # without a bar between the two there is no NEW TREND
        if state.turned and state.trial is not None:
            return None  # one at a time
        price = (bar.high if up else bar.low) if self.wicks else bar.close
        closed = (bar.close - level.price) * sign > 0
        to_beat = state.failed_start or level
        if (price - to_beat.price) * sign <= 0 and not closed:
            return None
        broken = StructureBreak(
            "BOS" if state.turned else "CHOCH",
            "LONG" if up else "SHORT",
            level,
            bar.open_utc_ms,
            bar.close_utc_ms,
            price,
            bar.close,
            past_start=True,
        )
        if state.turned and self.wick_test and not closed:
            return self._try(broken, None, bar)
        self._go_from_start(broken, bar)
        return broken

    def _go_from_start(self, broken: StructureBreak, bar: Bar) -> None:
        state, level = self.state, broken.level
        up = broken.direction == "LONG"
        if broken.kind == "BOS":
            self._take_back(bar, up)
        else:
            state.ended = EndedTrend(level, state.against, state.inducement)
            state.inducement = None
            state.turned = self._set_against("NEW_TREND", state.furthest, bar)
        # The next break of structure is beyond this level, or beyond one further out: a bar that
        # took the old trend on can have gone further before that.
        if up and not (state.high and _beyond(state.high, level)):
            state.high, state.high_broken = level, True
        elif not up and not (state.low and _beyond(state.low, level)):
            state.low, state.low_broken = level, True
        state.trend = "UP" if up else "DOWN"
        state.against, state.pullback, state.extended = None, None, False
        self._cut_short, state.trial = state.trial, None
        state.failed = None

    def _take_back(self, bar: Bar, up: bool) -> None:
        """The trend that seemed to end goes on, from where it was."""
        state = self.state
        ended, end = state.ended, state.furthest
        kind: SwingKind = "LOW" if up else "HIGH"
        if (bar.close >= bar.open) == up:
            end = _further(end, bar, kind)  # a rising bar is taken to have made its low first
        state.start = ended.start if ended else None
        state.inducement = ended.inducement if ended else None
        if ended is not None and ended.against is not None and end is not None:
            # As far as the whole move went, before the turn or after it.
            before = ended.against.furthest
            if before is None or _beyond(end, before):
                ended.against.furthest = end
            self._report(ended.against.swept(bar.close_utc_ms))
            self._set_base(ended.against.furthest)
        else:
            self._set_base(end)
        if state.start is not None and end is not None and _beyond(end, state.start):
            state.start = replace(end, confirmed_at_utc_ms=bar.close_utc_ms)
        state.turned, state.ended, state.furthest, state.back = False, None, None, None
        state.failed_start = None

    def _follow(self, bar: Bar, *, turned: bool, invalid: bool) -> None:
        """Keep where the trend began and how far it has come since. A trend that was not seen
        from its beginning has no start. An ``invalid`` break on this bar can have moved the
        start to it, and is no new beginning."""
        state = self.state
        if state.trend is None:
            return
        kind: SwingKind = "HIGH" if state.trend == "UP" else "LOW"
        if turned:
            # The bar that turned the trend can have the furthest wick of the one before.
            before = state.furthest and _further(state.furthest, bar, _other(kind))
            state.start = before and replace(before, confirmed_at_utc_ms=bar.close_utc_ms)
            state.furthest, state.back = state.back, None
        begins = state.start is not None and state.start.time_utc_ms == bar.open_utc_ms
        if begins and not (invalid and not turned):
            state.furthest = None
            if not state.turned:
                return  # where the trend begins is not part of what it does next
            # Only for the turn to be taken back: then this can be the far end of the move.
        before = state.furthest
        state.furthest = _further(before, bar, kind)
        if state.furthest is before:
            state.back = _further(state.back, bar, _other(kind))
        else:
            state.back = None

    def _set_against(self, role: LevelRole, wick: Swing | None, bar: Bar) -> bool:
        """Make a wick the watched level against the trend."""
        if wick is None:
            return False
        level = replace(wick, confirmed_at_utc_ms=bar.close_utc_ms)
        self._set_base(level)
        if level.kind == "HIGH":
            self.state.high, self.state.high_broken = level, False
        else:
            self.state.low, self.state.low_broken = level, False
        self._points.append(LevelPoint(role, level))
        return True

    def _set_base(self, wick: Swing | None) -> None:
        """Make a wick the level that a first break against the trend has to go beyond."""
        state = self.state
        if not self.between_breaks or wick is None:
            return
        before = state.base
        if before is None or before.kind != wick.kind:
            state.base_before = None
        elif before.time_utc_ms != wick.time_utc_ms:
            state.base_before = before
        state.base, state.base_broken = wick, False

    def _still_against(self, bar: Bar) -> bool:
        """Whether the bar's wick against the trend belongs to the move against it. Not when
        the bar takes the trend on and only then turned back: a falling bar is taken to have
        made its high first, a rising one its low."""
        up = self.state.trend == "UP"
        return not self._goes_on(bar, up) or (bar.close >= bar.open) == up

    def _goes_on(self, bar: Bar, up: bool) -> bool:
        """Whether the bar's wick breaks the watched level with the trend."""
        state = self.state
        level, used = (state.high, state.high_broken) if up else (state.low, state.low_broken)
        if level is None or used:
            return False
        if state.failed is not None and state.failed.kind == level.kind:
            if bar.close > level.price if up else bar.close < level.price:
                return True
            level = state.failed
        return bar.high > level.price if up else bar.low < level.price

    def _use_up(self, up: bool) -> None:
        if up:
            self.state.high_broken = True
        else:
            self.state.low_broken = True
