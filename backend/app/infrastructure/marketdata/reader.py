"""Read-only access to imported datasets (DuckDB over Parquet)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np
from numpy.typing import NDArray

from app.domain.market.timeframe import Timeframe, bucket_open_ms
from app.infrastructure.marketdata.manifest import (
    MANIFEST_FILENAME,
    DatasetManifest,
    load_manifest,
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


class MarketDataStore:
    """All datasets under one root directory. Never writes."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._db = duckdb.connect(":memory:")
        self._manifests: dict[str, DatasetManifest] = {}
        if root.is_dir():
            for manifest_path in sorted(root.glob(f"*/{MANIFEST_FILENAME}")):
                manifest = load_manifest(manifest_path.parent)
                self._manifests[manifest.id] = manifest

    def list_datasets(self, symbol: str | None = None) -> list[DatasetManifest]:
        return [m for m in self._manifests.values() if symbol is None or m.symbol == symbol]

    def get_dataset(self, dataset_id: str) -> DatasetManifest | None:
        return self._manifests.get(dataset_id)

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
        path = self._bars_path(dataset_id, timeframe)
        conditions: list[str] = []
        params: list[object] = [str(path)]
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
                f"FROM read_parquet(?) {where} ORDER BY open_utc_ms DESC LIMIT ?",
                params,
            )
            .fetchall()
        )
        return [BarRow(*row) for row in reversed(rows)]

    def count_bars_closed_by(self, dataset_id: str, timeframe: Timeframe, utc_ms: int) -> int:
        """Number of bars fully closed by ``utc_ms`` (used to report available warm-up)."""
        row = (
            self._db.cursor()
            .execute(
                "SELECT count(*) FROM read_parquet(?) WHERE close_utc_ms <= ?",
                [str(self._bars_path(dataset_id, timeframe)), utc_ms],
            )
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
        rows = (
            self._db.cursor()
            .execute(
                "SELECT close_utc_ms FROM read_parquet(?) WHERE close_utc_ms > ? "
                "ORDER BY close_utc_ms LIMIT ?",
                [str(self._bars_path(dataset_id, timeframe)), after_utc_ms, count],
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
        rows = (
            self._db.cursor()
            .execute(
                "SELECT open_utc_ms, close_utc_ms, open, high, low, close, tick_count, status "
                "FROM read_parquet(?) WHERE close_utc_ms > ? AND close_utc_ms <= ? "
                "ORDER BY open_utc_ms",
                [str(self._bars_path(dataset_id, timeframe)), after_utc_ms, closed_by_utc_ms],
            )
            .fetchall()
        )
        return [BarRow(*row) for row in rows]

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
        row = (
            self._db.cursor()
            .execute(
                "SELECT arg_min(open, open_utc_ms), max(high), min(low), "
                "arg_max(close, open_utc_ms), sum(tick_count), count(*) "
                "FROM read_parquet(?) WHERE open_utc_ms >= ? AND close_utc_ms <= ?",
                [str(self._bars_path(dataset_id, Timeframe.M1)), bucket_open, cursor_utc_ms],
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
        columns = (
            self._db.cursor()
            .execute(
                "SELECT ts_utc_ms, seq, bid, ask FROM read_parquet(?) "
                "WHERE ts_utc_ms >= ? AND ts_utc_ms < ? ORDER BY ts_utc_ms, seq",
                [self._ticks_glob(dataset_id), from_utc_ms, before_utc_ms],
            )
            .fetchnumpy()
        )
        return TickBatch(
            *(
                np.asarray(columns[name], dtype=np.int64)
                for name in ("ts_utc_ms", "seq", "bid", "ask")
            )
        )

    def last_tick_before(self, dataset_id: str, utc_ms: int) -> TickRow | None:
        """The latest tick strictly before ``utc_ms``: the quote known at that instant."""
        # The one-minute bars say where the last tick is without scanning the ticks.
        bar = (
            self._db.cursor()
            .execute(
                "SELECT max(open_utc_ms) FROM read_parquet(?) WHERE open_utc_ms < ?",
                [str(self._bars_path(dataset_id, Timeframe.M1)), utc_ms],
            )
            .fetchone()
        )
        if bar is None or bar[0] is None:
            return None
        row = (
            self._db.cursor()
            .execute(
                "SELECT ts_utc_ms, seq, bid, ask FROM read_parquet(?) "
                "WHERE ts_utc_ms >= ? AND ts_utc_ms < ? ORDER BY ts_utc_ms DESC, seq DESC LIMIT 1",
                [self._ticks_glob(dataset_id), int(bar[0]), utc_ms],
            )
            .fetchone()
        )
        return TickRow(*(int(v) for v in row)) if row else None

    def _ticks_glob(self, dataset_id: str) -> str:
        if dataset_id not in self._manifests:
            raise KeyError(dataset_id)
        return str(self._root / dataset_id / "ticks" / "*" / "*" / "ticks.parquet")

    def _bars_path(self, dataset_id: str, timeframe: Timeframe) -> Path:
        if dataset_id not in self._manifests:
            raise KeyError(dataset_id)
        return self._root / dataset_id / "bars" / f"timeframe={timeframe.value}" / "bars.parquet"
