"""M0 performance baseline. Run: uv run python scripts/benchmark_m0.py

Measures, on the current machine, the cost of the data pipeline and of a plain
Python pass over one month of ticks (the lower bound for a tick-by-tick engine).
Results are machine dependent; record the hardware next to the numbers.
"""

from __future__ import annotations

import datetime as dt
import os
import platform
import resource
import statistics
import tempfile
import time
from pathlib import Path

import pyarrow.parquet as pq

from app.domain.market.timeframe import TIMEFRAMES
from app.infrastructure.marketdata.importer import ImportRequest, import_dataset
from app.infrastructure.marketdata.reader import MarketDataStore
from app.infrastructure.marketdata.synthetic import generate_ticks, write_csv

START, END_EXCLUSIVE = dt.date(2025, 3, 1), dt.date(2025, 4, 1)


def peak_rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def main() -> None:
    print(
        f"machine: {platform.machine()} · {os.cpu_count()} vCPU · Python {platform.python_version()}"
    )
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for symbol in ("EURUSD", "XAUUSD"):
            t0 = time.perf_counter()
            ts, bid, ask = generate_ticks(symbol, START, END_EXCLUSIVE)
            csv_path = root / f"{symbol}.csv"
            write_csv(csv_path, symbol, ts, bid, ask)
            t1 = time.perf_counter()
            manifest = import_dataset(
                ImportRequest(
                    dataset_id=f"bench-{symbol.lower()}",
                    label="bench",
                    symbol=symbol,
                    provider="bench",
                    quote_group="bench",
                    synthetic=True,
                    permission_status="SYNTHETIC_NO_LICENSE_REQUIRED",
                    source_files=(csv_path,),
                    output_root=root / "market",
                )
            )
            t2 = time.perf_counter()
            dataset_dir = root / "market" / manifest.id
            tick_bytes = sum(f.bytes for f in manifest.files if f.path.startswith("ticks"))
            bar_bytes = sum(f.bytes for f in manifest.files if f.path.startswith("bars"))
            print(
                f"{symbol}: {manifest.quality.tick_count:,} ticks/month · csv {csv_path.stat().st_size / 1e6:.0f} MB"
                f" · ticks parquet {tick_bytes / 1e6:.1f} MB · bars parquet {bar_bytes / 1e6:.2f} MB"
                f" · generate {t1 - t0:.1f}s · import+8TF {t2 - t1:.1f}s · peak RSS {peak_rss_mb():.0f} MB"
            )

            # Plain Python pass over every tick: the floor for a tick-by-tick event loop.
            table = pq.read_table(next((dataset_dir / "ticks").rglob("ticks.parquet")))
            bids = table["bid"].to_numpy()
            asks = table["ask"].to_numpy()
            t3 = time.perf_counter()
            hits = 0
            level = int(bids[0]) + 50
            for b, a in zip(bids.tolist(), asks.tolist(), strict=True):
                if b >= level or a <= level - 100:
                    hits += 1
            t4 = time.perf_counter()
            print(
                f"  python tick loop: {t4 - t3:.2f}s for one month"
                f" ({manifest.quality.tick_count / (t4 - t3) / 1e6:.1f} M ticks/s, {hits:,} trigger checks true)"
            )

            store = MarketDataStore(root / "market")
            for timeframe in TIMEFRAMES:
                samples = []
                for _ in range(20):
                    t5 = time.perf_counter()
                    rows = store.read_bars(manifest.id, timeframe, limit=1000)
                    samples.append((time.perf_counter() - t5) * 1000)
                samples.sort()
                print(
                    f"  read 1000 {timeframe:>3} bars: median {statistics.median(samples):.1f} ms"
                    f" · p95 {samples[18]:.1f} ms · rows {len(rows)}"
                )


if __name__ == "__main__":
    main()
