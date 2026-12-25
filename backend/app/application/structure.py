"""Structure of a session's strategy on a timeframe other than the session's own.

A strategy whose rules need one timeframe only (``any_timeframe`` in the registry) can
describe a chart of any timeframe. Working out and storing all of them with every backtest
would be out of proportion: four years of 1m gold are 170,000 events, over 120 MB. So a
session stores its own timeframe, and any other is worked out when a chart shows it, only
for the stretch the chart shows. Nothing of it is stored and no order can depend on it.

Time is cut into blocks with fixed edges, and each block is worked out from the
``LEAD_BARS`` bars before it. The rules remember a trend and its last inducement for as long
as they stand, so a run started late can take long to agree with one that read everything:
on three years of real 5m bitcoin bars, 3 of 78 blocks still differed with a lead of 14,000
bars, and on 1m, 3 of 40 with 20,000. With this lead none did, on gold or bitcoin, 1m to 1W.
A block takes about a second to work out. Because the edges are fixed, the answer does not
depend on what was asked before or on how the clock was stepped.

Like everything else it reads only bars that have closed by the session's cursor.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.application import strategy
from app.application.errors import Invalid
from app.application.sessions import any_timeframe, get_session, require_data, session_config
from app.domain.backtesting.config import SessionConfig
from app.domain.market.instrument import InstrumentSpec, get_instrument
from app.domain.market.timeframe import Timeframe
from app.domain.strategy.events import StrategyEvent
from app.domain.strategy.runner import PendingSwing, StrategyRunner
from app.infrastructure.db.models import BacktestSession, User
from app.infrastructure.marketdata.reader import MarketDataStore

BLOCK_BARS = 4000
LEAD_BARS = 30_000
#: The longest stretch one request may ask for, in bars.
MAX_BARS = 4 * BLOCK_BARS
#: Blocks kept in memory, so that a replay step feeds only the bars it closed.
_BLOCKS_KEPT = 8


@dataclass(frozen=True, slots=True)
class Structure:
    """What became known on ``timeframe`` in ``(from_utc_ms, to_utc_ms]``."""

    timeframe: Timeframe
    from_utc_ms: int
    to_utc_ms: int
    events: list[StrategyEvent]
    #: The extreme being followed at ``to_utc_ms``.
    pending_swings: list[PendingSwing]
    #: False when no bar closed by ``from_utc_ms``: there is nothing older to ask for.
    has_older: bool


@dataclass(slots=True)
class _Block:
    runner: StrategyRunner
    fed_until_utc_ms: int
    events: list[StrategyEvent]


class _Blocks:
    """The blocks worked out last, continued from where they were left."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._kept: OrderedDict[tuple[object, ...], _Block] = OrderedDict()

    def at(
        self,
        store: MarketDataStore,
        config: SessionConfig,
        timeframe: Timeframe,
        number: int,
        until_utc_ms: int,
    ) -> tuple[list[StrategyEvent], list[PendingSwing]]:
        """Block ``number`` as known at ``until_utc_ms``."""
        params = tuple(sorted((config.strategy_params or {}).items()))
        key = (
            store,
            config.dataset_id,
            config.strategy_id,
            config.strategy_version,
            params,
            config.start_utc_ms,
            timeframe,
            number,
        )
        with self._lock:
            block = self._kept.pop(key, None)
            if block is None or block.fed_until_utc_ms > until_utc_ms:
                block = _lead(store, config, timeframe, number * _span(timeframe))
            block.events += strategy.feed(
                block.runner,
                {
                    timeframe: store.read_bars_closed_between(
                        config.dataset_id,
                        timeframe,
                        after_utc_ms=block.fed_until_utc_ms,
                        closed_by_utc_ms=until_utc_ms,
                    )
                }
                if until_utc_ms > block.fed_until_utc_ms
                else {},
            )
            block.fed_until_utc_ms = until_utc_ms
            self._kept[key] = block
            while len(self._kept) > _BLOCKS_KEPT:
                self._kept.popitem(last=False)
            return list(block.events), block.runner.pending_swings()


_blocks = _Blocks()


def _span(timeframe: Timeframe) -> int:
    return BLOCK_BARS * timeframe.duration_ms


def _lead(
    store: MarketDataStore, config: SessionConfig, timeframe: Timeframe, edge_utc_ms: int
) -> _Block:
    """A block with nothing but the bars before it read."""
    runner = strategy.build(config, None, timeframe)
    bars = store.read_bars(
        config.dataset_id, timeframe, closed_by_utc_ms=edge_utc_ms, limit=LEAD_BARS
    )
    strategy.feed(runner, {timeframe: bars})
    return _Block(runner, edge_utc_ms, [])


def between(
    store: MarketDataStore,
    config: SessionConfig,
    timeframe: Timeframe,
    after_utc_ms: int,
    by_utc_ms: int,
) -> Structure:
    """What became known in ``(after_utc_ms, by_utc_ms]``. The caller sees to it that
    ``by_utc_ms`` is not past the session's cursor."""
    if by_utc_ms - after_utc_ms > MAX_BARS * timeframe.duration_ms:
        raise Invalid(f"一次最多查詢 {MAX_BARS} 根 K 線的範圍。", code="RANGE_TOO_LONG")
    span = _span(timeframe)
    events: list[StrategyEvent] = []
    pending: list[PendingSwing] = []
    # A block holds what became known after its first edge and up to its last one.
    for number in range(after_utc_ms // span, -(-by_utc_ms // span)):
        found, pending = _blocks.at(
            store, config, timeframe, number, min((number + 1) * span, by_utc_ms)
        )
        events += [e for e in found if after_utc_ms < e.detected_at_utc_ms <= by_utc_ms]
    first_tick = require_data(config, store).coverage.first_tick_utc_ms
    return Structure(timeframe, after_utc_ms, by_utc_ms, events, pending, first_tick < after_utc_ms)


@dataclass(frozen=True, slots=True)
class StructureView:
    session: BacktestSession
    spec: InstrumentSpec
    structure: Structure


def view(
    db: Session,
    store: MarketDataStore,
    owner: User,
    session_id: str,
    timeframe: Timeframe,
    after_utc_ms: int,
    by_utc_ms: int,
) -> StructureView:
    """What the session's strategy finds on ``timeframe`` in a stretch of time, as far as
    the session's cursor has come."""
    session = get_session(db, owner, session_id)
    config = session_config(session)
    require_data(config, store)
    if not any_timeframe(config):
        raise Invalid("這個策略只在建立回測時選的時間框架上計算。", code="ONE_TIMEFRAME_ONLY")
    cursor = min(session.cursor_utc_ms, config.end_exclusive_utc_ms)
    by = max(after_utc_ms, min(by_utc_ms, cursor))
    spec = get_instrument(config.symbol, config.instrument_spec_version)
    return StructureView(session, spec, between(store, config, timeframe, after_utc_ms, by))
