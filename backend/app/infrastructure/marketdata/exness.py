"""Download monthly tick-history archives from Exness' public archive host.

Each month is one zip holding one CSV (``"Exness","Symbol","Timestamp","Bid","Ask"``,
UTC timestamps), the same files the Tick History page on exness.com offers.
The data is for the user's own research; it is not redistributed with the app.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

ARCHIVE_HOST = "https://ticks.ex2archive.com"
_TIMEOUT_SECONDS = 120
_CHUNK_BYTES = 1 << 18


#: The months of each symbol that Exness' archive holds complete and on today's price
#: scale, as inclusive (first, last) spans; a last of None means "still published".
#: Checked against the archive on 2026-12-21, every month of every symbol. Left out:
#: a first or last month that only has some of its days, ETHUSD and LTCUSD before
#: 2019-08 (quoted at a tenth and a hundredth of the price until 2019-07-11), and
#: SOLUSD from 2024-08-08 to 2025-09-30, which Exness did not publish.
Span = tuple[tuple[int, int], tuple[int, int] | None]
ARCHIVE_SPANS: dict[str, tuple[Span, ...]] = {
    "EURUSD": (((2015, 9), None),),
    "XAUUSD": (((2015, 9), None),),
    "BTCUSD": (((2017, 10), None),),
    "ETHUSD": (((2019, 8), None),),
    "XRPUSD": (((2018, 4), None),),
    "LTCUSD": (((2019, 8), None),),
    "SOLUSD": (((2021, 10), (2024, 7)), ((2025, 10), None)),
    "USTEC": (((2019, 9), None),),
    "US500": (((2019, 9), None),),
    "USOIL": (((2019, 3), None),),
}


def archive_spans(
    symbol: str, today_month: tuple[int, int]
) -> list[tuple[tuple[int, int], tuple[int, int]]]:
    """The spans of ``symbol`` with every open end closed at the last finished month
    (Exness publishes a month once it is over). Spans that have not begun are left out."""
    year, month = today_month
    last_finished = (year - 1, 12) if month == 1 else (year, month - 1)
    spans = []
    for first, last in ARCHIVE_SPANS.get(symbol, ()):
        end = last_finished if last is None else min(last, last_finished)
        if first <= end:
            spans.append((first, end))
    return spans


def span_of(
    symbol: str, month: tuple[int, int], today_month: tuple[int, int]
) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """The span that holds ``month``, or None when Exness has no file for it."""
    for first, last in archive_spans(symbol, today_month):
        if first <= month <= last:
            return first, last
    return None


class DownloadError(Exception):
    pass


def month_range(first: tuple[int, int], last: tuple[int, int]) -> list[tuple[int, int]]:
    """Inclusive list of (year, month) from ``first`` to ``last``."""
    if first > last:
        raise ValueError("first month must not be after last month")
    months: list[tuple[int, int]] = []
    year, month = first
    while (year, month) <= last:
        months.append((year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


def archive_name(symbol: str, year: int, month: int) -> str:
    return f"Exness_{symbol}_{year}_{month:02d}.zip"


def archive_url(symbol: str, year: int, month: int) -> str:
    return f"{ARCHIVE_HOST}/ticks/{symbol}/{year}/{month:02d}/{archive_name(symbol, year, month)}"


def download_month(
    symbol: str,
    year: int,
    month: int,
    target_dir: Path,
    *,
    opener: Callable[..., object] = urllib.request.urlopen,
    on_progress: Callable[[int, int | None], None] | None = None,
) -> Path:
    """Download one month to ``target_dir``; an existing file is reused.

    ``on_progress(bytes_so_far, total_bytes)`` is called as data arrives; the total is
    None when the server does not state it."""
    target = target_dir / archive_name(symbol, year, month)
    if target.is_file() and target.stat().st_size > 0:
        return target
    target_dir.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    url = archive_url(symbol, year, month)
    request = urllib.request.Request(url, headers={"User-Agent": "tactovyn-data-import"})
    try:
        with opener(request, timeout=_TIMEOUT_SECONDS) as response, partial.open("wb") as out:  # type: ignore[attr-defined]
            length = getattr(response, "headers", {}).get("Content-Length")
            total = int(length) if length and str(length).isdigit() else None
            done = 0
            while chunk := response.read(_CHUNK_BYTES):
                out.write(chunk)
                done += len(chunk)
                if on_progress:
                    on_progress(done, total)
    except urllib.error.HTTPError as exc:
        partial.unlink(missing_ok=True)
        if exc.code == 404:
            raise DownloadError(f"Exness 沒有 {symbol} {year}-{month:02d} 的資料檔。") from exc
        raise DownloadError(f"下載 {symbol} {year}-{month:02d} 失敗（HTTP {exc.code}）。") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        partial.unlink(missing_ok=True)
        raise DownloadError(f"下載 {symbol} {year}-{month:02d} 失敗：無法連線到 Exness。") from exc
    partial.replace(target)
    return target
