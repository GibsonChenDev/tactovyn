"""Synthetic generator determinism and the M0 API surface."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.cli import main as cli_main
from app.config import Settings
from app.infrastructure.marketdata.synthetic import generate_ticks
from app.main import create_app

START, END = dt.date(2025, 3, 6), dt.date(2025, 3, 11)  # Thursday → Monday, spans a weekend


@pytest.fixture(scope="module")
def market_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("market")
    code = cli_main(
        [
            "data",
            "seed-synthetic",
            "--start",
            "2025-03-06",
            "--end",
            "2025-03-10",
            "--out",
            str(root),
        ]
    )
    assert code == 0
    return root


def test_generator_is_deterministic_and_valid() -> None:
    a = generate_ticks("EURUSD", START, END)
    b = generate_ticks("EURUSD", START, END)
    for x, y in zip(a, b, strict=True):
        assert np.array_equal(x, y)
    ts, bid, ask = a
    assert bool(np.all(np.diff(ts) >= 0))
    assert bool(np.all(ask > bid)) and bool(np.all(bid > 0))
    # Synthetic calendar: nothing on Saturday (UTC).
    weekday = ((ts // 86_400_000) + 3) % 7
    assert not bool(np.any(weekday == 5))


def test_seed_is_idempotent_and_verifiable(
    market_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        cli_main(
            [
                "data",
                "seed-synthetic",
                "--start",
                "2025-03-06",
                "--end",
                "2025-03-10",
                "--out",
                str(market_root),
            ]
        )
        == 0
    )
    assert "already present" in capsys.readouterr().out
    dataset_id = "synthetic-eurusd-20250306-20250310-v1"
    assert cli_main(["data", "verify", dataset_id, "--out", str(market_root)]) == 0


def client(market_root: Path, *, poc: bool) -> TestClient:
    settings = Settings(
        market_data_dir=market_root,
        data_dir=market_root / "appdata",
        enable_poc_api=poc,
        frontend_dist_dir=market_root / "none",
    )
    return TestClient(create_app(settings))


def test_health_instruments_datasets(market_root: Path) -> None:
    api = client(market_root, poc=False)
    assert api.get("/healthz").json() == {"status": "ok"}
    instruments = {i["symbol"]: i for i in api.get("/api/v1/instruments").json()}
    assert instruments["EURUSD"]["pip_size"] == "0.0001"
    assert instruments["XAUUSD"]["contract_size"] == "100"
    assert instruments["EURUSD"]["verified"] is False
    datasets = api.get("/api/v1/datasets", params={"symbol": "XAUUSD"}).json()
    assert len(datasets) == 1
    assert datasets[0]["synthetic"] is True
    assert datasets[0]["permission_status"] == "SYNTHETIC_NO_LICENSE_REQUIRED"
    assert api.get("/api/v1/datasets", params={"symbol": "BTCUSD"}).status_code == 422


def test_poc_bars_are_off_by_default(market_root: Path) -> None:
    api = client(market_root, poc=False)
    assert (
        api.get("/api/v1/poc/bars", params={"dataset_id": "x", "timeframe": "1H"}).status_code
        == 404
    )


def test_poc_bars_paging_and_price_strings(market_root: Path) -> None:
    api = client(market_root, poc=True)
    dataset_id = "synthetic-eurusd-20250306-20250310-v1"
    page = api.get(
        "/api/v1/poc/bars", params={"dataset_id": dataset_id, "timeframe": "1H", "limit": 10}
    ).json()
    assert len(page["bars"]) == 10 and page["has_more"] is True
    bar = page["bars"][0]
    assert len(bar["open"].split(".")[1]) == 5  # fixed instrument digits, as a string
    assert float(bar["low"]) <= float(bar["open"]) <= float(bar["high"])
    older = api.get(
        "/api/v1/poc/bars",
        params={
            "dataset_id": dataset_id,
            "timeframe": "1H",
            "limit": 10,
            "before": bar["open_utc_ms"],
        },
    ).json()
    assert older["bars"][-1]["open_utc_ms"] < bar["open_utc_ms"]
    assert (
        api.get("/api/v1/poc/bars", params={"dataset_id": "nope", "timeframe": "1H"}).status_code
        == 404
    )
    assert (
        api.get(
            "/api/v1/poc/bars", params={"dataset_id": dataset_id, "timeframe": "2H"}
        ).status_code
        == 422
    )
