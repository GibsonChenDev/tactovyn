"""Getting market data onto this computer: download Exness months and import them.

The command line and the in-app download run the same function. The data is the user's
own copy for research; it is never bundled with or sent anywhere by the application.
"""

from __future__ import annotations

import datetime as dt
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from app.application.errors import Conflict, Invalid
from app.domain.market.instrument import SUPPORTED_SYMBOLS
from app.infrastructure.marketdata.exness import DownloadError, download_month, month_range
from app.infrastructure.marketdata.importer import DatasetImportError, ImportRequest, import_dataset
from app.infrastructure.marketdata.manifest import DatasetManifest
from app.infrastructure.marketdata.reader import MarketDataStore

Month = tuple[int, int]
#: The importer holds a dataset's ticks in memory while it sorts, checks and writes them.
#: Measured: three months of XAUUSD (20.9 million ticks) peak at about 1.9 GB; EURUSD is
#: several times smaller. Six months of gold is therefore roughly 4 GB (not measured).
MAX_MONTHS = 6
FIRST_YEAR = 2015

Phase = Literal["DOWNLOADING", "IMPORTING"]


@dataclass(frozen=True, slots=True)
class Progress:
    phase: Phase
    #: 1-based month being downloaded, of ``months`` in all.
    month_index: int
    months: int
    month: Month
    bytes_done: int = 0
    bytes_total: int | None = None


def exness_dataset_id(symbol: str, first: Month, last: Month) -> str:
    start = f"exness-{symbol.lower()}-{first[0]}{first[1]:02d}"
    return start if first == last else f"{start}-{last[0]}{last[1]:02d}"


def month_text(month: Month) -> str:
    return f"{month[0]}-{month[1]:02d}"


def import_exness(
    *,
    symbol: str,
    first: Month,
    last: Month,
    raw_dir: Path,
    market_root: Path,
    on_progress: Callable[[Progress], None] | None = None,
    opener: Callable[..., object] | None = None,
) -> DatasetManifest:
    """Download ``first``..``last`` (inclusive) and import them as one immutable dataset.
    Months already downloaded are reused. Raises DownloadError or DatasetImportError."""
    months = month_range(first, last)
    notify = on_progress or (lambda _progress: None)
    extra: dict[str, Any] = {"opener": opener} if opener else {}
    files = []
    for index, (year, month) in enumerate(months, start=1):
        base = Progress("DOWNLOADING", index, len(months), (year, month))
        notify(base)

        def report(done: int, total: int | None, base: Progress = base) -> None:
            notify(replace(base, bytes_done=done, bytes_total=total))

        files.append(download_month(symbol, year, month, raw_dir, on_progress=report, **extra))
    notify(Progress("IMPORTING", len(months), len(months), months[-1]))
    label = f"Exness {symbol} {month_text(first)}"
    return import_dataset(
        ImportRequest(
            dataset_id=exness_dataset_id(symbol, first, last),
            label=label if first == last else f"{label} – {month_text(last)}",
            symbol=symbol,
            provider="Exness",
            quote_group="ticks.ex2archive.com public archive (quote group not stated)",
            synthetic=False,
            permission_status="UNVERIFIED",
            source_files=tuple(files),
            output_root=market_root,
            notes=(
                "Downloaded from Exness' public tick-history archive for own research use.",
                "Exness describes this data as indicative; not tied to one trading server.",
            ),
        )
    )


JobState = Literal["RUNNING", "COMPLETED", "FAILED"]


@dataclass(slots=True)
class DownloadJob:
    id: str
    symbol: str
    first: Month
    last: Month
    dataset_id: str
    state: JobState = "RUNNING"
    progress: Progress | None = None
    error: str | None = None
    started_at: dt.datetime = field(default_factory=lambda: dt.datetime.now(dt.UTC))
    finished_at: dt.datetime | None = None


class DownloadManager:
    """One download at a time, in a background thread of this process. The job is kept in
    memory only: after a restart nothing is half-imported (the importer writes a dataset
    all at once) and finished monthly files are reused, so the user simply starts again."""

    def __init__(
        self,
        store: MarketDataStore,
        market_root: Path,
        raw_dir: Path,
        *,
        opener: Callable[..., object] | None = None,
        today: Callable[[], dt.date] = lambda: dt.datetime.now(dt.UTC).date(),
    ) -> None:
        self._store = store
        self._market_root = market_root
        self._raw_dir = raw_dir
        self._opener = opener
        self._today = today
        self._lock = threading.Lock()
        self._job: DownloadJob | None = None
        self._thread: threading.Thread | None = None

    @property
    def job(self) -> DownloadJob | None:
        """The running download, or the last one that ended."""
        return self._job

    def check(self, symbol: str, first: Month, last: Month) -> str:
        """The dataset id the request would create; raises when it cannot be done."""
        if symbol not in SUPPORTED_SYMBOLS:
            raise Invalid(f"不支援的商品：{symbol}。", code="UNSUPPORTED_SYMBOL")
        for year, month in (first, last):
            if not (FIRST_YEAR <= year <= 2100 and 1 <= month <= 12):
                raise Invalid("月份格式不正確。", code="INVALID_MONTH")
        if first > last:
            raise Invalid("起始月份不能晚於結束月份。", code="INVALID_MONTH_RANGE")
        today = self._today()
        if last >= (today.year, today.month):
            raise Invalid(
                "Exness 只提供已經結束的月份，請選到上個月為止。", code="MONTH_NOT_COMPLETE"
            )
        if len(month_range(first, last)) > MAX_MONTHS:
            raise Invalid(
                f"一次最多下載 {MAX_MONTHS} 個月；更長的期間請分成幾次。", code="TOO_MANY_MONTHS"
            )
        dataset_id = exness_dataset_id(symbol, first, last)
        if (
            self._store.get_dataset(dataset_id) is not None
            or (self._market_root / dataset_id).exists()
        ):
            raise Conflict("這段期間的資料已經下載過了。", code="DATASET_EXISTS")
        return dataset_id

    def start(self, symbol: str, first: Month, last: Month) -> DownloadJob:
        with self._lock:
            if self._job is not None and self._job.state == "RUNNING":
                raise Conflict("已經有一個下載在進行中，請等它完成。", code="DOWNLOAD_RUNNING")
            dataset_id = self.check(symbol, first, last)
            job = DownloadJob(uuid.uuid4().hex, symbol, first, last, dataset_id)
            self._job = job
            self._thread = threading.Thread(
                target=self._run, args=(job,), name="tactovyn-download", daemon=True
            )
            self._thread.start()
            return job

    def wait(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def _run(self, job: DownloadJob) -> None:
        def on_progress(progress: Progress) -> None:
            job.progress = progress

        try:
            manifest = import_exness(
                symbol=job.symbol,
                first=job.first,
                last=job.last,
                raw_dir=self._raw_dir,
                market_root=self._market_root,
                on_progress=on_progress,
                opener=self._opener,
            )
            self._store.add_dataset(manifest.id)
            job.state = "COMPLETED"
        except DownloadError as exc:
            job.error, job.state = str(exc), "FAILED"
        except DatasetImportError as exc:
            job.error, job.state = f"下載的檔案無法匯入：{exc}", "FAILED"
        except Exception as exc:  # the thread must always leave the job in an end state
            job.error, job.state = f"發生未預期的錯誤：{type(exc).__name__}", "FAILED"
        finally:
            job.finished_at = dt.datetime.now(dt.UTC)
