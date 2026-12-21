"""Deterministic SYNTHETIC tick generator.

This is NOT market data. It produces a plausible-looking Bid/Ask tick stream so
the platform can be engineered and tested before licensed data is available
(blocker B1). The same parameters always produce byte-identical output.

Output is a CSV in the Exness tick-history layout so the real importer is
exercised end to end.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.csv as pacsv
from numpy.typing import NDArray

from app.domain.market.instrument import get_instrument
from app.domain.market.timeframe import MS_MINUTE

GENERATOR_VERSION = "synthetic-v1"


@dataclass(frozen=True, slots=True)
class SyntheticProfile:
    symbol: str
    seed: int
    start_price: float
    ticks_per_minute: float  # average during a normal-activity minute
    minute_volatility: float  # relative stdev of a 1-minute return at activity 1.0
    base_spread_points: float
    daily_break_utc_hour: int | None  # one closed hour per day, or None


PROFILES: dict[str, SyntheticProfile] = {
    "EURUSD": SyntheticProfile("EURUSD", 20250301, 1.04000, 55.0, 1.2e-4, 8.0, None),
    "XAUUSD": SyntheticProfile("XAUUSD", 20250302, 2860.000, 110.0, 3.0e-4, 160.0, 22),
    # The generated calendar closes at weekends for every symbol, the round-the-clock
    # ones included: these only feed tests.
    "BTCUSD": SyntheticProfile("BTCUSD", 20250303, 85000.00, 60.0, 4.0e-4, 1260.0, None),
    "ETHUSD": SyntheticProfile("ETHUSD", 20250304, 2400.00, 50.0, 5.0e-4, 98.0, None),
    "XRPUSD": SyntheticProfile("XRPUSD", 20250305, 1.60000, 60.0, 6.0e-4, 700.0, None),
    "LTCUSD": SyntheticProfile("LTCUSD", 20250306, 58.00, 20.0, 6.0e-4, 126.0, None),
    "SOLUSD": SyntheticProfile("SOLUSD", 20250307, 105.0000, 60.0, 7.0e-4, 4200.0, None),
    "USTEC": SyntheticProfile("USTEC", 20250308, 25000.00, 100.0, 3.0e-4, 150.0, 22),
    "US500": SyntheticProfile("US500", 20250309, 6900.00, 60.0, 2.0e-4, 50.0, 22),
    "USOIL": SyntheticProfile("USOIL", 20250310, 63.000, 30.0, 5.0e-4, 13.0, 22),
}

# Relative activity by UTC hour: quiet Asia, busy London, busiest London/NY overlap.
_ACTIVITY_BY_HOUR = np.array(
    [0.45, 0.45, 0.5, 0.5, 0.55, 0.6, 0.8, 1.2, 1.4, 1.3, 1.2, 1.2,
     1.5, 1.8, 1.9, 1.7, 1.4, 1.1, 0.9, 0.8, 0.7, 0.5, 0.35, 0.4]
)  # fmt: skip


def _market_open(
    minute_start_ms: NDArray[np.int64], profile: SyntheticProfile
) -> NDArray[np.bool_]:
    """Synthetic trading calendar: closed Fri 22:00 UTC → Sun 22:00 UTC."""
    minutes = minute_start_ms // MS_MINUTE
    minute_of_week = (minutes + 3 * 1440) % (7 * 1440)  # 0 = Monday 00:00 UTC
    hour_of_day = (minutes // 60) % 24
    friday_close = 4 * 1440 + 22 * 60
    sunday_open = 6 * 1440 + 22 * 60
    open_ = (minute_of_week < friday_close) | (minute_of_week >= sunday_open)
    if profile.daily_break_utc_hour is not None:
        open_ &= hour_of_day != profile.daily_break_utc_hour
    return open_


def generate_ticks(
    symbol: str, start: dt.date, end_exclusive: dt.date
) -> tuple[NDArray[np.int64], NDArray[np.int64], NDArray[np.int64]]:
    """Return (ts_utc_ms, bid_points, ask_points) for ``[start, end_exclusive)``."""
    profile = PROFILES[symbol]
    spec = get_instrument(symbol)
    rng = np.random.default_rng(profile.seed)

    start_ms = int(
        dt.datetime(start.year, start.month, start.day, tzinfo=dt.UTC).timestamp() * 1000
    )
    end_ms = int(
        dt.datetime(
            end_exclusive.year, end_exclusive.month, end_exclusive.day, tzinfo=dt.UTC
        ).timestamp()
        * 1000
    )
    all_minutes = np.arange(start_ms, end_ms, MS_MINUTE, dtype=np.int64)
    minutes = all_minutes[_market_open(all_minutes, profile)]
    n_min = minutes.shape[0]
    activity = _ACTIVITY_BY_HOUR[(minutes // (60 * MS_MINUTE)) % 24]

    # Slow volatility regime (AR(1) on log-vol) and a drift regime that flips every few hours,
    # so the series forms trends, pullbacks and swing structure instead of pure noise.
    log_vol = np.empty(n_min)
    shocks = np.asarray(rng.normal(0.0, 0.03, n_min), dtype=np.float64)
    level = 0.0
    for i in range(n_min):
        level = 0.995 * level + float(shocks[i])
        log_vol[i] = level
    vol = profile.minute_volatility * np.sqrt(activity) * np.exp(log_vol)

    drift = np.empty(n_min)
    i = 0
    while i < n_min:
        length = int(rng.integers(120, 900))
        drift[i : i + length] = rng.normal(0.0, 0.05)
        i += length
    minute_drift = drift * vol

    counts = rng.poisson(profile.ticks_per_minute * activity).astype(np.int64)
    counts = np.maximum(counts, 1)
    total = int(counts.sum())
    minute_idx = np.repeat(np.arange(n_min), counts)

    ts = np.sort(minutes[minute_idx] + rng.integers(0, MS_MINUTE, total))

    tick_sigma = (vol / np.sqrt(counts))[minute_idx]
    tick_drift = (minute_drift / counts)[minute_idx]
    returns = rng.normal(tick_drift, tick_sigma)
    # Weekend / break reopen: a gap proportional to how long the market was closed.
    first_of_minute = np.concatenate(([0], np.cumsum(counts)[:-1]))
    closed_minutes = np.concatenate(([0], np.diff(minutes) // MS_MINUTE - 1))
    reopen = closed_minutes > 0
    returns[first_of_minute[reopen]] += rng.normal(
        0.0, profile.minute_volatility * np.sqrt(np.minimum(closed_minutes[reopen], 600)) * 0.35
    )
    mid = profile.start_price * np.exp(np.cumsum(returns))

    tick = float(spec.tick_size)
    spread_scale = (1.0 / np.sqrt(activity))[minute_idx]
    spread_scale = np.where(reopen[minute_idx], spread_scale * 3.0, spread_scale)
    spread = np.maximum(
        1, np.rint(profile.base_spread_points * spread_scale * rng.lognormal(0.0, 0.18, total))
    ).astype(np.int64)
    bid = np.rint(mid / tick).astype(np.int64) - spread // 2
    ask = bid + spread
    return ts.astype(np.int64), bid, ask


def write_csv(
    path: Path,
    symbol: str,
    ts_utc_ms: NDArray[np.int64],
    bid: NDArray[np.int64],
    ask: NDArray[np.int64],
) -> None:
    """Write ticks as an Exness-layout CSV (``.csv`` or ``.csv.gz`` by suffix)."""
    spec = get_instrument(symbol)
    divisor = 10**spec.price_digits
    count = ts_utc_ms.shape[0]
    table = pa.table(
        {
            "Exness": pa.array(["SYNTHETIC"] * count, pa.string()),
            "Symbol": pa.array([symbol] * count, pa.string()),
            "Timestamp": pa.array(ts_utc_ms, pa.timestamp("ms", tz="UTC")),
            # Correctly rounded division; the shortest round-trip repr is the exact decimal.
            "Bid": pa.array(np.round(bid / divisor, spec.price_digits), pa.float64()),
            "Ask": pa.array(np.round(ask / divisor, spec.price_digits), pa.float64()),
        }
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".gz":
        with pa.CompressedOutputStream(str(path), "gzip") as sink:
            pacsv.write_csv(table, sink)
    else:
        pacsv.write_csv(table, path)
