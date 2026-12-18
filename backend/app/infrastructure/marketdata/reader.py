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
        limit: int = 1000,
    ) -> list[BarRow]:
        """Up to ``limit`` bars with ``open < before``, returned oldest first."""
        if dataset_id not in self._manifests:
            raise KeyError(dataset_id)
        path = self._root / dataset_id / "bars" / f"timeframe={timeframe.value}" / "bars.parquet"
        where = "WHERE open_utc_ms < ?" if before_utc_ms is not None else ""
        params: list[object] = [str(path)]
        if before_utc_ms is not None:
            params.append(before_utc_ms)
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
