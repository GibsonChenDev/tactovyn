"""Bar aggregation.

1m bars are built from Bid ticks; every higher timeframe is built from 1m bars
(spec 02 §4). No bar is created for a bucket without ticks, so closed-market
periods never produce candles. Prices are integer tick units throughout.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from app.domain.market.timeframe import Timeframe, bucket_open_ms_array

I64 = NDArray[np.int64]


@dataclass(frozen=True, slots=True)
class BarFrame:
    """Columnar bars of one timeframe, ordered by ``open_ms``."""

    timeframe: Timeframe
    open_ms: I64
    open: I64
    high: I64
    low: I64
    close: I64
    tick_count: I64

    def __len__(self) -> int:
        return int(self.open_ms.shape[0])

    @property
    def close_ms(self) -> I64:
        """Bucket end. For 1W/1D this is the calendar end, not the last tick."""
        return self.open_ms + self.timeframe.duration_ms


def _group_starts(buckets: I64) -> NDArray[np.intp]:
    """Start index of each run of equal values in a non-decreasing array."""
    if buckets.shape[0] == 0:
        return np.empty(0, dtype=np.intp)
    change = np.flatnonzero(buckets[1:] != buckets[:-1]) + 1
    return np.concatenate((np.zeros(1, dtype=np.intp), change))


def bars_from_ticks(ts_utc_ms: I64, bid: I64, timeframe: Timeframe = Timeframe.M1) -> BarFrame:
    """Aggregate Bid ticks, already in ``(ts_utc_ms, source_sequence)`` order."""
    if ts_utc_ms.shape != bid.shape:
        raise ValueError("ts and bid must have the same length")
    if ts_utc_ms.shape[0] > 1 and bool(np.any(ts_utc_ms[1:] < ts_utc_ms[:-1])):
        raise ValueError("ticks must be ordered by time")
    buckets = bucket_open_ms_array(ts_utc_ms, timeframe)
    starts = _group_starts(buckets)
    if starts.shape[0] == 0:
        empty = np.empty(0, dtype=np.int64)
        return BarFrame(timeframe, empty, empty, empty, empty, empty, empty)
    ends = np.concatenate((starts[1:], np.array([bid.shape[0]], dtype=np.intp)))
    return BarFrame(
        timeframe=timeframe,
        open_ms=buckets[starts],
        open=bid[starts],
        high=np.maximum.reduceat(bid, starts),
        low=np.minimum.reduceat(bid, starts),
        close=bid[ends - 1],
        tick_count=(ends - starts).astype(np.int64),
    )


def aggregate_bars(source: BarFrame, timeframe: Timeframe) -> BarFrame:
    """Aggregate bars of a smaller timeframe into ``timeframe``."""
    if timeframe.rank <= source.timeframe.rank:
        raise ValueError(f"cannot aggregate {source.timeframe} into {timeframe}")
    buckets = bucket_open_ms_array(source.open_ms, timeframe)
    starts = _group_starts(buckets)
    if starts.shape[0] == 0:
        empty = np.empty(0, dtype=np.int64)
        return BarFrame(timeframe, empty, empty, empty, empty, empty, empty)
    ends = np.concatenate((starts[1:], np.array([len(source)], dtype=np.intp)))
    return BarFrame(
        timeframe=timeframe,
        open_ms=buckets[starts],
        open=source.open[starts],
        high=np.maximum.reduceat(source.high, starts),
        low=np.minimum.reduceat(source.low, starts),
        close=source.close[ends - 1],
        tick_count=np.add.reduceat(source.tick_count, starts),
    )
