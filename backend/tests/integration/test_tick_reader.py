"""Reading ticks: exact half-open ranges and the last known quote, across row groups."""

from __future__ import annotations

import random
import shutil
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import pytest

from app.infrastructure.marketdata.reader import MarketDataStore
from tests.integration.support import EURUSD


@pytest.fixture(scope="module")
def store_and_ticks(
    market_root: Path, tmp_path_factory: pytest.TempPathFactory
) -> tuple[MarketDataStore, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """The synthetic dataset rewritten into many small row groups, plus all of its ticks."""
    root = tmp_path_factory.mktemp("small-groups")
    shutil.copytree(market_root / EURUSD, root / EURUSD)
    files = sorted((root / EURUSD / "ticks").glob("*/*/ticks.parquet"))
    tables = []
    for path in files:
        table = pq.read_table(path, columns=["ts_utc_ms", "seq", "bid", "ask"])
        pq.write_table(table, path, row_group_size=3_000)
        assert pq.ParquetFile(path).metadata.num_row_groups > 10
        tables.append(table)
    columns = [
        np.concatenate([t.column(name).to_numpy() for t in tables])
        for name in ("ts_utc_ms", "seq", "bid", "ask")
    ]
    assert (np.diff(columns[0]) >= 0).all()
    return MarketDataStore(root), *columns


def test_ranges_are_half_open_and_complete(
    store_and_ticks: tuple[MarketDataStore, np.ndarray, np.ndarray, np.ndarray, np.ndarray],
) -> None:
    store, ts, seq, bid, ask = store_and_ticks
    rng = random.Random(7)
    first, last = int(ts[0]), int(ts[-1])
    windows = [(first - 5_000, last + 5_000), (first, first), (last, last + 1)]
    for _ in range(300):
        start = rng.randint(first - 60_000, last)
        windows.append((start, start + rng.choice([1, 60_000, 3_600_000, 86_400_000])))
    # Windows that start or end exactly on a tick, where an off-by-one would show.
    for i in rng.sample(range(1, len(ts) - 1), 200):
        windows.append((int(ts[i]), int(ts[i + 1])))
        windows.append((int(ts[i - 1]) + 1, int(ts[i]) + 1))
    for start, stop in windows:
        batch = store.read_ticks(EURUSD, from_utc_ms=start, before_utc_ms=stop)
        keep = (ts >= start) & (ts < stop)
        assert np.array_equal(batch.ts_utc_ms, ts[keep])
        assert np.array_equal(batch.seq, seq[keep])
        assert np.array_equal(batch.bid, bid[keep])
        assert np.array_equal(batch.ask, ask[keep])


def test_consecutive_ranges_cover_every_tick_once(
    store_and_ticks: tuple[MarketDataStore, np.ndarray, np.ndarray, np.ndarray, np.ndarray],
) -> None:
    store, ts, seq, *_ = store_and_ticks
    cursor, seen = int(ts[0]) - 1, []
    rng = random.Random(3)
    while cursor <= int(ts[-1]):
        stop = cursor + rng.choice([60_000, 300_000, 3_600_000, 14_400_000])
        seen.append(store.read_ticks(EURUSD, from_utc_ms=cursor, before_utc_ms=stop).seq)
        cursor = stop
    assert np.array_equal(np.concatenate(seen), seq)


def test_last_tick_before_is_strictly_before(
    store_and_ticks: tuple[MarketDataStore, np.ndarray, np.ndarray, np.ndarray, np.ndarray],
) -> None:
    store, ts, seq, bid, ask = store_and_ticks
    assert store.last_tick_before(EURUSD, int(ts[0])) is None
    rng = random.Random(11)
    moments = [int(ts[i]) + d for i in rng.sample(range(len(ts)), 300) for d in (0, 1)]
    moments += [int(ts[-1]) + 10**9]
    for moment in moments:
        i = int(np.searchsorted(ts, moment, side="left")) - 1
        row = store.last_tick_before(EURUSD, moment)
        assert row is not None and row.ts_utc_ms < moment
        assert (row.ts_utc_ms, row.seq, row.bid, row.ask) == (
            int(ts[i]),
            int(seq[i]),
            int(bid[i]),
            int(ask[i]),
        )
