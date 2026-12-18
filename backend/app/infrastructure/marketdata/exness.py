"""Download monthly tick-history archives from Exness' public archive host.

Each month is one zip holding one CSV (``"Exness","Symbol","Timestamp","Bid","Ask"``,
UTC timestamps), the same files the Tick History page on exness.com offers.
The data is for the user's own research; it is not redistributed with the app.
"""

from __future__ import annotations

import shutil
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

ARCHIVE_HOST = "https://ticks.ex2archive.com"
_TIMEOUT_SECONDS = 120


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
) -> Path:
    """Download one month to ``target_dir``; an existing file is reused."""
    target = target_dir / archive_name(symbol, year, month)
    if target.is_file() and target.stat().st_size > 0:
        return target
    target_dir.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    url = archive_url(symbol, year, month)
    request = urllib.request.Request(url, headers={"User-Agent": "tactovyn-data-import"})
    try:
        with opener(request, timeout=_TIMEOUT_SECONDS) as response, partial.open("wb") as out:  # type: ignore[attr-defined]
            shutil.copyfileobj(response, out, length=1 << 20)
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
