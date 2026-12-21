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


def client(market_root: Path) -> TestClient:
    settings = Settings(
        market_data_dir=market_root,
        data_dir=market_root / "appdata",
        frontend_dist_dir=market_root / "none",
    )
    return TestClient(create_app(settings))


def test_health_instruments_datasets(market_root: Path) -> None:
    api = client(market_root)
    assert api.get("/healthz").json() == {"status": "ok"}
    instruments = {i["symbol"]: i for i in api.get("/api/v1/instruments").json()}
    assert instruments["EURUSD"]["pip_size"] == "0.0001"
    assert instruments["XAUUSD"]["contract_size"] == "100"
    assert instruments["EURUSD"]["verified"] is False
    assert list(instruments) == [
        "EURUSD", "XAUUSD", "BTCUSD", "ETHUSD", "XRPUSD", "LTCUSD", "SOLUSD",
        "USTEC", "US500", "USOIL",
    ]  # fmt: skip
    assert {i["category"] for i in instruments.values()} == {"FOREX", "METAL", "CRYPTO", "FUTURES"}
    assert (instruments["BTCUSD"]["category"], instruments["USOIL"]["category"]) == (
        "CRYPTO",
        "FUTURES",
    )
    assert instruments["USTEC"]["name"] == "那斯達克 100 指數"
    # Months Exness has, up to last month; SOLUSD has a hole in the middle.
    assert instruments["EURUSD"]["data_spans"][0]["first"] == "2015-09"
    assert [s["first"] for s in instruments["SOLUSD"]["data_spans"]] == ["2021-10", "2025-10"]
    assert instruments["SOLUSD"]["data_spans"][0]["last"] == "2024-07"
    datasets = api.get("/api/v1/datasets", params={"symbol": "XAUUSD"}).json()
    assert len(datasets) == 1
    assert datasets[0]["synthetic"] is True
    assert datasets[0]["permission_status"] == "SYNTHETIC_NO_LICENSE_REQUIRED"
    assert api.get("/api/v1/datasets", params={"symbol": "GBPUSD"}).status_code == 422
