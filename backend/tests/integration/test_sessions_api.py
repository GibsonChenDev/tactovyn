"""T14 (part) and T03 (part): session creation, ownership, idempotency, cursor-limited bars."""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import uuid
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.cli import main as cli_main
from app.config import Settings
from app.infrastructure.db.models import BacktestSession, User
from app.main import create_app

EURUSD = "synthetic-eurusd-20250306-20250310-v1"
XAUUSD = "synthetic-xauusd-20250306-20250310-v1"
# 2025-03-07 00:00 Asia/Taipei (UTC+8, no DST) is 2025-03-06 16:00 UTC.
START_MS = int(dt.datetime(2025, 3, 6, 16, tzinfo=dt.UTC).timestamp() * 1000)
# End date 2025-03-10 inclusive → exclusive bound 2025-03-11 00:00 Taipei = 2025-03-10 16:00 UTC.
END_EXCLUSIVE_MS = int(dt.datetime(2025, 3, 10, 16, tzinfo=dt.UTC).timestamp() * 1000)


@pytest.fixture(scope="module")
def market_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("market")
    args = ["data", "seed-synthetic", "--start", "2025-03-06", "--end", "2025-03-10"]
    assert cli_main([*args, "--out", str(root)]) == 0
    return root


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
    )
    return TestClient(create_app(settings))


@pytest.fixture
def api(market_root: Path, tmp_path: Path) -> TestClient:
    return make_client(market_root, tmp_path)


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


def test_create_manual_session_with_defaults(api: TestClient) -> None:
    response = api.post("/api/v1/sessions", json=request_body())
    assert response.status_code == 201, response.text
    session = response.json()
    config = session["config"]
    assert session["state"] == "CREATED"
    assert session["revision"] == 0
    assert session["name"] == "EURUSD 人工回放 03/07–03/10"
    # The replay clock starts at the start of the range: nothing has been revealed yet.
    assert session["cursor_utc_ms"] == START_MS
    assert (config["start_utc_ms"], config["end_exclusive_utc_ms"]) == (START_MS, END_EXCLUSIVE_MS)
    assert config["display_time_zone"] == "Asia/Taipei"
    assert (config["anchor_timeframe"], config["confirm_timeframe"]) == ("1H", "30m")
    assert config["account"] == {"initial_balance": "10000", "risk_pct": "3", "leverage": 100}
    assert config["execution"] == {
        "sl_mode": "FIXED_PIPS",
        "sl_pips": "30",
        "sl_buffer_pips": "0",
        "tp_rr": "2",
    }
    assert config["strategy_status"] == "PROVISIONAL"
    assert len(config["dataset_content_hash"]) == 64
    assert config["bar_calendar"] == "utc-midnight-monday-v1"
    codes = {n["code"] for n in session["notices"]}
    # Less than one day of history precedes the start: far below 100 bars of 1H.
    assert {"WARMUP_SHORT", "SYNTHETIC_DATA"} <= codes


def test_auto_session_and_gold_defaults(api: TestClient) -> None:
    body = request_body(mode="AUTO", symbol="XAUUSD", dataset_id=XAUUSD)
    session = api.post("/api/v1/sessions", json=body).json()
    assert session["state"] == "DRAFT"
    assert session["config"]["execution"]["sl_pips"] == "500"


def test_custom_settings_are_frozen_in_the_snapshot(api: TestClient) -> None:
    body = request_body(
        name="  我的測試  ",
        anchor_timeframe="4H",
        confirm_timeframe="15m",
        account={"initial_balance": "25000.50", "risk_pct": "1.5", "leverage": 200},
        execution={"sl_mode": "STRUCTURE", "sl_buffer_pips": "2", "tp_rr": "3"},
    )
    created = api.post("/api/v1/sessions", json=body).json()
    assert created["name"] == "我的測試"
    config = api.get(f"/api/v1/sessions/{created['id']}").json()["config"]
    assert config["account"] == {"initial_balance": "25000.50", "risk_pct": "1.5", "leverage": 200}
    assert config["execution"] == {
        "sl_mode": "STRUCTURE",
        "sl_pips": None,
        "sl_buffer_pips": "2",
        "tp_rr": "3",
    }
    # There is no way to edit a session's configuration after creation.
    assert api.put(f"/api/v1/sessions/{created['id']}", json={}).status_code == 405
    assert api.patch(f"/api/v1/sessions/{created['id']}", json={}).status_code == 405


def test_resending_a_command_is_safe(api: TestClient) -> None:
    body = request_body()
    first = api.post("/api/v1/sessions", json=body).json()
    second = api.post("/api/v1/sessions", json=body)
    assert second.status_code == 201
    assert second.json()["id"] == first["id"]
    assert len(api.get("/api/v1/sessions").json()) == 1

    changed = {"command_id": body["command_id"], "request": {**body["request"], "mode": "AUTO"}}  # type: ignore[dict-item]
    conflict = api.post("/api/v1/sessions", json=changed)
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "COMMAND_ID_REUSED"


@pytest.mark.parametrize(
    ("overrides", "status", "code"),
    [
        ({"start_date": "2025-03-05"}, 422, "DATE_OUT_OF_COVERAGE"),
        ({"end_date": "2025-03-12"}, 422, "DATE_OUT_OF_COVERAGE"),
        ({"dataset_id": "nope"}, 422, "DATASET_NOT_FOUND"),
        ({"dataset_id": XAUUSD}, 422, "DATASET_SYMBOL_MISMATCH"),
        ({"strategy_version": "9.9.9"}, 422, "STRATEGY_NOT_FOUND"),
        ({"end_date": "2025-03-06"}, 422, None),  # before start
        ({"anchor_timeframe": "30m", "confirm_timeframe": "30m"}, 422, None),
        ({"anchor_timeframe": "15m", "confirm_timeframe": "1H"}, 422, None),
        ({"display_time_zone": "Mars/Olympus"}, 422, None),
        ({"mode": "LIVE"}, 422, None),
        ({"account": {"risk_pct": "0"}}, 422, None),
        ({"account": {"leverage": 0}}, 422, None),
        ({"execution": {"sl_mode": "FIXED_PIPS"}}, 422, None),  # pips missing
        ({"execution": {"sl_mode": "FIXED_PIPS", "sl_pips": "-5"}}, 422, None),
        ({"unknown_field": 1}, 422, None),
    ],
)
def test_invalid_requests_are_rejected(
    api: TestClient, overrides: dict[str, object], status: int, code: str | None
) -> None:
    response = api.post("/api/v1/sessions", json=request_body(**overrides))
    assert response.status_code == status, response.text
    if code:
        assert response.json()["code"] == code
    assert api.get("/api/v1/sessions").json() == []


def test_other_users_sessions_are_invisible(api: TestClient) -> None:
    mine = api.post("/api/v1/sessions", json=request_body()).json()
    # Insert a session owned by someone else straight into the database.
    with api.app.state.session_factory() as db:  # type: ignore[attr-defined]
        db.add(User(id="other-user", username="other", role="INVESTOR"))
        source = db.get(BacktestSession, mine["id"])
        db.add(
            BacktestSession(
                id="theirs",
                owner_id="other-user",
                command_id="cmd-theirs",
                request_hash=source.request_hash,
                name="theirs",
                mode=source.mode,
                symbol=source.symbol,
                dataset_id=source.dataset_id,
                state=source.state,
                cursor_utc_ms=source.cursor_utc_ms,
                revision=0,
                config=source.config,
                config_hash=source.config_hash,
            )
        )
        db.commit()
    assert [s["id"] for s in api.get("/api/v1/sessions").json()] == [mine["id"]]
    for path in ("", "/bars?timeframe=1H", "/drawings"):
        response = api.get(f"/api/v1/sessions/theirs{path}")
        assert response.status_code == 404, path
        assert response.json()["code"] == "SESSION_NOT_FOUND"
    assert api.put("/api/v1/sessions/theirs/drawings", json={"drawings": []}).status_code == 404


def test_bars_never_go_past_the_cursor(api: TestClient, market_root: Path) -> None:
    session = api.post("/api/v1/sessions", json=request_body()).json()
    path = market_root / EURUSD / "bars" / "timeframe=1H" / "bars.parquet"
    all_bars = pq.read_table(path).to_pylist()
    expected = [b["open_utc_ms"] for b in all_bars if b["close_utc_ms"] <= START_MS]
    assert 0 < len(expected) < len(all_bars)  # the dataset really does extend past the cursor

    page = api.get(f"/api/v1/sessions/{session['id']}/bars", params={"timeframe": "1H"}).json()
    assert [b["open_utc_ms"] for b in page["bars"]] == expected
    assert page["has_more"] is False
    assert all(b["close_utc_ms"] <= START_MS for b in page["bars"])

    # Asking for "everything before the far future" changes nothing.
    future = api.get(
        f"/api/v1/sessions/{session['id']}/bars",
        params={"timeframe": "1H", "before": END_EXCLUSIVE_MS + 10**10},
    ).json()
    assert [b["open_utc_ms"] for b in future["bars"]] == expected

    # A daily bar that contains the cursor has not closed, so it is hidden entirely.
    daily = api.get(f"/api/v1/sessions/{session['id']}/bars", params={"timeframe": "1D"}).json()
    assert all(b["close_utc_ms"] <= START_MS for b in daily["bars"])
    assert daily["bars"] == []  # 2025-03-06 UTC is still open at 16:00 UTC

    # Paging backwards works inside the visible history.
    older = api.get(
        f"/api/v1/sessions/{session['id']}/bars",
        params={"timeframe": "1H", "before": expected[5], "limit": 3},
    ).json()
    assert [b["open_utc_ms"] for b in older["bars"]] == expected[2:5]
    assert older["has_more"] is True

    # Prices are strings with the instrument's fixed digits; unknown timeframes are rejected.
    bar = page["bars"][0]
    assert len(bar["open"].split(".")[1]) == 5
    assert float(bar["low"]) <= float(bar["open"]) <= float(bar["high"])
    bad = api.get(f"/api/v1/sessions/{session['id']}/bars", params={"timeframe": "2H"})
    assert bad.status_code == 422


def test_drawings_round_trip_and_validation(api: TestClient) -> None:
    session = api.post("/api/v1/sessions", json=request_body()).json()
    url = f"/api/v1/sessions/{session['id']}/drawings"
    assert api.get(url).json() == {"drawings": []}
    drawing = {
        "id": "d1",
        "symbol": "EURUSD",
        "chartId": "anchor",
        "overlay": "tvFibRetracement",
        "points": [
            {"timestamp": START_MS, "value": 1.0845},
            {"timestamp": START_MS, "value": 1.09},
        ],
    }
    assert api.put(url, json={"drawings": [drawing]}).status_code == 200
    assert api.get(url).json() == {"drawings": [drawing]}
    assert api.put(url, json={"drawings": []}).status_code == 200
    assert api.get(url).json() == {"drawings": []}

    assert api.put(url, json={"drawings": [{**drawing, "overlay": "<script>"}]}).status_code == 422
    assert api.put(url, json={"drawings": [{**drawing, "chartId": "third"}]}).status_code == 422
    assert api.put(url, json={"drawings": [{**drawing, "points": []}]}).status_code == 422
    too_many = [{**drawing, "id": f"d{i}"} for i in range(501)]
    response = api.put(url, json={"drawings": too_many})
    assert response.status_code == 422 and response.json()["code"] == "TOO_MANY_DRAWINGS"


def test_sessions_and_drawings_survive_a_restart(market_root: Path, tmp_path: Path) -> None:
    first = make_client(market_root, tmp_path)
    session = first.post("/api/v1/sessions", json=request_body()).json()
    drawing = {
        "id": "d1",
        "symbol": "EURUSD",
        "chartId": "confirm",
        "overlay": "segment",
        "points": [{"timestamp": START_MS, "value": 1.08}],
    }
    first.put(f"/api/v1/sessions/{session['id']}/drawings", json={"drawings": [drawing]})

    second = make_client(market_root, tmp_path)  # new process, same database file
    restored = second.get(f"/api/v1/sessions/{session['id']}").json()
    assert restored["config_hash"] == session["config_hash"]
    assert restored["cursor_utc_ms"] == START_MS
    assert second.get(f"/api/v1/sessions/{session['id']}/drawings").json() == {
        "drawings": [drawing]
    }


def test_strategies_are_listed_as_provisional(api: TestClient) -> None:
    strategies = api.get("/api/v1/strategies").json()
    assert [(s["id"], s["version"], s["status"]) for s in strategies] == [
        ("mtf_structure_choch", "0.1.0", "PROVISIONAL")
    ]
    strategy = strategies[0]
    # The client's own wording and the provisional interpretation are both published.
    assert "底底高，突破前低，突破前高" in strategy["original_text"]
    assert [section["title"] for section in strategy["rules"]] == [
        "共通定義",
        "做多候選",
        "做空候選（鏡像）",
    ]
    assert all(section["items"] for section in strategy["rules"])
    assert strategy["parameters"]
    assert strategy["engine_ready"] is False  # detection lands with M4
