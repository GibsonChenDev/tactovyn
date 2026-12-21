"""Offline importer: tick CSV files -> immutable Parquet dataset + manifest.

Input format (Exness tick history layout): a CSV with a header containing at
least ``Timestamp``, ``Bid``, ``Ask``. Timestamps must carry an explicit UTC
designator (``2025-03-03 00:00:00.123Z``). Files may be ``.csv``, ``.csv.gz`` or a
``.zip`` holding exactly one CSV (the form Exness offers for download).

Rules (spec 02 §4):
- prices are converted exactly to integer tick units; off-grid prices are rejected
- ``bid > 0`` and ``ask >= bid`` are required; violations reject the import
- source order is preserved for equal timestamps; ``seq`` is the dataset ordinal
- nothing is fabricated, interpolated or removed; gaps are reported, not filled
- an existing dataset is never overwritten
"""

from __future__ import annotations

import datetime as dt
import gzip
import shutil
import zipfile
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
from numpy.typing import NDArray

from app.domain.market.bars import BarFrame, aggregate_bars, bars_from_ticks
from app.domain.market.instrument import (
    DEFAULT_SPEC_VERSION,
    InstrumentSpec,
    get_instrument,
    trades_around_the_clock,
)
from app.domain.market.timeframe import (
    BAR_CALENDAR_ID,
    MS_HOUR,
    MS_MINUTE,
    TIMEFRAMES,
    Timeframe,
)
from app.infrastructure.marketdata.manifest import (
    MANIFEST_FILENAME,
    Coverage,
    DatasetManifest,
    FileEntry,
    Gap,
    GapKind,
    PermissionStatus,
    Quality,
    SourceFile,
    sha256_file,
)

IMPORTER_VERSION = "1.0.0"
BAR_STATUS_COMPLETE = "COMPLETE"
BAR_STATUS_INCOMPLETE = "INCOMPLETE"

I64 = NDArray[np.int64]


class DatasetImportError(Exception):
    """The source data violates the import contract; nothing was written."""


@dataclass(frozen=True, slots=True)
class ImportRequest:
    dataset_id: str
    label: str
    symbol: str
    provider: str
    quote_group: str
    synthetic: bool
    permission_status: PermissionStatus
    source_files: tuple[Path, ...]
    output_root: Path
    gap_threshold_minutes: float = 10.0
    notes: tuple[str, ...] = ()
    instrument_spec_version: str = DEFAULT_SPEC_VERSION
    #: When set, every tick must fall inside this UTC calendar month (year, month): a
    #: monthly dataset that strayed into a neighbour would overlap it.
    month: tuple[int, int] | None = None


# A price may deviate from the tick grid by at most this many ticks to count as float noise.
_GRID_TOLERANCE_TICKS = 1e-3
_CSV_BLOCK_BYTES = 32 << 20


def _read_source(path: Path, spec: InstrumentSpec) -> tuple[I64, I64, I64, int]:
    """Read one CSV into (ts_utc_ms, bid_points, ask_points, float_noise_rows), in file order.

    Real Exness files contain binary-float artefacts such as ``1.1574200000000001``.
    Those are snapped to the tick grid and counted; a price genuinely between two
    ticks (more than ``_GRID_TOLERANCE_TICKS`` away) rejects the import.

    The file is read in blocks, straight out of the zip: a month of gold is several
    hundred megabytes of text, which must never sit in memory whole.
    """
    if path.suffix.lower() != ".zip":
        opener = gzip.open if path.suffix.lower() == ".gz" else open
        with opener(path, "rb") as source:
            return _read_stream(source, path.name, spec)
    try:
        with zipfile.ZipFile(path) as archive:
            members = [n for n in archive.namelist() if n.lower().endswith(".csv")]
            if len(members) != 1:
                raise DatasetImportError(
                    f"{path.name}: expected exactly one CSV in the zip, found {len(members)}"
                )
            with archive.open(members[0]) as member:
                return _read_stream(member, path.name, spec)
    except zipfile.BadZipFile as exc:
        raise DatasetImportError(f"{path.name}: not a valid zip file") from exc


def _read_stream(source: object, name: str, spec: InstrumentSpec) -> tuple[I64, I64, I64, int]:
    ticks_per_unit = float(Decimal(1) / spec.tick_size)
    too_many_decimals = rf"\.\d{{{spec.price_digits + 1},}}$"
    ts_parts: list[I64] = []
    price_parts: dict[str, list[I64]] = {"Bid": [], "Ask": []}
    noise = 0
    try:
        reader = pacsv.open_csv(
            source,
            read_options=pacsv.ReadOptions(block_size=_CSV_BLOCK_BYTES),
            convert_options=pacsv.ConvertOptions(
                include_columns=["Timestamp", "Bid", "Ask"],
                column_types={"Timestamp": pa.string(), "Bid": pa.string(), "Ask": pa.string()},
                strings_can_be_null=True,
            ),
        )
        batches = iter(reader)
        while True:
            try:
                batch = next(batches)
            except StopIteration:
                break
            if batch.num_rows == 0:
                continue
            stamps = batch.column("Timestamp")
            if (
                stamps.null_count
                or batch.column("Bid").null_count
                or batch.column("Ask").null_count
            ):
                raise DatasetImportError(f"{name}: null values present")
            if not pc.all(pc.ends_with(stamps, "Z")).as_py():
                raise DatasetImportError(f"{name}: timestamps must end with 'Z' (explicit UTC)")
            try:
                iso = pc.replace_substring(pc.utf8_slice_codeunits(stamps, 0, 23), " ", "T")
                ts = pc.cast(pc.cast(iso, pa.timestamp("ms")), pa.int64())
            except pa.ArrowInvalid as exc:
                raise DatasetImportError(f"{name}: bad timestamp ({exc})") from exc
            ts_parts.append(ts.to_numpy(zero_copy_only=False).astype(np.int64))
            noise_rows = np.zeros(batch.num_rows, dtype=bool)
            for column in ("Bid", "Ask"):
                text = batch.column(column)
                try:
                    values = pc.cast(text, pa.float64()).to_numpy(zero_copy_only=False)
                except pa.ArrowInvalid as exc:
                    raise DatasetImportError(f"{name}: {column} is not a number ({exc})") from exc
                scaled = values * ticks_per_unit
                points = np.rint(scaled)
                if bool(np.any(np.abs(scaled - points) > _GRID_TOLERANCE_TICKS)):
                    raise DatasetImportError(
                        f"{name}: {column} has prices off the {spec.tick_size} tick grid"
                    )
                noise_rows |= pc.match_substring_regex(text, too_many_decimals).to_numpy(
                    zero_copy_only=False
                )
                price_parts[column].append(points.astype(np.int64))
            noise += int(np.count_nonzero(noise_rows))
    except (pa.ArrowInvalid, KeyError) as exc:
        raise DatasetImportError(f"{name}: cannot parse CSV ({exc})") from exc
    if not ts_parts:
        raise DatasetImportError(f"{name}: no rows")
    # One column at a time, letting go of its pieces first: a busy month is tens of
    # millions of rows, and holding every column twice is what decides the peak memory.
    return (
        _join(ts_parts),
        _join(price_parts["Bid"]),
        _join(price_parts["Ask"]),
        noise,
    )


def _join(parts: list[I64]) -> I64:
    """The pieces as one array; the list is emptied so the pieces can be freed."""
    joined = parts[0] if len(parts) == 1 else np.concatenate(parts)
    parts.clear()
    return joined


def _classify_gap(start_ms: int, end_ms: int, always_open: bool = False) -> GapKind:
    """Known closures are named; anything else is 'unexpected' (never hidden). A market
    that trades around the clock has no closures to name."""
    if always_open:
        return "unexpected"
    start = dt.datetime.fromtimestamp(start_ms / 1000, tz=dt.UTC)
    end = dt.datetime.fromtimestamp(end_ms / 1000, tz=dt.UTC)
    # Weekend: the gap contains a whole Saturday (UTC).
    first_midnight = (start + dt.timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    day = first_midnight
    while day + dt.timedelta(days=1) <= end:
        if day.weekday() == 5:
            return "weekend"
        day += dt.timedelta(days=1)
    # Daily rollover / maintenance break: short and inside 20:00–24:00 UTC.
    if end_ms - start_ms <= 2 * MS_HOUR and start.hour >= 20 and (end.hour >= 20 or end.hour == 0):
        return "daily_break"
    return "unexpected"


def find_gaps(ts: I64, threshold_minutes: float, *, always_open: bool = False) -> list[Gap]:
    if ts.shape[0] < 2:
        return []
    delta = np.diff(ts)
    idx = np.flatnonzero(delta > threshold_minutes * MS_MINUTE)
    return [
        Gap(
            start_utc_ms=int(ts[i]),
            end_utc_ms=int(ts[i + 1]),
            minutes=round(float(delta[i]) / MS_MINUTE, 2),
            kind=_classify_gap(int(ts[i]), int(ts[i + 1]), always_open),
        )
        for i in idx
    ]


def _bar_status(frame: BarFrame, gaps: list[Gap]) -> list[str]:
    """A bar is INCOMPLETE when an unexpected gap overlaps its [open, close)."""
    status = np.full(len(frame), BAR_STATUS_COMPLETE, dtype=object)
    close_ms = frame.close_ms
    for gap in gaps:
        if gap.kind != "unexpected":
            continue
        overlap = (frame.open_ms < gap.end_utc_ms) & (close_ms > gap.start_utc_ms)
        status[overlap] = BAR_STATUS_INCOMPLETE
    return [str(s) for s in status]


def _write_parquet(table: pa.Table, path: Path, dataset_dir: Path) -> FileEntry:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, path, compression="zstd")
    return FileEntry(
        path=str(path.relative_to(dataset_dir)),
        sha256=sha256_file(path),
        rows=table.num_rows,
        bytes=path.stat().st_size,
    )


def import_dataset(request: ImportRequest) -> DatasetManifest:
    spec = get_instrument(request.symbol, request.instrument_spec_version)
    dataset_dir = request.output_root / request.dataset_id
    if dataset_dir.exists():
        raise DatasetImportError(
            f"dataset '{request.dataset_id}' already exists; datasets are immutable — "
            "import under a new id instead of overwriting"
        )
    if not request.synthetic and request.permission_status == "SYNTHETIC_NO_LICENSE_REQUIRED":
        raise DatasetImportError("real data cannot use the synthetic permission status")

    parts: list[tuple[I64, I64, I64]] = []
    sources: list[SourceFile] = []
    float_noise_rows = 0
    for path in request.source_files:
        ts, bid, ask, noise = _read_source(path, spec)
        float_noise_rows += noise
        parts.append((ts, bid, ask))
        sources.append(SourceFile(name=path.name, sha256=sha256_file(path), rows=int(ts.shape[0])))

    # Source files must not overlap in time: overlapping feeds are never merged.
    spans = sorted((int(p[0].min()), int(p[0].max()), i) for i, p in enumerate(parts))
    for (_, prev_end, prev_i), (next_start, _, next_i) in zip(spans, spans[1:], strict=False):
        if next_start <= prev_end:
            raise DatasetImportError(
                f"source files overlap in time: {sources[prev_i].name} and {sources[next_i].name}"
            )
    order = [i for _, _, i in spans]
    if len(order) == 1:
        ts, bid, ask = parts[0]  # one file (every Exness month): nothing to join or copy
    else:
        ts = np.concatenate([parts[i][0] for i in order])
        bid = np.concatenate([parts[i][1] for i in order])
        ask = np.concatenate([parts[i][2] for i in order])
    parts.clear()  # the per-file arrays are no longer needed; do not hold them twice

    if request.month is not None:
        only_year, only_month = request.month
        lo = int(dt.datetime(only_year, only_month, 1, tzinfo=dt.UTC).timestamp() * 1000)
        after = (only_year + 1, 1) if only_month == 12 else (only_year, only_month + 1)
        hi = int(dt.datetime(after[0], after[1], 1, tzinfo=dt.UTC).timestamp() * 1000)
        if bool(np.any(ts < lo)) or bool(np.any(ts >= hi)):
            raise DatasetImportError(f"ticks outside {only_year}-{only_month:02d} (UTC) found")
    if bool(np.any(bid <= 0)):
        raise DatasetImportError("non-positive bid price found")
    if bool(np.any(ask < bid)):
        raise DatasetImportError("ask < bid found")

    # Stable sort keeps the source order of equal timestamps (spec 02 §4).
    # Ticks that already are in order stay as they are: sorting them would give the same
    # arrays, at the cost of holding a busy month three more times in memory.
    reordered = 0
    if bool(np.any(ts[1:] < ts[:-1])):
        sorter = np.argsort(ts, kind="stable")
        reordered = int(np.count_nonzero(sorter != np.arange(ts.shape[0])))
        ts, bid, ask = ts[sorter], bid[sorter], ask[sorter]
        del sorter
    seq = np.arange(ts.shape[0], dtype=np.int64)

    same_ts = ts[1:] == ts[:-1]
    exact_repeat = same_ts & (bid[1:] == bid[:-1]) & (ask[1:] == ask[:-1])
    same_timestamp_ticks = int(np.count_nonzero(same_ts))
    exact_repeat_rows = int(np.count_nonzero(exact_repeat))
    del same_ts, exact_repeat
    gaps = find_gaps(
        ts, request.gap_threshold_minutes, always_open=trades_around_the_clock(spec.symbol)
    )
    spread = ask - bid
    spread_median = float(np.median(spread))
    spread_p95 = float(np.percentile(spread, 95))
    spread_max = int(spread.max())
    del spread

    files: list[FileEntry] = []
    try:
        # Ticks: one file per UTC calendar month.
        # The ticks are in time order, so each month is one run of rows: slices, not copies.
        months = ts[[0, -1]].astype("datetime64[ms]").astype("datetime64[M]")
        one_month = np.timedelta64(1, "M")
        for month in np.arange(months[0], months[1] + one_month):
            lo, hi = np.searchsorted(
                ts, np.array([month, month + one_month]).astype("datetime64[ms]").astype(np.int64)
            )
            if lo == hi:
                continue
            year, mon = str(month).split("-")
            table = pa.table(
                {
                    "ts_utc_ms": pa.array(ts[lo:hi], pa.int64()),
                    "seq": pa.array(seq[lo:hi], pa.int64()),
                    "bid": pa.array(bid[lo:hi], pa.int32()),
                    "ask": pa.array(ask[lo:hi], pa.int32()),
                }
            )
            path = dataset_dir / "ticks" / f"year={year}" / f"month={mon}" / "ticks.parquet"
            files.append(_write_parquet(table, path, dataset_dir))
            del table
        del seq

        # Bars: 1m from Bid ticks, the other seven timeframes from 1m.
        m1 = bars_from_ticks(ts, bid, Timeframe.M1)
        for timeframe in TIMEFRAMES:
            frame = m1 if timeframe is Timeframe.M1 else aggregate_bars(m1, timeframe)
            table = pa.table(
                {
                    "open_utc_ms": pa.array(frame.open_ms, pa.int64()),
                    "close_utc_ms": pa.array(frame.close_ms, pa.int64()),
                    "open": pa.array(frame.open, pa.int32()),
                    "high": pa.array(frame.high, pa.int32()),
                    "low": pa.array(frame.low, pa.int32()),
                    "close": pa.array(frame.close, pa.int32()),
                    "tick_count": pa.array(frame.tick_count, pa.int64()),
                    "status": pa.array(_bar_status(frame, gaps), pa.string()),
                }
            )
            path = dataset_dir / "bars" / f"timeframe={timeframe.value}" / "bars.parquet"
            files.append(_write_parquet(table, path, dataset_dir))

        manifest = DatasetManifest(
            id=request.dataset_id,
            label=request.label,
            provider=request.provider,
            quote_group=request.quote_group,
            symbol=request.symbol,
            synthetic=request.synthetic,
            permission_status=request.permission_status,
            coverage=Coverage(first_tick_utc_ms=int(ts[0]), last_tick_utc_ms=int(ts[-1])),
            source_timezone="UTC",
            bar_calendar=BAR_CALENDAR_ID,
            price_basis="Bid/Ask ticks in integer tick units; bars aggregated from Bid",
            instrument_spec_version=spec.version,
            importer_version=IMPORTER_VERSION,
            source_files=sources,
            files=files,
            gaps=gaps,
            quality=Quality(
                tick_count=int(ts.shape[0]),
                same_timestamp_ticks=same_timestamp_ticks,
                exact_repeat_rows=exact_repeat_rows,
                reordered_rows=reordered,
                float_noise_rows=float_noise_rows,
                spread_points_median=spread_median,
                spread_points_p95=spread_p95,
                spread_points_max=spread_max,
                unexpected_gap_count=sum(1 for g in gaps if g.kind == "unexpected"),
                gap_threshold_minutes=request.gap_threshold_minutes,
            ),
            notes=list(request.notes),
        )
        (dataset_dir / MANIFEST_FILENAME).write_text(manifest.model_dump_json(indent=2) + "\n")
    except BaseException:
        # Never leave a half-written dataset that could be mistaken for a valid one.
        shutil.rmtree(dataset_dir, ignore_errors=True)
        raise
    return manifest


__all__ = [
    "IMPORTER_VERSION",
    "DatasetImportError",
    "ImportRequest",
    "find_gaps",
    "import_dataset",
]
