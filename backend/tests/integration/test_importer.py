"""T01 — importer contract: validation, ordering, gaps, hashes, immutability."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import pytest

from app.domain.market.timeframe import TIMEFRAMES, Timeframe
from app.infrastructure.marketdata.importer import DatasetImportError, ImportRequest, import_dataset
from app.infrastructure.marketdata.manifest import load_manifest, verify_files
from app.infrastructure.marketdata.reader import MarketDataStore

HEADER = '"Exness","Symbol","Timestamp","Bid","Ask"\n'


def write_csv(path: Path, rows: list[tuple[str, str, str]]) -> Path:
    body = "".join(f'"t","EURUSD","{ts}",{bid},{ask}\n' for ts, bid, ask in rows)
    path.write_text(HEADER + body)
    return path


def request(
    tmp_path: Path, *files: Path, dataset_id: str = "ds1", **overrides: object
) -> ImportRequest:
    values: dict[str, object] = {
        "dataset_id": dataset_id,
        "label": "test",
        "symbol": "EURUSD",
        "provider": "test",
        "quote_group": "test",
        "synthetic": True,
        "permission_status": "SYNTHETIC_NO_LICENSE_REQUIRED",
        "source_files": files,
        "output_root": tmp_path / "market",
    }
    values.update(overrides)
    return ImportRequest(**values)  # type: ignore[arg-type]


ROWS = [
    ("2025-03-03 00:00:00.100Z", "1.10000", "1.10008"),
    ("2025-03-03 00:00:00.100Z", "1.09990", "1.09999"),  # same ms: source order is kept
    ("2025-03-03 00:00:30.000Z", "1.10020", "1.10027"),
    ("2025-03-03 00:01:05.000Z", "1.1001", "1.10017"),  # short decimal form
    ("2025-03-03 00:59:59.999Z", "1.10050", "1.10058"),  # 58-minute silence: unexpected gap
    ("2025-03-03 01:00:00.000Z", "1.10040", "1.10047"),
]


def test_import_writes_exact_ticks_bars_and_manifest(tmp_path: Path) -> None:
    manifest = import_dataset(request(tmp_path, write_csv(tmp_path / "a.csv", ROWS)))
    dataset_dir = tmp_path / "market" / "ds1"

    ticks = pq.read_table(dataset_dir / "ticks/year=2025/month=03/ticks.parquet").to_pydict()
    assert ticks["bid"] == [110000, 109990, 110020, 110010, 110050, 110040]
    assert ticks["ask"] == [110008, 109999, 110027, 110017, 110058, 110047]
    assert ticks["seq"] == [0, 1, 2, 3, 4, 5]
    assert ticks["ts_utc_ms"][0] == ticks["ts_utc_ms"][1] == 1740960000100

    m1 = pq.read_table(dataset_dir / "bars/timeframe=1m/bars.parquet").to_pylist()
    assert [(b["open"], b["high"], b["low"], b["close"], b["tick_count"]) for b in m1] == [
        (110000, 110020, 109990, 110020, 3),
        (110010, 110010, 110010, 110010, 1),
        (110050, 110050, 110050, 110050, 1),
        (110040, 110040, 110040, 110040, 1),
    ]
    h1 = pq.read_table(dataset_dir / "bars/timeframe=1H/bars.parquet").to_pylist()
    assert [(b["open"], b["high"], b["low"], b["close"], b["tick_count"]) for b in h1] == [
        (110000, 110050, 109990, 110050, 5),
        (110040, 110040, 110040, 110040, 1),
    ]
    assert h1[0]["close_utc_ms"] - h1[0]["open_utc_ms"] == 3_600_000
    for timeframe in TIMEFRAMES:
        assert (dataset_dir / f"bars/timeframe={timeframe.value}/bars.parquet").is_file()

    assert manifest.quality.tick_count == 6
    assert manifest.quality.same_timestamp_ticks == 1
    assert manifest.quality.exact_repeat_rows == 0
    assert manifest.coverage.first_tick_utc_ms == 1740960000100
    assert manifest.source_timezone == "UTC"
    assert manifest.synthetic is True


def test_unexpected_gap_is_reported_and_marks_bars_incomplete(tmp_path: Path) -> None:
    manifest = import_dataset(request(tmp_path, write_csv(tmp_path / "a.csv", ROWS)))
    assert [(g.kind, g.minutes) for g in manifest.gaps] == [("unexpected", 58.92)]
    assert manifest.quality.unexpected_gap_count == 1
    dataset_dir = tmp_path / "market" / "ds1"
    h1 = pq.read_table(dataset_dir / "bars/timeframe=1H/bars.parquet").to_pylist()
    # The gap lies inside the 00:00 hour, not the 01:00 hour.
    assert [b["status"] for b in h1] == ["INCOMPLETE", "COMPLETE"]
    m1 = pq.read_table(dataset_dir / "bars/timeframe=1m/bars.parquet").to_pylist()
    assert [b["status"] for b in m1] == ["COMPLETE", "INCOMPLETE", "INCOMPLETE", "COMPLETE"]


def test_weekend_and_daily_break_are_known_closures(tmp_path: Path) -> None:
    rows = [
        ("2025-03-07 21:59:59.000Z", "1.10000", "1.10008"),  # Friday
        ("2025-03-09 22:00:01.000Z", "1.10100", "1.10130"),  # Sunday
        ("2025-03-10 21:59:58.000Z", "1.10100", "1.10110"),
        ("2025-03-10 23:00:02.000Z", "1.10100", "1.10110"),  # one-hour rollover break
    ]
    manifest = import_dataset(request(tmp_path, write_csv(tmp_path / "a.csv", rows)))
    assert [g.kind for g in manifest.gaps] == ["weekend", "unexpected", "daily_break"]
    # The 24h silence on Monday is not a known closure and must not be hidden.
    assert manifest.quality.unexpected_gap_count == 1


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([("2025-03-03 00:00:00.000Z", "1.10010", "1.10000")], "ask < bid"),
        ([("2025-03-03 00:00:00.000Z", "0", "1.10000")], "non-positive"),
        ([("2025-03-03 00:00:00.000Z", "-1.1", "1.10000")], "non-positive"),
        ([("2025-03-03 00:00:00.000Z", "1.100001", "1.10010")], "tick grid"),
        ([("2025-03-03 00:00:00.000", "1.10000", "1.10010")], "explicit UTC"),
        ([("not a time Z", "1.10000", "1.10010")], "bad timestamp"),
        ([("2025-03-03 00:00:00.000Z", "abc", "1.10010")], "not a number"),
        ([("2025-03-03 00:00:00.000Z", "1.100004", "1.10010")], "tick grid"),
    ],
)
def test_invalid_source_is_rejected_and_nothing_is_written(
    tmp_path: Path, rows: list[tuple[str, str, str]], message: str
) -> None:
    with pytest.raises(DatasetImportError, match=message):
        import_dataset(request(tmp_path, write_csv(tmp_path / "bad.csv", rows)))
    assert not (tmp_path / "market" / "ds1").exists()


def test_overlapping_source_files_are_rejected(tmp_path: Path) -> None:
    a = write_csv(tmp_path / "a.csv", ROWS[:4])
    b = write_csv(tmp_path / "b.csv", ROWS[2:])
    with pytest.raises(DatasetImportError, match="overlap"):
        import_dataset(request(tmp_path, a, b))


def test_multiple_files_are_ordered_by_time_not_by_argument_order(tmp_path: Path) -> None:
    first = write_csv(tmp_path / "first.csv", ROWS[:3])
    second = write_csv(tmp_path / "second.csv", ROWS[3:])
    manifest = import_dataset(request(tmp_path, second, first))
    ticks = pq.read_table(
        tmp_path / "market/ds1/ticks/year=2025/month=03/ticks.parquet"
    ).to_pydict()
    assert ticks["bid"] == [110000, 109990, 110020, 110010, 110050, 110040]
    assert manifest.quality.reordered_rows == 0


def test_out_of_order_rows_are_stably_sorted_and_counted(tmp_path: Path) -> None:
    rows = [ROWS[2], ROWS[0], ROWS[1]]
    manifest = import_dataset(request(tmp_path, write_csv(tmp_path / "a.csv", rows)))
    ticks = pq.read_table(
        tmp_path / "market/ds1/ticks/year=2025/month=03/ticks.parquet"
    ).to_pydict()
    assert ticks["bid"] == [110000, 109990, 110020]
    assert manifest.quality.reordered_rows == 3


def test_dataset_is_immutable_and_hash_verified(tmp_path: Path) -> None:
    source = write_csv(tmp_path / "a.csv", ROWS)
    first = import_dataset(request(tmp_path, source))
    with pytest.raises(DatasetImportError, match="immutable"):
        import_dataset(request(tmp_path, source))

    # Same input under another id gives identical content: the import is deterministic.
    second = import_dataset(request(tmp_path, source, dataset_id="ds2"))
    assert first.content_hash() == second.content_hash()

    dataset_dir = tmp_path / "market" / "ds1"
    assert verify_files(dataset_dir, load_manifest(dataset_dir)) == []
    target = dataset_dir / "bars/timeframe=1m/bars.parquet"
    target.write_bytes(target.read_bytes() + b"x")
    assert verify_files(dataset_dir, load_manifest(dataset_dir)) == [
        "hash mismatch: bars/timeframe=1m/bars.parquet"
    ]


def test_real_data_cannot_claim_synthetic_permission(tmp_path: Path) -> None:
    with pytest.raises(DatasetImportError, match="synthetic permission"):
        import_dataset(request(tmp_path, write_csv(tmp_path / "a.csv", ROWS), synthetic=False))


def test_month_partitions(tmp_path: Path) -> None:
    rows = [
        ("2025-02-28 23:59:59.999Z", "1.10000", "1.10008"),
        ("2025-03-01 00:00:00.000Z", "1.10001", "1.10009"),
    ]
    import_dataset(request(tmp_path, write_csv(tmp_path / "a.csv", rows)))
    root = tmp_path / "market/ds1/ticks"
    assert pq.read_table(root / "year=2025/month=02/ticks.parquet").num_rows == 1
    assert pq.read_table(root / "year=2025/month=03/ticks.parquet").num_rows == 1


def test_reader_pages_backwards(tmp_path: Path) -> None:
    import_dataset(request(tmp_path, write_csv(tmp_path / "a.csv", ROWS)))
    store = MarketDataStore(tmp_path / "market")
    assert [m.id for m in store.list_datasets("EURUSD")] == ["ds1"]
    assert store.list_datasets("XAUUSD") == []
    all_bars = store.read_bars("ds1", Timeframe.M1)
    assert [b.open for b in all_bars] == [110000, 110010, 110050, 110040]
    last_two = store.read_bars("ds1", Timeframe.M1, limit=2)
    assert [b.open for b in last_two] == [110050, 110040]
    earlier = store.read_bars("ds1", Timeframe.M1, before_utc_ms=last_two[0].open_utc_ms, limit=2)
    assert [b.open for b in earlier] == [110000, 110010]


def test_zip_with_one_csv_is_imported(tmp_path: Path) -> None:
    """Exness offers each month as a zip that contains one CSV."""
    import zipfile

    csv_path = write_csv(tmp_path / "Exness_EURUSD_2025_03.csv", ROWS)
    zip_path = tmp_path / "Exness_EURUSD_2025_03.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(csv_path, csv_path.name)
    manifest = import_dataset(request(tmp_path, zip_path))
    assert manifest.quality.tick_count == 6
    assert manifest.source_files[0].name == "Exness_EURUSD_2025_03.zip"


def test_zip_without_exactly_one_csv_is_rejected(tmp_path: Path) -> None:
    import zipfile

    zip_path = tmp_path / "empty.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr("readme.txt", "no data")
    with pytest.raises(DatasetImportError, match="exactly one CSV"):
        import_dataset(request(tmp_path, zip_path))
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"not a zip")
    with pytest.raises(DatasetImportError, match="not a valid zip"):
        import_dataset(request(tmp_path, bad))


def test_float_noise_in_source_is_snapped_and_counted(tmp_path: Path) -> None:
    """Real Exness files contain values like 1.1574200000000001 (seen in EURUSD 2026-09)."""
    rows = [
        ("2026-09-02 07:26:22.624Z", "1.15736", "1.1574200000000001"),
        ("2026-09-02 07:26:29.724Z", "1.1573599999999999", "1.15742"),
        ("2026-09-02 07:26:40.104Z", "1.15736", "1.15742"),
    ]
    manifest = import_dataset(request(tmp_path, write_csv(tmp_path / "a.csv", rows)))
    ticks = pq.read_table(
        tmp_path / "market/ds1/ticks/year=2026/month=09/ticks.parquet"
    ).to_pydict()
    assert ticks["bid"] == [115736, 115736, 115736]
    assert ticks["ask"] == [115742, 115742, 115742]
    assert manifest.quality.float_noise_rows == 2


def test_a_market_that_never_closes_has_no_known_closures() -> None:
    from app.infrastructure.marketdata.importer import find_gaps

    # Friday 21:59 → Sunday 22:00 UTC: a weekend for EURUSD, a hole for BTCUSD.
    ts = np.array([1741384799000, 1741557601000], dtype=np.int64)
    assert [g.kind for g in find_gaps(ts, 10)] == ["weekend"]
    assert [g.kind for g in find_gaps(ts, 10, always_open=True)] == ["unexpected"]
