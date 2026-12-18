"""Read-only access to imported datasets (DuckDB over Parquet)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import duckdb

from app.domain.market.timeframe import Timeframe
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

    def _bars_path(self, dataset_id: str, timeframe: Timeframe) -> Path:
        if dataset_id not in self._manifests:
            raise KeyError(dataset_id)
        return self._root / dataset_id / "bars" / f"timeframe={timeframe.value}" / "bars.parquet"
