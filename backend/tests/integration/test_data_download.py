"""Downloading Exness months from inside the application. No network: the archive host
is replaced by an opener that serves locally generated files in the Exness layout."""

from __future__ import annotations

import datetime as dt
import io
import threading
import urllib.error
import zipfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.application.market_data import MonthFetcher
from app.config import Settings
from app.infrastructure.marketdata.synthetic import generate_ticks, write_csv
from app.main import create_app
from tests.integration.support import make_client

TODAY = dt.date(2025, 5, 14)


def month_zip(tmp: Path, symbol: str, year: int, month: int) -> bytes:
    """Three days of generated ticks, zipped the way Exness publishes a month."""
    start = dt.date(year, month, 3)
    ts, bid, ask = generate_ticks(symbol, start, start + dt.timedelta(days=3))
    csv_path = tmp / f"Exness_{symbol}_{year}_{month:02d}.csv"
    write_csv(csv_path, symbol, ts, bid, ask)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(csv_path, csv_path.name)
    return buffer.getvalue()


class Response(io.BytesIO):
    def __init__(self, data: bytes) -> None:
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self) -> Response:
        return self


class Archive:
    """Stands in for ticks.ex2archive.com."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.requests: list[str] = []
        self.missing: set[str] = set()
        self.hold = threading.Event()
        self.hold.set()

    def __call__(self, request: Any, timeout: float) -> Response:
        self.requests.append(request.full_url)
        self.hold.wait(10)
        name = request.full_url.rsplit("/", 1)[1]
        _, symbol, year, month = name.removesuffix(".zip").split("_")
        if f"{year}-{month}" in self.missing:
            raise urllib.error.HTTPError(request.full_url, 404, "Not Found", None, None)  # type: ignore[arg-type]
        return Response(month_zip(self.tmp, symbol, int(year), int(month)))


@pytest.fixture
def archive(tmp_path: Path) -> Archive:
    (tmp_path / "src").mkdir()
    return Archive(tmp_path / "src")


def fetcher_for(app: Any, tmp_path: Path, archive: Archive) -> MonthFetcher:
    from app.application.sessions import complete_waiting

    store, factory = app.state.market_store, app.state.session_factory
    fetcher = MonthFetcher(
        store,
        tmp_path / "market",
        tmp_path / "data" / "raw" / "exness",
        opener=archive,
        today=lambda: TODAY,
        on_month_ready=lambda _s, _m: complete_waiting(factory, store),
    )
    app.state.month_fetcher = fetcher
    return fetcher


@pytest.fixture
def app_client(tmp_path: Path, archive: Archive) -> TestClient:
    market = tmp_path / "market"
    settings = Settings(
        market_data_dir=market,
        data_dir=tmp_path / "data",
        database_url="",
        frontend_dist_dir=tmp_path / "none",
        auto_worker=False,
        data_download=True,
    )
    app = create_app(settings)
    app.state.month_fetcher.stop()  # replaced by one that never reaches the network
    fetcher_for(app, tmp_path, archive)
    return TestClient(app)


def fetcher(api: TestClient) -> MonthFetcher:
    result: MonthFetcher = api.app.state.month_fetcher  # type: ignore[attr-defined]
    return result


def start(api: TestClient, **body: str) -> Any:
    return api.post("/api/v1/data/download", json=body)


def test_each_month_becomes_its_own_dataset_and_is_fetched_once(
    app_client: TestClient, archive: Archive, tmp_path: Path
) -> None:
    api = app_client
    idle = api.get("/api/v1/data/download").json()
    assert (idle["available"], idle["queued"], idle["downloading"]) == (True, [], None)
    assert api.get("/api/v1/datasets").json() == []

    archive.hold.clear()  # keep the first request waiting so the running state is visible
    response = start(api, symbol="EURUSD", first_month="2025-03", last_month="2025-04")
    assert response.status_code == 202, response.text
    body = response.json()
    assert [m["month"] for m in body["added"]] == ["2025-03", "2025-04"]
    assert [m["month"] for m in body["queued"]] == ["2025-03", "2025-04"]
    # Another symbol simply joins the queue.
    assert (
        start(api, symbol="XAUUSD", first_month="2025-03", last_month="2025-03").status_code == 202
    )
    while archive.requests == []:
        pass
    running = api.get("/api/v1/data/download").json()
    assert (running["downloading"]["symbol"], running["downloading"]["month"]) == (
        "EURUSD",
        "2025-03",
    )
    archive.hold.set()
    assert fetcher(api).wait_idle(60)

    done = api.get("/api/v1/data/download").json()
    assert (done["queued"], done["failed"], done["downloading"], done["importing"]) == (
        [],
        [],
        None,
        None,
    )
    assert [(m["symbol"], m["month"]) for m in done["finished"]] == [
        ("EURUSD", "2025-03"),
        ("EURUSD", "2025-04"),
        ("XAUUSD", "2025-03"),
    ]
    datasets = sorted(d["id"] for d in api.get("/api/v1/datasets").json())
    assert datasets == ["exness-eurusd-202503", "exness-eurusd-202504", "exness-xauusd-202503"]
    # The archives are not kept once imported: the dataset is the copy that is kept.
    assert list((tmp_path / "data" / "raw" / "exness").glob("*")) == []

    # Asking for months that are all here is refused; nothing is downloaded twice.
    repeat = start(api, symbol="EURUSD", first_month="2025-03", last_month="2025-04")
    assert (repeat.status_code, repeat.json()["code"]) == (409, "DATASET_EXISTS")
    # A range overlapping them fetches only the new month.
    more = start(api, symbol="EURUSD", first_month="2025-02", last_month="2025-04").json()
    assert [m["month"] for m in more["added"]] == ["2025-02"]
    assert fetcher(api).wait_idle(60)
    assert len(archive.requests) == 4


def test_a_long_range_has_no_month_limit(app_client: TestClient, archive: Archive) -> None:
    response = start(app_client, symbol="EURUSD", first_month="2023-01", last_month="2025-04")
    assert response.status_code == 202, response.text
    assert len(response.json()["added"]) == 28
    assert fetcher(app_client).wait_idle(120)
    ids = {d["id"] for d in app_client.get("/api/v1/datasets").json()}
    assert len(ids) == 28


def test_a_month_exness_does_not_have_fails_cleanly(
    app_client: TestClient, archive: Archive, tmp_path: Path
) -> None:
    archive.missing.add("2025-04")
    assert (
        start(app_client, symbol="XAUUSD", first_month="2025-03", last_month="2025-04").status_code
        == 202
    )
    assert fetcher(app_client).wait_idle(60)
    status = app_client.get("/api/v1/data/download").json()
    assert [(f["month"], "Exness 沒有 XAUUSD 2025-04" in f["error"]) for f in status["failed"]] == [
        ("2025-04", True)
    ]
    assert [d["id"] for d in app_client.get("/api/v1/datasets").json()] == ["exness-xauusd-202503"]
    assert not (tmp_path / "market" / "exness-xauusd-202504").exists()
    assert not list((tmp_path / "data" / "raw" / "exness").glob("*.part"))
    # Asking again retries only the month that failed.
    archive.missing.clear()
    retry = start(app_client, symbol="XAUUSD", first_month="2025-03", last_month="2025-04")
    assert [m["month"] for m in retry.json()["added"]] == ["2025-04"]
    assert fetcher(app_client).wait_idle(60)
    assert app_client.get("/api/v1/data/download").json()["failed"] == []


def test_months_exness_never_published_are_left_out_of_a_range(
    app_client: TestClient, archive: Archive
) -> None:
    archive.hold.clear()
    response = start(app_client, symbol="SOLUSD", first_month="2024-06", last_month="2024-10")
    assert response.status_code == 202, response.text
    assert [m["month"] for m in response.json()["added"]] == ["2024-06", "2024-07"]
    archive.hold.set()
    assert fetcher(app_client).wait_idle(60)
    assert [d["id"] for d in app_client.get("/api/v1/datasets").json()] == [
        "exness-solusd-202406",
        "exness-solusd-202407",
    ]


def _body(symbol: str, first: str, last: str) -> dict[str, str]:
    return {"symbol": symbol, "first_month": first, "last_month": last}


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (_body("GBPUSD", "2025-03", "2025-03"), "UNSUPPORTED_SYMBOL"),
        (_body("EURUSD", "2025-04", "2025-03"), "INVALID_MONTH_RANGE"),
        (_body("EURUSD", "2025-05", "2025-05"), "MONTH_NOT_COMPLETE"),
        (_body("EURUSD", "1999-01", "1999-01"), "INVALID_MONTH"),
        (_body("EURUSD", "2015-01", "2015-08"), "MONTH_OUTSIDE_ARCHIVE"),
        (_body("SOLUSD", "2024-09", "2025-04"), "MONTH_OUTSIDE_ARCHIVE"),
    ],
)
def test_requests_that_cannot_work_are_refused_before_anything_starts(
    app_client: TestClient, archive: Archive, body: dict[str, str], code: str
) -> None:
    response = start(app_client, **body)
    assert (response.status_code, response.json()["code"]) == (422, code)
    assert archive.requests == []
    assert app_client.get("/api/v1/data/download").json()["queued"] == []
    assert (
        start(app_client, symbol="EURUSD", first_month="2025-3", last_month="2025-03").status_code
        == 422
    )


def test_the_report_service_offers_no_download(market_root: Path, tmp_path: Path) -> None:
    api = make_client(market_root, tmp_path)  # data_download off
    assert api.get("/api/v1/data/download").json()["available"] is False
    response = start(api, symbol="EURUSD", first_month="2025-03", last_month="2025-03")
    assert (response.status_code, response.json()["code"]) == (404, "DOWNLOAD_UNAVAILABLE")
