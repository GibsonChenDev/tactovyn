"""Shared helpers for the API integration tests."""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.config import Settings
from app.main import create_app

EURUSD = "synthetic-eurusd-20250306-20250310-v1"
XAUUSD = "synthetic-xauusd-20250306-20250310-v1"
# 2025-03-07 00:00 Asia/Taipei (UTC+8, no DST) is 2025-03-06 16:00 UTC.
START_MS = int(dt.datetime(2025, 3, 6, 16, tzinfo=dt.UTC).timestamp() * 1000)
# End date 2025-03-10 inclusive → exclusive bound 2025-03-11 00:00 Taipei = 2025-03-10 16:00 UTC.
END_EXCLUSIVE_MS = int(dt.datetime(2025, 3, 10, 16, tzinfo=dt.UTC).timestamp() * 1000)


def database_url(data_dir: Path) -> str:
    """SQLite by default. Set TACTOVYN_TEST_PG_URL (a server URL without a database name,
    e.g. postgresql+psycopg://user:pw@localhost) to run the same tests on PostgreSQL."""
    server = os.environ.get("TACTOVYN_TEST_PG_URL")
    if not server:
        return ""
    name = "t_" + hashlib.sha1(str(data_dir).encode()).hexdigest()[:20]
    admin = create_engine(f"{server}/postgres", isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        exists = connection.execute(
            text("select 1 from pg_database where datname = :n"), {"n": name}
        ).scalar()
        if not exists:
            connection.execute(text(f'create database "{name}"'))
    admin.dispose()
    return f"{server}/{name}"


def make_client(market_root: Path, data_dir: Path) -> TestClient:
    settings = Settings(
        market_data_dir=market_root,
        data_dir=data_dir,
        database_url=database_url(data_dir),
        frontend_dist_dir=data_dir / "none",
        auto_worker=False,  # tests drive the worker themselves
        data_download=False,  # no test may reach the network; see test_data_download
    )
    return TestClient(create_app(settings))


def make_cloud_client(data_dir: Path, **settings: object) -> TestClient:
    """The cloud report service: sign-in required, no market data."""
    values: dict[str, object] = {
        "mode": "cloud",
        "data_dir": data_dir,
        "market_data_dir": data_dir / "none",
        "database_url": database_url(data_dir),
        "frontend_dist_dir": data_dir / "none",
        "cookie_secure": False,  # the test client talks plain http
        "admin_username": "boss",
        "admin_password": "boss-password-1",
    }
    values.update(settings)
    return TestClient(create_app(Settings(**values)))  # type: ignore[arg-type]


def request_body(**overrides: object) -> dict[str, object]:
    request: dict[str, object] = {
        "mode": "MANUAL",
        "symbol": "EURUSD",
        "dataset_id": EURUSD,
        "start_date": "2025-03-07",
        "end_date": "2025-03-10",
        "strategy_id": "mtf_structure_choch",
        "strategy_version": "0.1.0",
    }
    request.update(overrides)
    return {"command_id": str(uuid.uuid4()), "request": request}
