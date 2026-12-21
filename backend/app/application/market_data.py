"""Getting market data onto this computer: Exness months, each downloaded and imported once.

Exness publishes one archive per symbol and UTC month, and that is the unit of storage
too: every month becomes its own immutable dataset (``exness-eurusd-202610``) that any
number of backtests share. Importing one month at a time is what bounds memory: the
importer holds one month of ticks while it sorts, checks and writes them (about 1.1 GB
for a busy month of XAUUSD, measured), however long the backtest is.

The command line, the settings page and backtest creation all go through the same
function. The data is the user's own copy for research; it is never bundled with or sent
anywhere by the application.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from app.application.errors import Invalid
from app.application.sessions import exness_prefix, spans_text
from app.domain.market.instrument import SUPPORTED_SYMBOLS
from app.infrastructure.marketdata.exness import (
    DownloadError,
    archive_name,
    download_month,
    span_of,
)
from app.infrastructure.marketdata.importer import DatasetImportError, ImportRequest, import_dataset
from app.infrastructure.marketdata.manifest import DatasetManifest
from app.infrastructure.marketdata.monthly import (
    Month,
    month_dataset_id,
    month_range,
    month_text,
)
from app.infrastructure.marketdata.reader import MarketDataStore

log = logging.getLogger(__name__)

#: How many queued months may be downloaded ahead of the one being imported. Download and
#: import take about as long as each other, so overlapping them nearly halves the wait.
DOWNLOAD_AHEAD = 2

Phase = Literal["DOWNLOADING", "IMPORTING"]


def exness_month_id(symbol: str, month: Month) -> str:
    return month_dataset_id(exness_prefix(symbol), month)


def check_months(symbol: str, first: Month, last: Month, today: dt.date) -> list[Month]:
    """The months of ``first``..``last`` that Exness has; raises when it has none of them.
    Months inside the range that Exness never published are left out, not an error."""
    if symbol not in SUPPORTED_SYMBOLS:
        raise Invalid(f"不支援的商品：{symbol}。", code="UNSUPPORTED_SYMBOL")
    for year, month in (first, last):
        if not (2000 <= year <= 2100 and 1 <= month <= 12):
            raise Invalid("月份格式不正確。", code="INVALID_MONTH")
    if first > last:
        raise Invalid("起始月份不能晚於結束月份。", code="INVALID_MONTH_RANGE")
    this_month = (today.year, today.month)
    if last >= this_month:
        raise Invalid("Exness 只提供已經結束的月份，請選到上個月為止。", code="MONTH_NOT_COMPLETE")
    months = [m for m in month_range(first, last) if span_of(symbol, m, this_month)]
    if not months:
        raise Invalid(
            f"{symbol} 在這段期間沒有 Exness 資料。"
            f"有資料的期間：{spans_text(symbol, this_month)}。",
            code="MONTH_OUTSIDE_ARCHIVE",
        )
    return months


def import_exness_month(
    *,
    symbol: str,
    month: Month,
    raw_dir: Path,
    market_root: Path,
    on_progress: Callable[[int, int | None], None] | None = None,
    opener: Callable[..., object] | None = None,
) -> DatasetManifest:
    """Download (unless already downloaded) and import one month as its own dataset.

    The archive is deleted once the month is imported: the dataset is the kept copy and
    its manifest records the archive's hash. Raises DownloadError or DatasetImportError.
    """
    raw = fetch_archive(symbol, month, raw_dir, on_progress=on_progress, opener=opener)
    return import_archive(symbol, month, raw, market_root)


def fetch_archive(
    symbol: str,
    month: Month,
    raw_dir: Path,
    *,
    on_progress: Callable[[int, int | None], None] | None = None,
    opener: Callable[..., object] | None = None,
) -> Path:
    extra: dict[str, Any] = {"opener": opener} if opener else {}
    return download_month(symbol, *month, raw_dir, on_progress=on_progress, **extra)


def import_archive(symbol: str, month: Month, raw: Path, market_root: Path) -> DatasetManifest:
    try:
        manifest = import_dataset(
            ImportRequest(
                dataset_id=exness_month_id(symbol, month),
                label=f"Exness {symbol} {month_text(month)}",
                symbol=symbol,
                provider="Exness",
                quote_group="ticks.ex2archive.com public archive (quote group not stated)",
                synthetic=False,
                permission_status="UNVERIFIED",
                source_files=(raw,),
                output_root=market_root,
                month=month,
                notes=(
                    "Downloaded from Exness' public tick-history archive for own research use.",
                    "Exness describes this data as indicative; not tied to one trading server.",
                ),
            )
        )
    except DatasetImportError:
        # A damaged download must not be reused by the next attempt.
        raw.unlink(missing_ok=True)
        raise
    raw.unlink(missing_ok=True)
    return manifest


# ----------------------------------------------------------------------- fetcher

Key = tuple[str, Month]
MonthState = Literal["READY", "QUEUED", "DOWNLOADING", "IMPORTING", "FAILED", "MISSING"]


@dataclass(frozen=True, slots=True)
class Activity:
    """What the fetcher is doing with one month right now."""

    phase: Phase
    symbol: str
    month: Month
    bytes_done: int = 0
    bytes_total: int | None = None


@dataclass(frozen=True, slots=True)
class Failure:
    symbol: str
    month: Month
    error: str
    at: dt.datetime


@dataclass(frozen=True, slots=True)
class FetchStatus:
    downloading: Activity | None
    importing: Activity | None
    #: Months still to fetch, in the order they will be fetched (the active ones included).
    queued: list[Key]
    failed: list[Failure]
    #: Months that finished since the program started, most recent last.
    finished: list[Key] = field(default_factory=list)


class MonthFetcher:
    """Downloads and imports Exness months in the background, one import at a time.

    Months are queued in the order they are needed; asking for a month that is already
    stored, queued or in progress changes nothing, so backtests that need the same month
    share one download. A month that fails stays failed (with its message) until it is
    asked for again. The queue lives in memory only: on start the application asks again
    for every month a waiting backtest still needs, and a month is either fully imported
    or absent, never half-written.
    """

    def __init__(
        self,
        store: MarketDataStore,
        market_root: Path,
        raw_dir: Path,
        *,
        opener: Callable[..., object] | None = None,
        today: Callable[[], dt.date] = lambda: dt.datetime.now(dt.UTC).date(),
        on_month_ready: Callable[[str, Month], object] | None = None,
    ) -> None:
        self._store = store
        self._market_root = market_root
        self._raw_dir = raw_dir
        self._opener = opener
        self.today = today
        self.on_month_ready = on_month_ready
        self._lock = threading.Condition()
        self._queue: list[Key] = []
        self._downloaded: set[Key] = set()
        self._downloading: Activity | None = None
        self._importing: Activity | None = None
        self._failed: dict[Key, Failure] = {}
        self._finished: list[Key] = []
        self._stop = False
        self._threads: list[threading.Thread] = []

    # -- asking -------------------------------------------------------------------

    def is_stored(self, symbol: str, month: Month) -> bool:
        return self._store.has_dataset(exness_month_id(symbol, month))

    def request(self, symbol: str, months: Iterable[Month], *, first: bool = False) -> list[Month]:
        """Queue the months that are not stored yet, keeping the given order. ``first``
        puts them ahead of months queued earlier. Returns the months that were queued."""
        wanted = [m for m in dict.fromkeys(months) if not self.is_stored(symbol, m)]
        with self._lock:
            added: list[Key] = []
            for month in wanted:
                key = (symbol, month)
                self._failed.pop(key, None)
                if key in self._queue:
                    if first and not self._active(key):
                        self._queue.remove(key)
                        added.append(key)
                    continue
                added.append(key)
            if first:
                active = [k for k in self._queue if self._active(k)]
                rest = [k for k in self._queue if not self._active(k)]
                self._queue = active + added + rest
            else:
                self._queue.extend(added)
            self._lock.notify_all()
            self._ensure_threads()
            return [month for _, month in added]

    def state_of(self, symbol: str, month: Month) -> MonthState:
        if self.is_stored(symbol, month):
            return "READY"
        key = (symbol, month)
        with self._lock:
            if key in self._failed:
                return "FAILED"
            if self._importing and (self._importing.symbol, self._importing.month) == key:
                return "IMPORTING"
            if self._downloading and (self._downloading.symbol, self._downloading.month) == key:
                return "DOWNLOADING"
            return "QUEUED" if key in self._queue else "MISSING"

    def failure(self, symbol: str, month: Month) -> Failure | None:
        with self._lock:
            return self._failed.get((symbol, month))

    def activity(self, symbol: str, month: Month) -> Activity | None:
        with self._lock:
            for activity in (self._importing, self._downloading):
                if activity and (activity.symbol, activity.month) == (symbol, month):
                    return activity
        return None

    def status(self) -> FetchStatus:
        with self._lock:
            return FetchStatus(
                downloading=self._downloading,
                importing=self._importing,
                queued=list(self._queue),
                failed=sorted(self._failed.values(), key=lambda f: f.at),
                finished=list(self._finished[-50:]),
            )

    @property
    def busy(self) -> bool:
        with self._lock:
            return bool(self._queue)

    def wait_idle(self, timeout: float = 60) -> bool:
        """Block until nothing is queued (for tests and the command line)."""
        with self._lock:
            return self._lock.wait_for(lambda: not self._queue, timeout)

    def stop(self) -> None:
        with self._lock:
            self._stop = True
            self._lock.notify_all()

    # -- working ------------------------------------------------------------------

    def _active(self, key: Key) -> bool:
        return any(
            a is not None and (a.symbol, a.month) == key
            for a in (self._downloading, self._importing)
        )

    def _ensure_threads(self) -> None:
        if self._threads:
            return
        for target, name in (
            (self._download_loop, "tactovyn-month-download"),
            (self._import_loop, "tactovyn-month-import"),
        ):
            thread = threading.Thread(target=target, name=name, daemon=True)
            thread.start()
            self._threads.append(thread)

    def _next_download(self) -> Key | None:
        for key in self._queue[:DOWNLOAD_AHEAD]:
            if key not in self._downloaded and not self._active(key):
                return key
        return None

    def _next_import(self) -> Key | None:
        for key in self._queue:
            if key in self._downloaded:
                return key
            if not self._active(key):
                return None  # keep the order: wait for the month that comes first
        return None

    def _download_loop(self) -> None:
        while True:
            with self._lock:
                self._lock.wait_for(lambda: self._stop or self._next_download() is not None)
                if self._stop:
                    return
                key = self._next_download()
                assert key is not None
                symbol, month = key
                self._downloading = Activity("DOWNLOADING", symbol, month)
            try:

                def report(done: int, total: int | None, key: Key = key) -> None:
                    with self._lock:
                        if (
                            self._downloading
                            and (
                                self._downloading.symbol,
                                self._downloading.month,
                            )
                            == key
                        ):
                            self._downloading = replace(
                                self._downloading, bytes_done=done, bytes_total=total
                            )

                fetch_archive(symbol, month, self._raw_dir, on_progress=report, opener=self._opener)
            except DownloadError as error:
                self._fail(key, str(error))
            except Exception as error:  # the thread must survive any one month
                log.exception("downloading %s %s failed", symbol, month_text(month))
                self._fail(key, f"下載時發生未預期的錯誤：{type(error).__name__}")
            else:
                with self._lock:
                    self._downloaded.add(key)
            finally:
                with self._lock:
                    self._downloading = None
                    self._lock.notify_all()

    def _import_loop(self) -> None:
        while True:
            with self._lock:
                self._lock.wait_for(lambda: self._stop or self._next_import() is not None)
                if self._stop:
                    return
                key = self._next_import()
                assert key is not None
                symbol, month = key
                self._importing = Activity("IMPORTING", symbol, month)
            ok = False
            try:
                if not self.is_stored(symbol, month):
                    raw = self._raw_dir / archive_name(symbol, *month)
                    manifest = import_archive(symbol, month, raw, self._market_root)
                    self._store.add_dataset(manifest.id)
                ok = True
            except DatasetImportError as error:
                self._fail(key, f"{symbol} {month_text(month)} 的檔案無法匯入：{error}")
            except Exception as error:
                log.exception("importing %s %s failed", symbol, month_text(month))
                self._fail(key, f"匯入時發生未預期的錯誤：{type(error).__name__}")
            finally:
                with self._lock:
                    self._importing = None
                    self._downloaded.discard(key)
                    if ok and key in self._queue:
                        self._queue.remove(key)
                        self._finished.append(key)
                    self._lock.notify_all()
            if ok and self.on_month_ready is not None:
                try:
                    self.on_month_ready(symbol, month)
                except Exception:
                    log.exception("handling the arrival of %s %s failed", symbol, month)

    def _fail(self, key: Key, message: str) -> None:
        with self._lock:
            symbol, month = key
            self._failed[key] = Failure(symbol, month, message, dt.datetime.now(dt.UTC))
            if key in self._queue:
                self._queue.remove(key)
            self._downloaded.discard(key)
            self._lock.notify_all()
