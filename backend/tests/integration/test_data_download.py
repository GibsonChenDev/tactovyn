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

from app.application.market_data import DownloadManager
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
    app.state.download_manager = DownloadManager(
        app.state.market_store,
        market,
        tmp_path / "data" / "raw" / "exness",
        opener=archive,
        today=lambda: TODAY,
    )
    return TestClient(app)


def manager(api: TestClient) -> DownloadManager:
    result: DownloadManager = api.app.state.download_manager  # type: ignore[attr-defined]
    return result


def start(api: TestClient, **body: str) -> Any:
    return api.post("/api/v1/data/download", json=body)


def test_download_two_months_and_use_them_without_restarting(
    app_client: TestClient, archive: Archive
) -> None:
    api = app_client
    assert api.get("/api/v1/data/download").json() == {
        "available": True,
        "max_months": 6,
        "download": None,
    }
    assert api.get("/api/v1/datasets").json() == []

    archive.hold.clear()  # keep the first request waiting so the running state is visible
    response = start(api, symbol="EURUSD", first_month="2025-03", last_month="2025-04")
    assert response.status_code == 202, response.text
    job = response.json()["download"]
    assert (job["state"], job["dataset_id"]) == ("RUNNING", "exness-eurusd-202503-202504")
    again = start(api, symbol="XAUUSD", first_month="2025-03", last_month="2025-03")
    assert (again.status_code, again.json()["code"]) == (409, "DOWNLOAD_RUNNING")
    archive.hold.set()
    manager(api).wait(60)

    done = api.get("/api/v1/data/download").json()["download"]
    assert (done["state"], done["error"]) == ("COMPLETED", None)
    assert (done["phase"], done["month_index"], done["months"]) == ("IMPORTING", 2, 2)
    assert done["finished_at"] is not None
    assert [url.rsplit("/", 1)[1] for url in archive.requests] == [
        "Exness_EURUSD_2025_03.zip",
        "Exness_EURUSD_2025_04.zip",
    ]

    # The new dataset is listed and usable at once.
    datasets = api.get("/api/v1/datasets").json()
    assert [d["id"] for d in datasets] == ["exness-eurusd-202503-202504"]
    assert (datasets[0]["provider"], datasets[0]["synthetic"]) == ("Exness", False)
    created = api.post(
        "/api/v1/sessions",
        json={
            "command_id": "download-test-1",
            "request": {
                "mode": "MANUAL",
                "symbol": "EURUSD",
                "dataset_id": "exness-eurusd-202503-202504",
                "start_date": "2025-03-04",
                "end_date": "2025-03-05",
                "strategy_id": "mtf_structure_choch",
                "strategy_version": "0.1.0",
            },
        },
    )
    assert created.status_code == 201, created.text
    bars = api.get(f"/api/v1/sessions/{created.json()['id']}/bars", params={"timeframe": "1H"})
    assert bars.status_code == 200 and bars.json()["bars"]

    # Asking for the same period again is refused; nothing is downloaded twice.
    repeat = start(api, symbol="EURUSD", first_month="2025-03", last_month="2025-04")
    assert (repeat.status_code, repeat.json()["code"]) == (409, "DATASET_EXISTS")
    assert len(archive.requests) == 2


def test_progress_reports_bytes_of_the_month_in_flight(app_client: TestClient) -> None:
    seen: list[tuple[str, int, int | None, int]] = []
    target = manager(app_client)
    original = target._run

    def run(job: Any) -> None:
        class Spy:
            def __setattr__(self, name: str, value: Any) -> None:
                if name == "progress":
                    seen.append(
                        (value.phase, value.bytes_done, value.bytes_total, value.month_index)
                    )
                setattr(job, name, value)

            def __getattr__(self, name: str) -> Any:
                return getattr(job, name)

        original(Spy())  # type: ignore[arg-type]

    target._run = run  # type: ignore[method-assign]
    assert (
        start(app_client, symbol="EURUSD", first_month="2025-03", last_month="2025-03").status_code
        == 202
    )
    target.wait(60)
    downloading = [s for s in seen if s[0] == "DOWNLOADING" and s[1] > 0]
    assert downloading, seen
    assert all(total is not None and 0 < done <= total for _, done, total, _ in downloading)
    assert downloading[-1][1] == downloading[-1][2]  # ended at the full size
    assert seen[-1][0] == "IMPORTING"


def test_a_month_exness_does_not_have_fails_cleanly(
    app_client: TestClient, archive: Archive, tmp_path: Path
) -> None:
    archive.missing.add("2025-04")
    assert (
        start(app_client, symbol="XAUUSD", first_month="2025-03", last_month="2025-04").status_code
        == 202
    )
    manager(app_client).wait(60)
    job = app_client.get("/api/v1/data/download").json()["download"]
    assert job["state"] == "FAILED"
    assert "Exness 沒有 XAUUSD 2025-04" in job["error"]
    assert app_client.get("/api/v1/datasets").json() == []
    assert not (tmp_path / "market" / "exness-xauusd-202503-202504").exists()
    assert not list((tmp_path / "data" / "raw" / "exness").glob("*.part"))
    # The month that did arrive is kept, so a retry of just that month does not fetch it again.
    before = len(archive.requests)
    assert (
        start(app_client, symbol="XAUUSD", first_month="2025-03", last_month="2025-03").status_code
        == 202
    )
    manager(app_client).wait(60)
    assert app_client.get("/api/v1/data/download").json()["download"]["state"] == "COMPLETED"
    assert len(archive.requests) == before


def _body(symbol: str, first: str, last: str) -> dict[str, str]:
    return {"symbol": symbol, "first_month": first, "last_month": last}


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (_body("GBPUSD", "2025-03", "2025-03"), "UNSUPPORTED_SYMBOL"),
        (_body("EURUSD", "2025-04", "2025-03"), "INVALID_MONTH_RANGE"),
        (_body("EURUSD", "2025-05", "2025-05"), "MONTH_NOT_COMPLETE"),
        (_body("EURUSD", "2024-06", "2025-01"), "TOO_MANY_MONTHS"),
        (_body("EURUSD", "1999-01", "1999-01"), "INVALID_MONTH"),
    ],
)
def test_requests_that_cannot_work_are_refused_before_anything_starts(
    app_client: TestClient, archive: Archive, body: dict[str, str], code: str
) -> None:
    response = start(app_client, **body)
    assert (response.status_code, response.json()["code"]) == (422, code)
    assert archive.requests == []
    assert app_client.get("/api/v1/data/download").json()["download"] is None
    assert (
        start(app_client, symbol="EURUSD", first_month="2025-3", last_month="2025-03").status_code
        == 422
    )


def test_the_report_service_offers_no_download(market_root: Path, tmp_path: Path) -> None:
    api = make_client(market_root, tmp_path)  # data_download off
    assert api.get("/api/v1/data/download").json() == {
        "available": False,
        "max_months": 6,
        "download": None,
    }
    response = start(api, symbol="EURUSD", first_month="2025-03", last_month="2025-03")
    assert (response.status_code, response.json()["code"]) == (404, "DOWNLOAD_UNAVAILABLE")
