"""Read-only access to imported datasets (DuckDB over Parquet).

A dataset id names either one imported dataset or a series of monthly datasets
(see ``monthly.py``); every read below works the same on both.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np
import pyarrow.parquet as pq
from numpy.typing import NDArray

from app.domain.market.timeframe import Timeframe, bucket_open_ms
from app.infrastructure.marketdata.manifest import (
    MANIFEST_FILENAME,
    DatasetManifest,
    load_manifest,
)
from app.infrastructure.marketdata.monthly import (
    SPAN_SLACK_MS,
    compose_manifest,
    parse_series_id,
)


@dataclass(frozen=True, slots=True)
class BarRow:
    open_utc_ms: int
    close_utc_ms: int
    open: int
    high: int
    low: int
    close: int
    tick_count: int
    status: str


@dataclass(frozen=True, slots=True)
class TickBatch:
    """Consecutive ticks, oldest first, as parallel integer arrays (prices in points)."""

    ts_utc_ms: NDArray[np.int64]
    seq: NDArray[np.int64]
    bid: NDArray[np.int64]
    ask: NDArray[np.int64]

    def __len__(self) -> int:
        return len(self.ts_utc_ms)


@dataclass(frozen=True, slots=True)
class TickRow:
    ts_utc_ms: int
    seq: int
    bid: int
    ask: int


@dataclass(frozen=True, slots=True)
class _BlockRef:
    path: Path
    group: int
    min_utc_ms: int
    max_utc_ms: int
    #: Added to the stored ``seq``: a later month of a series numbers on from the earlier.
    seq_offset: int = 0


@dataclass(frozen=True, slots=True)
class _Part:
    """One imported dataset that a dataset id reads from."""

    directory: Path
    manifest: DatasetManifest
    seq_offset: int

    def spans(self, lo_ms: int | None, hi_ms: int | None) -> bool:
        """Whether this part can hold a bar or tick between ``lo_ms`` and ``hi_ms``."""
        first = self.manifest.coverage.first_tick_utc_ms - SPAN_SLACK_MS
        last = self.manifest.coverage.last_tick_utc_ms + SPAN_SLACK_MS
        return (lo_ms is None or last >= lo_ms) and (hi_ms is None or first <= hi_ms)


@dataclass(frozen=True, slots=True)
class _Series:
    manifest: DatasetManifest
    parts: list[_Part]
    #: Unexpected gaps across a month boundary: bars they overlap are INCOMPLETE.
    seam_gaps: list[tuple[int, int]]


@dataclass(frozen=True, slots=True)
class _TickBlock:
    ts_utc_ms: NDArray[np.int64]
    seq: NDArray[np.int64]
    bid: NDArray[np.int32]
    ask: NDArray[np.int32]

    def slice(self, lo: int, hi: int) -> _TickBlock:
        return _TickBlock(self.ts_utc_ms[lo:hi], self.seq[lo:hi], self.bid[lo:hi], self.ask[lo:hi])


# About 25 MB each for a million ticks.
_TICK_BLOCKS_KEPT = 4


class MarketDataStore:
    """All datasets under one root directory. Never writes."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._db = duckdb.connect(":memory:")
        self._manifests: dict[str, DatasetManifest] = {}
        self._tick_lock = threading.Lock()
        self._tick_indexes: dict[str, list[_BlockRef]] = {}
        self._tick_blocks: dict[tuple[Path, int], _TickBlock] = {}
        self._series: dict[str, _Series] = {}
        if root.is_dir():
            for manifest_path in sorted(root.glob(f"*/{MANIFEST_FILENAME}")):
                manifest = load_manifest(manifest_path.parent)
                self._manifests[manifest.id] = manifest

    def add_dataset(self, dataset_id: str) -> DatasetManifest:
        """Make a dataset imported while the application is running available."""
        manifest = load_manifest(self._root / dataset_id)
        self._manifests[manifest.id] = manifest
        return manifest

    def list_datasets(self, symbol: str | None = None) -> list[DatasetManifest]:
        """Imported datasets (including each month); series are not listed."""
        return [m for m in list(self._manifests.values()) if symbol is None or m.symbol == symbol]

    def has_dataset(self, dataset_id: str) -> bool:
        """Whether one imported dataset exists (reloading it if another process wrote it)."""
        return self._imported(dataset_id) is not None

    def get_dataset(self, dataset_id: str) -> DatasetManifest | None:
        """An imported dataset, or a series whose months are all present."""
        manifest = self._imported(dataset_id)
        if manifest is not None:
            return manifest
        series = self._series_of(dataset_id)
        return series.manifest if series else None

    def dataset_parts(self, dataset_id: str) -> list[DatasetManifest]:
        """The imported datasets a dataset id reads: itself, or the months of a series."""
        return [part.manifest for part in self._parts(dataset_id)]

    def _imported(self, dataset_id: str) -> DatasetManifest | None:
        manifest = self._manifests.get(dataset_id)
        # Another process (the command line, a separate worker) may have imported it.
        if (
            manifest is None
            and "@" not in dataset_id
            and "/" not in dataset_id
            and (self._root / dataset_id / MANIFEST_FILENAME).is_file()
        ):
            manifest = self.add_dataset(dataset_id)
        return manifest

    def _series_of(self, dataset_id: str) -> _Series | None:
        cached = self._series.get(dataset_id)
        if cached is not None:
            return cached
        ref = parse_series_id(dataset_id)
        if ref is None:
            return None
        manifests = [self._imported(part_id) for part_id in ref.part_ids]
        if any(m is None for m in manifests):
            return None
        months = [m for m in manifests if m is not None]
        manifest = compose_manifest(dataset_id, ref, months)
        parts: list[_Part] = []
        offset = 0
        for month in months:
            parts.append(_Part(self._root / month.id, month, offset))
            offset += month.quality.tick_count
        inner = {(g.start_utc_ms, g.end_utc_ms) for m in months for g in m.gaps}
        seams = [
            (g.start_utc_ms, g.end_utc_ms)
            for g in manifest.gaps
            if g.kind == "unexpected" and (g.start_utc_ms, g.end_utc_ms) not in inner
        ]
        series = _Series(manifest, parts, seams)
        with self._tick_lock:
            self._series[dataset_id] = series
        return series

    def _parts(self, dataset_id: str) -> list[_Part]:
        manifest = self._imported(dataset_id)
        if manifest is not None:
            return [_Part(self._root / dataset_id, manifest, 0)]
        series = self._series_of(dataset_id)
        if series is None:
            raise KeyError(dataset_id)
        return series.parts

    def _seams(self, dataset_id: str) -> list[tuple[int, int]]:
        series = self._series.get(dataset_id)
        return series.seam_gaps if series else []

    def _bars_source(
        self,
        dataset_id: str,
        timeframe: Timeframe,
        lo_ms: int | None = None,
        hi_ms: int | None = None,
    ) -> tuple[str, list[object]]:
        """A SQL relation of the dataset's bars of ``timeframe`` and its parameters.

        Only months that can hold a bar between ``lo_ms`` and ``hi_ms`` are read. A weekly
        bar split across two months is joined from its halves, in month order.
        """
        parts = self._parts(dataset_id)
        chosen = [p for p in parts if p.spans(lo_ms, hi_ms)] or parts[:1]
        paths = [
            str(p.directory / "bars" / f"timeframe={timeframe.value}" / "bars.parquet")
            for p in chosen
        ]
        if len(paths) == 1:
            return "read_parquet(?)", [paths[0]]
        if timeframe is not Timeframe.W1:
            return "read_parquet(?)", [paths]
        return (
            "(SELECT open_utc_ms, any_value(close_utc_ms) AS close_utc_ms, "
            "arg_min(open, filename) AS open, max(high) AS high, min(low) AS low, "
            "arg_max(close, filename) AS close, sum(tick_count)::BIGINT AS tick_count, "
            "CASE WHEN bool_or(status = 'INCOMPLETE') THEN 'INCOMPLETE' ELSE 'COMPLETE' END "
            "AS status FROM read_parquet(?, filename = true) GROUP BY open_utc_ms)",
            [paths],
        )

    def _rows(self, dataset_id: str, rows: list[tuple[object, ...]]) -> list[BarRow]:
        seams = self._seams(dataset_id)
        bars = [BarRow(*row) for row in rows]  # type: ignore[arg-type]
        if not seams:
            return bars
        return [
            BarRow(
                bar.open_utc_ms,
                bar.close_utc_ms,
                bar.open,
                bar.high,
                bar.low,
                bar.close,
                bar.tick_count,
                "INCOMPLETE",
            )
            if bar.status == "COMPLETE"
            and any(bar.open_utc_ms < end and bar.close_utc_ms > start for start, end in seams)
            else bar
            for bar in bars
        ]

    def read_bars(
        self,
        dataset_id: str,
        timeframe: Timeframe,
        *,
        before_utc_ms: int | None = None,
        closed_by_utc_ms: int | None = None,
        limit: int = 1000,
    ) -> list[BarRow]:
        """Up to ``limit`` bars, returned oldest first.

        ``before_utc_ms`` pages backwards (bars opening before it).
        ``closed_by_utc_ms`` keeps only bars that have fully closed by that instant:
        it is how a replay cursor hides everything that has not happened yet.
        """
        bounds = [b for b in (before_utc_ms, closed_by_utc_ms) if b is not None]
        source, params = self._bars_source(
            dataset_id, timeframe, None, min(bounds) if bounds else None
        )
        conditions: list[str] = []
        if before_utc_ms is not None:
            conditions.append("open_utc_ms < ?")
            params.append(before_utc_ms)
        if closed_by_utc_ms is not None:
            conditions.append("close_utc_ms <= ?")
            params.append(closed_by_utc_ms)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        params.append(limit)
        rows = (
            self._db.cursor()
            .execute(
                "SELECT open_utc_ms, close_utc_ms, open, high, low, close, tick_count, status "
                f"FROM {source} {where} ORDER BY open_utc_ms DESC LIMIT ?",
                params,
            )
            .fetchall()
        )
        return self._rows(dataset_id, list(reversed(rows)))

    def read_bars_after(
        self,
        dataset_id: str,
        timeframe: Timeframe,
        *,
        after_utc_ms: int,
        closed_by_utc_ms: int,
        limit: int,
    ) -> list[BarRow]:
        """The first ``limit`` bars opening after ``after_utc_ms`` that have closed by
        ``closed_by_utc_ms``, oldest first: pages forwards."""
        source, params = self._bars_source(dataset_id, timeframe, after_utc_ms, closed_by_utc_ms)
        rows = (
            self._db.cursor()
            .execute(
                "SELECT open_utc_ms, close_utc_ms, open, high, low, close, tick_count, status "
                f"FROM {source} WHERE open_utc_ms > ? AND close_utc_ms <= ? "
                "ORDER BY open_utc_ms LIMIT ?",
                [*params, after_utc_ms, closed_by_utc_ms, limit],
            )
            .fetchall()
        )
        return self._rows(dataset_id, rows)

    def count_bars_closed_by(self, dataset_id: str, timeframe: Timeframe, utc_ms: int) -> int:
        """Number of bars fully closed by ``utc_ms`` (used to report available warm-up)."""
        source, params = self._bars_source(dataset_id, timeframe, None, utc_ms)
        row = (
            self._db.cursor()
            .execute(f"SELECT count(*) FROM {source} WHERE close_utc_ms <= ?", [*params, utc_ms])
            .fetchone()
        )
        return int(row[0]) if row else 0

    def bar_closes_after(
        self,
        dataset_id: str,
        timeframe: Timeframe,
        after_utc_ms: int,
        count: int,
    ) -> list[int]:
        """Close times of the next ``count`` bars that close after ``after_utc_ms``, in order.

        Only bar *times* are returned: this is what a replay step may look at ahead of
        the cursor, and it reveals no price. Closed-market periods have no bars, so a
        step never stops inside a weekend.
        """
        source, params = self._bars_source(dataset_id, timeframe, after_utc_ms, None)
        rows = (
            self._db.cursor()
            .execute(
                f"SELECT close_utc_ms FROM {source} WHERE close_utc_ms > ? "
                "ORDER BY close_utc_ms LIMIT ?",
                [*params, after_utc_ms, count],
            )
            .fetchall()
        )
        return [int(row[0]) for row in rows]

    def read_bars_closed_between(
        self,
        dataset_id: str,
        timeframe: Timeframe,
        *,
        after_utc_ms: int,
        closed_by_utc_ms: int,
    ) -> list[BarRow]:
        """Bars whose close time is in ``(after_utc_ms, closed_by_utc_ms]``, oldest first."""
        source, params = self._bars_source(dataset_id, timeframe, after_utc_ms, closed_by_utc_ms)
        rows = (
            self._db.cursor()
            .execute(
                "SELECT open_utc_ms, close_utc_ms, open, high, low, close, tick_count, status "
                f"FROM {source} WHERE close_utc_ms > ? AND close_utc_ms <= ? "
                "ORDER BY open_utc_ms",
                [*params, after_utc_ms, closed_by_utc_ms],
            )
            .fetchall()
        )
        return self._rows(dataset_id, rows)

    def read_partial_bar(
        self, dataset_id: str, timeframe: Timeframe, cursor_utc_ms: int
    ) -> BarRow | None:
        """The bar still forming at ``cursor_utc_ms``, built only from what has happened.

        It is aggregated from the one-minute bars that closed by the cursor inside the
        current bucket, so its high and low can never include a later price (spec 02 §4).
        The cursor must sit on a one-minute boundary. Returns None when the cursor is on
        a boundary of ``timeframe`` or nothing has traded yet in the bucket.
        """
        bucket_open = bucket_open_ms(cursor_utc_ms, timeframe)
        if bucket_open == cursor_utc_ms or timeframe is Timeframe.M1:
            return None
        source, params = self._bars_source(dataset_id, Timeframe.M1, bucket_open, cursor_utc_ms)
        row = (
            self._db.cursor()
            .execute(
                "SELECT arg_min(open, open_utc_ms), max(high), min(low), "
                "arg_max(close, open_utc_ms), sum(tick_count), count(*) "
                f"FROM {source} WHERE open_utc_ms >= ? AND close_utc_ms <= ?",
                [*params, bucket_open, cursor_utc_ms],
            )
            .fetchone()
        )
        if row is None or not row[5]:
            return None
        return BarRow(
            open_utc_ms=bucket_open,
            close_utc_ms=cursor_utc_ms,
            open=int(row[0]),
            high=int(row[1]),
            low=int(row[2]),
            close=int(row[3]),
            tick_count=int(row[4]),
            status="PARTIAL",
        )

    def read_ticks(self, dataset_id: str, *, from_utc_ms: int, before_utc_ms: int) -> TickBatch:
        """Ticks with ``from_utc_ms <= time < before_utc_ms`` in their source order.

        A replay step from cursor A to cursor B processes exactly this half-open range:
        a tick stamped exactly on B belongs to the next step.
        """
        parts: list[_TickBlock] = []
        for ref in self._tick_index(dataset_id):
            if ref.max_utc_ms < from_utc_ms or ref.min_utc_ms >= before_utc_ms:
                continue
            block = self._tick_block(ref)
            lo = int(np.searchsorted(block.ts_utc_ms, from_utc_ms, side="left"))
            hi = int(np.searchsorted(block.ts_utc_ms, before_utc_ms, side="left"))
            if hi > lo:
                part = block.slice(lo, hi)
                if ref.seq_offset:
                    part = _TickBlock(part.ts_utc_ms, part.seq + ref.seq_offset, part.bid, part.ask)
                parts.append(part)
        if not parts:
            empty = np.empty(0, dtype=np.int64)
            return TickBatch(empty, empty, empty, empty)
        return TickBatch(
            np.concatenate([p.ts_utc_ms for p in parts]),
            np.concatenate([p.seq for p in parts]),
            np.concatenate([p.bid for p in parts]).astype(np.int64),
            np.concatenate([p.ask for p in parts]).astype(np.int64),
        )

    def last_tick_before(self, dataset_id: str, utc_ms: int) -> TickRow | None:
        """The latest tick strictly before ``utc_ms``: the quote known at that instant."""
        for ref in reversed(self._tick_index(dataset_id)):
            if ref.min_utc_ms >= utc_ms:
                continue
            block = self._tick_block(ref)
            i = int(np.searchsorted(block.ts_utc_ms, utc_ms, side="left")) - 1
            if i >= 0:
                return TickRow(
                    int(block.ts_utc_ms[i]),
                    int(block.seq[i]) + ref.seq_offset,
                    int(block.bid[i]),
                    int(block.ask[i]),
                )
        return None

    def _tick_index(self, dataset_id: str) -> list[_BlockRef]:
        """Every row group of the dataset's tick files with its time range, oldest first.

        Built once from the Parquet footers. The importer writes ticks sorted by
        (time, source sequence), so the row groups are in order and do not overlap
        except on equal timestamps; the months of a series do not overlap at all.
        """
        with self._tick_lock:
            index = self._tick_indexes.get(dataset_id)
        if index is not None:
            return index
        parts = self._parts(dataset_id)
        index = []
        for part in parts:
            for path in sorted((part.directory / "ticks").glob("*/*/ticks.parquet")):
                metadata = pq.ParquetFile(path).metadata
                column = metadata.schema.to_arrow_schema().get_field_index("ts_utc_ms")
                for group in range(metadata.num_row_groups):
                    stats = metadata.row_group(group).column(column).statistics
                    index.append(
                        _BlockRef(path, group, int(stats.min), int(stats.max), part.seq_offset)
                    )
        index.sort(key=lambda ref: (ref.min_utc_ms, ref.max_utc_ms))
        with self._tick_lock:
            self._tick_indexes[dataset_id] = index
        return index

    def _tick_block(self, ref: _BlockRef) -> _TickBlock:
        """One decoded row group. A few are kept, because replay reads the same stretch
        of history step after step; decoding is the slow part, slicing is not."""
        key = (ref.path, ref.group)
        with self._tick_lock:
            block = self._tick_blocks.pop(key, None)
            if block is None:
                table = pq.ParquetFile(ref.path).read_row_group(
                    ref.group, columns=["ts_utc_ms", "seq", "bid", "ask"]
                )
                block = _TickBlock(
                    *(table.column(name).to_numpy() for name in ("ts_utc_ms", "seq", "bid", "ask"))
                )
            self._tick_blocks[key] = block  # most recently used last
            while len(self._tick_blocks) > _TICK_BLOCKS_KEPT:
                self._tick_blocks.pop(next(iter(self._tick_blocks)))
            return block
