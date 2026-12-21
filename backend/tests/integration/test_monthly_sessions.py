"""Backtests on Exness months: created by date, missing months fetched in the background,
fingerprints recorded when the last month arrives, automatic runs held until then.
No network: the archive is the local stand-in from test_data_download."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.application.auto import Worker
from app.application.sessions import resume_waiting
from app.config import Settings
from app.main import create_app
from tests.integration.support import make_client
from tests.integration.test_data_download import Archive, fetcher_for

STRATEGY = {"strategy_id": "mtf_structure_choch", "strategy_version": "0.1.0"}


@pytest.fixture
def archive(tmp_path: Path) -> Archive:
    (tmp_path / "src").mkdir()
    return Archive(tmp_path / "src")


def build(tmp_path: Path, archive: Archive) -> TestClient:
    settings = Settings(
        market_data_dir=tmp_path / "market",
        data_dir=tmp_path / "data",
        database_url="",
        frontend_dist_dir=tmp_path / "none",
        auto_worker=False,
        data_download=True,
    )
    app = create_app(settings)
    app.state.month_fetcher.stop()
    fetcher_for(app, tmp_path, archive)
    return TestClient(app)


@pytest.fixture
def api(tmp_path: Path, archive: Archive) -> TestClient:
    return build(tmp_path, archive)


def create(api: TestClient, command: str, **request: Any) -> Any:
    body = {"mode": "MANUAL", "symbol": "EURUSD", **STRATEGY, **request}
    return api.post("/api/v1/sessions", json={"command_id": f"cmd-{command}", "request": body})


def wait(api: TestClient) -> None:
    assert api.app.state.month_fetcher.wait_idle(60)  # type: ignore[attr-defined]


def worker(api: TestClient) -> Worker:
    state: Any = api.app.state  # type: ignore[attr-defined]
    return Worker(state.session_factory, state.market_store)


def requested(archive: Archive) -> list[str]:
    return [url.rsplit("/", 1)[1].removesuffix(".zip").split("_", 2)[2] for url in archive.requests]


def test_a_backtest_by_date_fetches_its_months_and_records_their_fingerprints(
    api: TestClient, archive: Archive
) -> None:
    archive.hold.clear()
    response = create(api, "month-1", start_date="2025-03-04", end_date="2025-04-05")
    assert response.status_code == 201, response.text
    session = response.json()
    config = session["config"]
    # 1H anchor: about two weeks of warm-up reach back into February.
    assert config["dataset_id"] == "exness-eurusd@202502-202504"
    assert (config["dataset_content_hash"], config["dataset_parts"]) == (None, None)
    assert session["data"]["state"] == "PENDING"
    assert (session["data"]["months"], session["data"]["months_ready"]) == (3, 0)
    assert session["notices"] == []
    # Nothing of its data can be read until every month is here.
    bars = api.get(f"/api/v1/sessions/{session['id']}/bars", params={"timeframe": "1H"})
    assert (bars.status_code, bars.json()["code"]) == (409, "DATA_NOT_READY")
    trading = api.get(f"/api/v1/sessions/{session['id']}/trading")
    assert (trading.status_code, trading.json()["code"]) == (409, "DATA_NOT_READY")

    archive.hold.set()
    wait(api)
    # The start month is fetched first, then the warm-up, then the rest of the period.
    assert requested(archive) == ["2025_03", "2025_02", "2025_04"]
    ready = api.get(f"/api/v1/sessions/{session['id']}").json()
    assert ready["data"]["state"] == "READY"
    parts = ready["config"]["dataset_parts"]
    assert [p["dataset_id"] for p in parts] == [
        "exness-eurusd-202502",
        "exness-eurusd-202503",
        "exness-eurusd-202504",
    ]
    datasets = {d["id"]: d["content_hash"] for d in api.get("/api/v1/datasets").json()}
    assert all(datasets[p["dataset_id"]] == p["content_hash"] for p in parts)
    assert ready["config"]["dataset_content_hash"] is not None
    assert ready["config_hash"] != session["config_hash"]
    bars = api.get(f"/api/v1/sessions/{session['id']}/bars", params={"timeframe": "1H"})
    assert bars.status_code == 200 and bars.json()["bars"]

    # A second backtest over overlapping months reuses them and is ready at once.
    again = create(api, "month-2", start_date="2025-04-02", end_date="2025-04-04")
    assert again.json()["data"]["state"] == "READY"
    assert again.json()["config"]["dataset_id"] == "exness-eurusd@202503-202504"
    assert len(archive.requests) == 3


def test_an_automatic_run_waits_in_the_queue_for_its_months(
    api: TestClient, archive: Archive
) -> None:
    archive.hold.clear()
    waiting = create(api, "auto-wait", mode="AUTO", start_date="2025-03-04", end_date="2025-03-06")
    session = waiting.json()
    queued = api.post(f"/api/v1/sessions/{session['id']}/run")
    assert queued.status_code == 202, queued.text
    assert queued.json()["job"]["state"] == "QUEUED"
    assert queued.json()["session"]["data"]["state"] == "PENDING"
    assert worker(api).run_next() is False  # left alone while its months are missing

    archive.hold.set()
    wait(api)
    assert worker(api).run_next() is True
    job = api.get(f"/api/v1/sessions/{session['id']}/job").json()
    assert job["job"]["state"] == "COMPLETED", job
    assert job["session"]["data"]["state"] == "READY"


def test_a_failed_month_is_shown_and_can_be_retried(api: TestClient, archive: Archive) -> None:
    archive.missing.add("2025-04")
    session = create(api, "fail-1", start_date="2025-04-02", end_date="2025-04-04").json()
    wait(api)
    status = api.get(f"/api/v1/sessions/{session['id']}").json()["data"]
    assert status["state"] == "FAILED"
    assert (status["month"], "Exness 沒有 EURUSD 2025-04" in status["error"]) == ("2025-04", True)
    archive.missing.clear()
    retried = api.post(f"/api/v1/sessions/{session['id']}/data/retry")
    assert retried.status_code == 200
    wait(api)
    assert api.get(f"/api/v1/sessions/{session['id']}").json()["data"]["state"] == "READY"


def test_waiting_backtests_resume_after_a_restart(tmp_path: Path, archive: Archive) -> None:
    first = build(tmp_path, archive)
    archive.hold.clear()
    session = create(first, "restart-1", start_date="2025-03-04", end_date="2025-03-06").json()
    first.app.state.month_fetcher.stop()  # type: ignore[attr-defined]
    archive.hold.set()

    second = build(tmp_path, archive)
    state: Any = second.app.state  # type: ignore[attr-defined]
    resume_waiting(state.session_factory, state.market_store, state.month_fetcher)
    wait(second)
    assert second.get(f"/api/v1/sessions/{session['id']}").json()["data"]["state"] == "READY"


@pytest.mark.parametrize(
    ("dates", "code"),
    [
        (("2025-05-01", "2025-05-02"), "MONTH_NOT_COMPLETE"),
        (("2014-06-02", "2014-06-03"), "DATE_OUTSIDE_ARCHIVE"),
        # The archive's first month, 2015-08, starts on the 10th and is not offered.
        (("2015-08-20", "2015-08-21"), "DATE_OUTSIDE_ARCHIVE"),
    ],
)
def test_dates_exness_cannot_have_are_refused(
    api: TestClient, archive: Archive, dates: tuple[str, str], code: str
) -> None:
    response = create(api, f"bad-{dates[0]}", start_date=dates[0], end_date=dates[1])
    assert (response.status_code, response.json()["code"]) == (422, code)
    assert archive.requests == []


@pytest.mark.parametrize(
    "dates",
    [
        ("2024-10-01", "2024-10-05"),  # inside the months Exness never published
        ("2024-07-20", "2024-08-10"),  # runs from data into the hole
        ("2021-09-20", "2021-09-25"),  # the first month only has its last days
    ],
)
def test_a_period_in_a_hole_of_the_archive_is_refused_and_says_what_exists(
    api: TestClient, archive: Archive, dates: tuple[str, str]
) -> None:
    response = create(
        api, f"hole-{dates[0]}", symbol="SOLUSD", start_date=dates[0], end_date=dates[1]
    )
    assert (response.status_code, response.json()["code"]) == (422, "DATE_OUTSIDE_ARCHIVE")
    # As of the test's today (2025-05) the second span has not begun.
    assert "2021-10 至 2024-07" in response.json()["message"]
    assert archive.requests == []


def test_new_symbols_fetch_their_own_months_and_warm_up_stops_where_data_begins(
    api: TestClient, archive: Archive
) -> None:
    # SOLUSD begins in 2021-10: a start early that month has no earlier month to warm up on.
    sol = create(api, "sol-1", symbol="SOLUSD", start_date="2021-10-05", end_date="2021-10-07")
    assert sol.status_code == 201, sol.text
    assert sol.json()["config"]["dataset_id"] == "exness-solusd@202110-202110"
    assert sol.json()["config"]["execution"]["sl_pips"] == "2000"
    index = create(api, "us500-1", symbol="US500", start_date="2025-03-04", end_date="2025-03-06")
    assert index.json()["config"]["dataset_id"] == "exness-us500@202502-202503"
    wait(api)
    assert sorted(url.rsplit("/", 1)[1] for url in archive.requests) == [
        "Exness_SOLUSD_2021_10.zip",
        "Exness_US500_2025_02.zip",
        "Exness_US500_2025_03.zip",
    ]
    for created in (sol, index):
        ready = api.get(f"/api/v1/sessions/{created.json()['id']}").json()
        assert ready["data"]["state"] == "READY"
        bars = api.get(f"/api/v1/sessions/{ready['id']}/bars", params={"timeframe": "1H"})
        assert bars.status_code == 200 and bars.json()["bars"]


def test_without_downloads_only_months_already_here_can_be_used(
    market_root: Path, tmp_path: Path
) -> None:
    api = make_client(market_root, tmp_path)  # data_download off
    response = create(api, "offline-1", start_date="2025-03-04", end_date="2025-03-06")
    assert (response.status_code, response.json()["code"]) == (422, "DATA_NOT_AVAILABLE")


def test_older_configurations_keep_their_hash() -> None:
    """Sessions stored before monthly data have no ``dataset_parts``; their hash is the
    hash of exactly what was stored."""
    import hashlib
    import json

    from app.domain.backtesting.config import SessionConfig

    stored = {
        "mode": "AUTO",
        "symbol": "EURUSD",
        "dataset_id": "exness-eurusd-202609-202611",
        "dataset_content_hash": "ab" * 32,
        "instrument_spec_version": "exness-standard-eurusd-v1",
        "bar_calendar": "utc-midnight-monday-v1",
        "start_date": "2026-09-07",
        "end_date": "2026-11-27",
        "display_time_zone": "Asia/Taipei",
        "start_utc_ms": 1,
        "end_exclusive_utc_ms": 2,
        "strategy_id": "mtf_structure_choch",
        "strategy_version": "0.1.0",
        "strategy_status": "PROVISIONAL",
        "anchor_timeframe": "1H",
        "confirm_timeframe": "30m",
        "account": {"initial_balance": "10000", "risk_pct": "3", "leverage": 100},
        "execution": {
            "sl_mode": "FIXED_PIPS",
            "sl_pips": "30",
            "sl_buffer_pips": "0",
            "tp_rr": "2",
        },
    }
    before = hashlib.sha256(
        json.dumps(stored, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    assert SessionConfig.model_validate(stored).config_hash() == before
