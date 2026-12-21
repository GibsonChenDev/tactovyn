"""Exness archive addressing and download handling (no network: the opener is injected)."""

from __future__ import annotations

import io
import urllib.error
from pathlib import Path

import pytest

from app.infrastructure.marketdata.exness import (
    DownloadError,
    archive_url,
    download_month,
    month_range,
)


def test_archive_url() -> None:
    assert (
        archive_url("EURUSD", 2025, 3)
        == "https://ticks.ex2archive.com/ticks/EURUSD/2025/03/Exness_EURUSD_2025_03.zip"
    )


def test_month_range_crosses_years() -> None:
    assert month_range((2024, 11), (2025, 2)) == [(2024, 11), (2024, 12), (2025, 1), (2025, 2)]
    assert month_range((2025, 3), (2025, 3)) == [(2025, 3)]
    with pytest.raises(ValueError):
        month_range((2025, 4), (2025, 3))


class _Response(io.BytesIO):
    def __enter__(self) -> _Response:
        return self


def test_download_writes_file_and_reuses_it(tmp_path: Path) -> None:
    calls: list[str] = []

    def opener(request, timeout):  # type: ignore[no-untyped-def]
        calls.append(request.full_url)
        return _Response(b"zip-bytes")

    path = download_month("XAUUSD", 2025, 3, tmp_path, opener=opener)
    assert path.name == "Exness_XAUUSD_2025_03.zip"
    assert path.read_bytes() == b"zip-bytes"
    download_month("XAUUSD", 2025, 3, tmp_path, opener=opener)
    assert len(calls) == 1  # second call reused the file


def test_missing_month_and_network_failure_leave_no_file(tmp_path: Path) -> None:
    def not_found(request, timeout):  # type: ignore[no-untyped-def]
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", None, None)  # type: ignore[arg-type]

    def offline(request, timeout):  # type: ignore[no-untyped-def]
        raise urllib.error.URLError("no route")

    with pytest.raises(DownloadError, match="沒有"):
        download_month("EURUSD", 2031, 1, tmp_path, opener=not_found)
    with pytest.raises(DownloadError, match="無法連線"):
        download_month("EURUSD", 2025, 3, tmp_path, opener=offline)
    assert list(tmp_path.iterdir()) == []


def test_spans_end_at_the_last_finished_month_and_know_their_holes() -> None:
    from app.domain.market.instrument import SUPPORTED_SYMBOLS
    from app.infrastructure.marketdata.exness import ARCHIVE_SPANS, archive_spans, span_of

    assert set(ARCHIVE_SPANS) == set(SUPPORTED_SYMBOLS)
    assert archive_spans("BTCUSD", (2026, 12)) == [((2017, 10), (2026, 11))]
    assert archive_spans("BTCUSD", (2026, 1)) == [((2017, 10), (2025, 12))]
    assert archive_spans("SOLUSD", (2026, 12)) == [
        ((2021, 10), (2024, 7)),
        ((2025, 10), (2026, 11)),
    ]
    # A span that has not begun yet is not offered.
    assert archive_spans("SOLUSD", (2025, 10)) == [((2021, 10), (2024, 7))]
    assert span_of("SOLUSD", (2024, 7), (2026, 12)) == ((2021, 10), (2024, 7))
    assert span_of("SOLUSD", (2025, 2), (2026, 12)) is None
    assert span_of("ETHUSD", (2019, 7), (2026, 12)) is None
    assert span_of("GBPUSD", (2025, 2), (2026, 12)) is None
