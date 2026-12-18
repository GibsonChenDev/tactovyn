from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.cli import main as cli_main
from tests.integration.support import make_client


@pytest.fixture(scope="session")
def market_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Synthetic EURUSD and XAUUSD for 2025-03-06..10 (Thursday to Monday, one weekend)."""
    root = tmp_path_factory.mktemp("market")
    args = ["data", "seed-synthetic", "--start", "2025-03-06", "--end", "2025-03-10"]
    assert cli_main([*args, "--out", str(root)]) == 0
    return root


@pytest.fixture
def api(market_root: Path, tmp_path: Path) -> TestClient:
    return make_client(market_root, tmp_path)
