"""Timeframes and the bar calendar.

Calendar ``utc-midnight-monday-v1`` (spec 02 §4): bars are UTC aligned, the day
starts at 00:00 UTC, the week starts on Monday 00:00 UTC and 4H bars are cut on
whole hours from midnight. A broker calendar that differs must be added as a new
calendar version, never by editing this one.
"""

from __future__ import annotations

from enum import StrEnum

import numpy as np
from numpy.typing import NDArray

BAR_CALENDAR_ID = "utc-midnight-monday-v1"

MS_MINUTE = 60_000
MS_HOUR = 60 * MS_MINUTE
MS_DAY = 24 * MS_HOUR
MS_WEEK = 7 * MS_DAY
# 1970-01-01 was a Thursday; the first Monday 00:00 UTC is 4 days after the epoch.
_MONDAY_OFFSET_MS = 4 * MS_DAY


class Timeframe(StrEnum):
    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    M30 = "30m"
    H1 = "1H"
    H4 = "4H"
    D1 = "1D"
    W1 = "1W"

    @property
    def duration_ms(self) -> int:
        return _DURATION_MS[self]

    @property
    def rank(self) -> int:
        """Ordering by size; a confirmation timeframe must rank below its anchor."""
        return TIMEFRAMES.index(self)


_DURATION_MS: dict[Timeframe, int] = {
    Timeframe.M1: MS_MINUTE,
    Timeframe.M5: 5 * MS_MINUTE,
    Timeframe.M15: 15 * MS_MINUTE,
    Timeframe.M30: 30 * MS_MINUTE,
    Timeframe.H1: MS_HOUR,
    Timeframe.H4: 4 * MS_HOUR,
    Timeframe.D1: MS_DAY,
    Timeframe.W1: MS_WEEK,
}

TIMEFRAMES: tuple[Timeframe, ...] = tuple(Timeframe)


def bucket_open_ms(ts_utc_ms: int, timeframe: Timeframe) -> int:
    """Open time of the bar that contains ``ts_utc_ms``."""
    if timeframe is Timeframe.W1:
        return (ts_utc_ms - _MONDAY_OFFSET_MS) // MS_WEEK * MS_WEEK + _MONDAY_OFFSET_MS
    duration = timeframe.duration_ms
    return ts_utc_ms // duration * duration


def bucket_open_ms_array(ts_utc_ms: NDArray[np.int64], timeframe: Timeframe) -> NDArray[np.int64]:
    """Vectorised :func:`bucket_open_ms`."""
    if timeframe is Timeframe.W1:
        return (ts_utc_ms - _MONDAY_OFFSET_MS) // MS_WEEK * MS_WEEK + _MONDAY_OFFSET_MS
    duration = timeframe.duration_ms
    return ts_utc_ms // duration * duration
