"""A series of monthly datasets reads exactly like the same months imported as one."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pytest

from app.domain.market.timeframe import TIMEFRAMES, Timeframe
from app.infrastructure.marketdata.importer import DatasetImportError, ImportRequest, import_dataset
from app.infrastructure.marketdata.reader import MarketDataStore
from app.infrastructure.marketdata.synthetic import generate_ticks, write_csv

# 2025-04-30 is a Wednesday: the week of 04-28 is split between April and May.
FIRST, END = dt.date(2025, 4, 14), dt.date(2025, 5, 10)
BOUNDARY_MS = int(dt.datetime(2025, 5, 1, tzinfo=dt.UTC).timestamp() * 1000)
# A five-hour outage across the month boundary: neither month alone can see it.
OUTAGE = (BOUNDARY_MS - 2 * 3_600_000, BOUNDARY_MS + 3 * 3_600_000)


def _request(root: Path, dataset_id: str, files: tuple[Path, ...], month: tuple[int, int] | None):
    return ImportRequest(
        dataset_id=dataset_id,
        label=dataset_id,
        symbol="EURUSD",
        provider="test",
        quote_group="test",
        synthetic=True,
        permission_status="SYNTHETIC_NO_LICENSE_REQUIRED",
        source_files=files,
        output_root=root,
        month=month,
    )


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> MarketDataStore:
    tmp = tmp_path_factory.mktemp("series")
    ts, bid, ask = generate_ticks("EURUSD", FIRST, END)
    keep = (ts < OUTAGE[0]) | (ts >= OUTAGE[1])
    ts, bid, ask = ts[keep], bid[keep], ask[keep]
    april, may = tmp / "src" / "april.csv", tmp / "src" / "may.csv"
    in_april = ts < BOUNDARY_MS
    write_csv(april, "EURUSD", ts[in_april], bid[in_april], ask[in_april])
    write_csv(may, "EURUSD", ts[~in_april], bid[~in_april], ask[~in_april])
    root = tmp / "market"
    import_dataset(_request(root, "whole-eurusd-202504-202505", (april, may), None))
    import_dataset(_request(root, "test-eurusd-202504", (april,), (2025, 4)))
    import_dataset(_request(root, "test-eurusd-202505", (may,), (2025, 5)))
    with pytest.raises(DatasetImportError, match="outside 2025-04"):
        import_dataset(_request(root, "test-eurusd-bad", (may,), (2025, 4)))
    return MarketDataStore(root)


WHOLE, SERIES = "whole-eurusd-202504-202505", "test-eurusd@202504-202505"


def test_the_series_describes_the_same_data(store: MarketDataStore) -> None:
    whole, series = store.get_dataset(WHOLE), store.get_dataset(SERIES)
    assert whole is not None and series is not None
    assert series.coverage == whole.coverage
    assert series.gaps == whole.gaps
    seam = [g for g in series.gaps if g.start_utc_ms < BOUNDARY_MS < g.end_utc_ms]
    assert [g.kind for g in seam] == ["unexpected"]
    assert series.quality.tick_count == whole.quality.tick_count
    assert series.content_hash() != whole.content_hash()
    assert store.get_dataset("test-eurusd@202503-202505") is None  # March is not here
    # A series is read, never listed: the list shows what was imported.
    assert sorted(m.id for m in store.list_datasets()) == sorted(
        [WHOLE, "test-eurusd-202504", "test-eurusd-202505"]
    )


@pytest.mark.parametrize("timeframe", TIMEFRAMES)
def test_every_bar_is_the_same(store: MarketDataStore, timeframe: Timeframe) -> None:
    whole = store.read_bars(WHOLE, timeframe, limit=10**6)
    series = store.read_bars(SERIES, timeframe, limit=10**6)
    assert series == whole
    if timeframe is Timeframe.W1:
        split = [b for b in series if b.open_utc_ms < BOUNDARY_MS < b.close_utc_ms]
        assert len(split) == 1 and split[0].status == "INCOMPLETE"


def test_windowed_reads_are_the_same(store: MarketDataStore) -> None:
    for timeframe in (Timeframe.M1, Timeframe.H4, Timeframe.W1):
        for cut in (BOUNDARY_MS - 86_400_000, BOUNDARY_MS, BOUNDARY_MS + 3 * 86_400_000):
            assert store.read_bars(SERIES, timeframe, closed_by_utc_ms=cut, limit=50) == (
                store.read_bars(WHOLE, timeframe, closed_by_utc_ms=cut, limit=50)
            )
            assert store.bar_closes_after(SERIES, timeframe, cut, 20) == store.bar_closes_after(
                WHOLE, timeframe, cut, 20
            )
            assert store.count_bars_closed_by(SERIES, timeframe, cut) == (
                store.count_bars_closed_by(WHOLE, timeframe, cut)
            )
            assert store.read_partial_bar(SERIES, timeframe, cut + 7 * 60_000) == (
                store.read_partial_bar(WHOLE, timeframe, cut + 7 * 60_000)
            )


def test_every_tick_is_the_same_with_the_same_sequence(store: MarketDataStore) -> None:
    lo, hi = store.get_dataset(WHOLE).coverage.first_tick_utc_ms, BOUNDARY_MS * 2  # type: ignore[union-attr]
    whole = store.read_ticks(WHOLE, from_utc_ms=lo, before_utc_ms=hi)
    series = store.read_ticks(SERIES, from_utc_ms=lo, before_utc_ms=hi)
    for column in ("ts_utc_ms", "seq", "bid", "ask"):
        assert np.array_equal(getattr(series, column), getattr(whole, column))
    for at in (BOUNDARY_MS, OUTAGE[1] + 1, BOUNDARY_MS + 86_400_000):
        assert store.last_tick_before(SERIES, at) == store.last_tick_before(WHOLE, at)
