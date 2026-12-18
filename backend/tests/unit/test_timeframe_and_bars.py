"""T01 — bar calendar and aggregation, checked against hand-computed answers."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from app.domain.market.bars import aggregate_bars, bars_from_ticks
from app.domain.market.timeframe import TIMEFRAMES, Timeframe, bucket_open_ms


def ms(text: str) -> int:
    return int(dt.datetime.fromisoformat(text).replace(tzinfo=dt.UTC).timestamp() * 1000)


def arr(values: list[int]) -> np.ndarray:
    return np.array(values, dtype=np.int64)


def test_eight_timeframes_in_size_order() -> None:
    assert [t.value for t in TIMEFRAMES] == ["1m", "5m", "15m", "30m", "1H", "4H", "1D", "1W"]
    assert all(a.rank < b.rank for a, b in zip(TIMEFRAMES, TIMEFRAMES[1:], strict=False))


@pytest.mark.parametrize(
    ("timeframe", "ts", "expected_open"),
    [
        (Timeframe.M1, "2025-03-05 13:47:59.999", "2025-03-05 13:47:00"),
        (Timeframe.M5, "2025-03-05 13:47:59.999", "2025-03-05 13:45:00"),
        (Timeframe.M15, "2025-03-05 13:47:59.999", "2025-03-05 13:45:00"),
        (Timeframe.M30, "2025-03-05 13:47:59.999", "2025-03-05 13:30:00"),
        (Timeframe.H1, "2025-03-05 13:47:59.999", "2025-03-05 13:00:00"),
        (Timeframe.H4, "2025-03-05 13:47:59.999", "2025-03-05 12:00:00"),
        (Timeframe.H4, "2025-03-05 03:59:59.999", "2025-03-05 00:00:00"),
        (Timeframe.D1, "2025-03-05 23:59:59.999", "2025-03-05 00:00:00"),
        (Timeframe.D1, "2025-03-06 00:00:00.000", "2025-03-06 00:00:00"),
        # 2025-03-05 is a Wednesday; its week opens Monday 2025-03-03 00:00 UTC.
        (Timeframe.W1, "2025-03-05 13:47:00", "2025-03-03 00:00:00"),
        # Sunday belongs to the week that opened the previous Monday.
        (Timeframe.W1, "2025-03-09 22:05:00", "2025-03-03 00:00:00"),
        (Timeframe.W1, "2025-03-10 00:00:00", "2025-03-10 00:00:00"),
        # Month and year boundaries do not affect week alignment.
        (Timeframe.W1, "2025-01-01 10:00:00", "2024-12-30 00:00:00"),
    ],
)
def test_bucket_open(timeframe: Timeframe, ts: str, expected_open: str) -> None:
    assert bucket_open_ms(ms(ts), timeframe) == ms(expected_open)


def test_one_minute_bars_from_ticks() -> None:
    ts = arr(
        [
            ms("2025-03-03 00:00:00.000"),
            ms("2025-03-03 00:00:10.500"),
            ms("2025-03-03 00:00:59.999"),
            ms("2025-03-03 00:01:00.000"),  # exactly on the boundary: belongs to the new bar
            ms("2025-03-03 00:03:30.000"),  # minute 00:02 has no tick: no bar is created
        ]
    )
    bid = arr([100, 105, 98, 99, 120])
    bars = bars_from_ticks(ts, bid)
    assert bars.open_ms.tolist() == [
        ms("2025-03-03 00:00:00"),
        ms("2025-03-03 00:01:00"),
        ms("2025-03-03 00:03:00"),
    ]
    assert bars.open.tolist() == [100, 99, 120]
    assert bars.high.tolist() == [105, 99, 120]
    assert bars.low.tolist() == [98, 99, 120]
    assert bars.close.tolist() == [98, 99, 120]
    assert bars.tick_count.tolist() == [3, 1, 1]
    assert bars.close_ms.tolist() == [o + 60_000 for o in bars.open_ms.tolist()]


def test_same_timestamp_ticks_keep_source_order() -> None:
    t = ms("2025-03-03 00:00:30")
    bars = bars_from_ticks(arr([t, t, t]), arr([100, 90, 95]))
    # Open is the first tick in source order and close is the last.
    assert (bars.open[0], bars.high[0], bars.low[0], bars.close[0]) == (100, 100, 90, 95)


def test_unordered_ticks_are_rejected() -> None:
    with pytest.raises(ValueError, match="ordered"):
        bars_from_ticks(arr([2000, 1000]), arr([1, 2]))


def test_empty_input_gives_no_bars() -> None:
    bars = bars_from_ticks(arr([]), arr([]))
    assert len(bars) == 0
    assert len(aggregate_bars(bars, Timeframe.H1)) == 0


def test_higher_timeframes_equal_direct_tick_aggregation() -> None:
    """Aggregating 1m bars must equal aggregating the ticks directly, for every timeframe."""
    rng = np.random.default_rng(7)
    start = ms("2025-02-27 00:00:00")  # Thursday; three weeks spanning a month boundary
    ts = np.sort(start + rng.integers(0, 21 * 86_400_000, 50_000)).astype(np.int64)
    # Drop the weekends so closed periods are represented.
    weekday = ((ts // 86_400_000) + 3) % 7
    keep = weekday < 5
    ts = ts[keep]
    bid = (100_000 + np.cumsum(rng.integers(-5, 6, ts.shape[0]))).astype(np.int64)
    m1 = bars_from_ticks(ts, bid)
    for timeframe in TIMEFRAMES[1:]:
        via_m1 = aggregate_bars(m1, timeframe)
        direct = bars_from_ticks(ts, bid, timeframe)
        for field in ("open_ms", "open", "high", "low", "close", "tick_count"):
            assert getattr(via_m1, field).tolist() == getattr(direct, field).tolist(), (
                timeframe,
                field,
            )
        assert int(via_m1.tick_count.sum()) == ts.shape[0]


def test_closed_market_creates_no_bars() -> None:
    # Friday 21:59 then Sunday 22:05: no Saturday bar on any timeframe below 1W.
    ts = arr([ms("2025-03-07 21:59:00"), ms("2025-03-09 22:05:00")])
    m1 = bars_from_ticks(ts, arr([100, 110]))
    daily = aggregate_bars(m1, Timeframe.D1)
    assert daily.open_ms.tolist() == [ms("2025-03-07 00:00:00"), ms("2025-03-09 00:00:00")]
    weekly = aggregate_bars(m1, Timeframe.W1)
    assert weekly.open_ms.tolist() == [ms("2025-03-03 00:00:00")]
    assert (weekly.open[0], weekly.close[0], weekly.tick_count[0]) == (100, 110, 2)


def test_cannot_aggregate_downwards() -> None:
    m1 = bars_from_ticks(arr([0]), arr([1]))
    h1 = aggregate_bars(m1, Timeframe.H1)
    with pytest.raises(ValueError):
        aggregate_bars(h1, Timeframe.M5)
