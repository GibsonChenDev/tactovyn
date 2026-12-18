"""T03: replay never shows the future, and the result does not depend on step size."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from app.domain.market.timeframe import TIMEFRAMES, Timeframe, bucket_open_ms
from tests.integration.support import (
    END_EXCLUSIVE_MS,
    EURUSD,
    START_MS,
    make_client,
    request_body,
)

MINUTE = 60_000
HOUR = 60 * MINUTE


def new_session(api: TestClient, **overrides: object) -> dict[str, Any]:
    response = api.post("/api/v1/sessions", json=request_body(**overrides))
    assert response.status_code == 201
    session: dict[str, Any] = response.json()
    return session


def advance(
    api: TestClient,
    session: dict[str, Any],
    *,
    unit: str = "1m",
    count: int = 1,
    timeframes: list[str] | None = None,
    command_id: str | None = None,
    expected_revision: int | None = None,
) -> Any:
    return api.post(
        f"/api/v1/sessions/{session['id']}/advance",
        json={
            "command_id": command_id or str(uuid.uuid4()),
            "expected_revision": session["revision"]
            if expected_revision is None
            else expected_revision,
            "unit": unit,
            "count": count,
            "timeframes": timeframes or [],
        },
    )


def step(api: TestClient, session: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    """Advance and return the response body; ``session`` is updated in place."""
    response = advance(api, session, **kwargs)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    session.update(body["session"])
    return body


def bars(api: TestClient, session: dict[str, Any], timeframe: str) -> dict[str, Any]:
    response = api.get(
        f"/api/v1/sessions/{session['id']}/bars", params={"timeframe": timeframe, "limit": 2000}
    )
    assert response.status_code == 200
    page: dict[str, Any] = response.json()
    return page


@pytest.fixture(scope="module")
def ticks(market_root: Path) -> tuple[np.ndarray, np.ndarray]:
    """Every tick of the dataset as (ts_utc_ms, bid in price units), in source order."""
    table = pq.read_table(market_root / EURUSD / "ticks").sort_by(
        [("ts_utc_ms", "ascending"), ("seq", "ascending")]
    )
    ts = table.column("ts_utc_ms").to_numpy()
    bid = table.column("bid").to_numpy().astype(np.int64)
    return ts, bid


def price(points: int) -> str:
    return f"{points / 100000:.5f}"


def ohlc_from_ticks(
    ticks: tuple[np.ndarray, np.ndarray], open_ms: int, until_ms: int
) -> dict[str, str] | None:
    """Independent reference: aggregate Bid ticks with open_ms <= ts < until_ms."""
    ts, bid = ticks
    window = bid[(ts >= open_ms) & (ts < until_ms)]
    if window.size == 0:
        return None
    return {
        "open": price(int(window[0])),
        "high": price(int(window.max())),
        "low": price(int(window.min())),
        "close": price(int(window[-1])),
    }


def ohlc(bar: dict[str, Any]) -> dict[str, str]:
    return {key: bar[key] for key in ("open", "high", "low", "close")}


def test_first_step_moves_to_the_next_one_minute_close(
    api: TestClient, ticks: tuple[np.ndarray, np.ndarray]
) -> None:
    session = new_session(api)
    assert (session["state"], session["cursor_utc_ms"], session["revision"]) == (
        "CREATED",
        START_MS,
        0,
    )
    body = step(api, session, timeframes=["1m", "1H"])
    assert body["from_cursor_utc_ms"] == START_MS
    assert body["to_cursor_utc_ms"] == START_MS + MINUTE == session["cursor_utc_ms"]
    assert (session["state"], session["revision"], body["replayed"]) == ("PAUSED", 1, False)

    minute = body["bars"]["1m"]
    assert [b["open_utc_ms"] for b in minute["closed"]] == [START_MS]
    assert minute["partial"] is None  # the cursor is on a 1m boundary
    assert ohlc(minute["closed"][0]) == ohlc_from_ticks(ticks, START_MS, START_MS + MINUTE)

    hour = body["bars"]["1H"]
    assert hour["closed"] == []
    assert hour["partial"]["status"] == "PARTIAL"
    assert hour["partial"]["open_utc_ms"] == START_MS
    assert hour["partial"]["close_utc_ms"] == START_MS + MINUTE
    assert ohlc(hour["partial"]) == ohlc_from_ticks(ticks, START_MS, START_MS + MINUTE)


def test_a_forming_bar_never_contains_a_later_price(
    api: TestClient, ticks: tuple[np.ndarray, np.ndarray]
) -> None:
    ts, bid = ticks
    # Find an hour whose high is made in its second half, so a leak would be visible.
    hour_open = next(
        open_ms
        for open_ms in range(START_MS, END_EXCLUSIVE_MS - HOUR, HOUR)
        if ((ts >= open_ms) & (ts < open_ms + HOUR)).sum() > 100
        and bid[(ts >= open_ms + HOUR // 2) & (ts < open_ms + HOUR)].max()
        > bid[(ts >= open_ms) & (ts < open_ms + HOUR // 2)].max()
    )
    session = new_session(api)
    while session["cursor_utc_ms"] < hour_open:
        step(api, session, unit="1H")
    assert session["cursor_utc_ms"] == hour_open
    step(api, session, unit="30m")
    cursor = session["cursor_utc_ms"]
    assert cursor == hour_open + HOUR // 2

    full = ohlc_from_ticks(ticks, hour_open, hour_open + HOUR)
    seen = ohlc_from_ticks(ticks, hour_open, cursor)
    assert full is not None and seen is not None and float(seen["high"]) < float(full["high"])

    for timeframe in TIMEFRAMES:
        page = bars(api, session, timeframe.value)
        assert all(b["close_utc_ms"] <= cursor for b in page["bars"]), timeframe
        partial = page["partial"]
        bucket = bucket_open_ms(cursor, timeframe)
        if bucket == cursor:
            assert partial is None, timeframe
            continue
        # Every forming bar equals the ticks seen so far in its bucket, nothing more.
        assert partial is not None and partial["open_utc_ms"] == bucket, timeframe
        assert partial["close_utc_ms"] == cursor
        assert ohlc(partial) == ohlc_from_ticks(ticks, bucket, cursor), timeframe
    hour = bars(api, session, "1H")
    assert hour["cursor_utc_ms"] == cursor
    assert hour["bars"][-1]["open_utc_ms"] == hour_open - HOUR
    assert ohlc(hour["partial"]) == seen
    assert float(hour["partial"]["high"]) < float(full["high"])

    # Paging older history never carries the forming bar, and a far-future "before" is inert.
    older = api.get(
        f"/api/v1/sessions/{session['id']}/bars",
        params={"timeframe": "1H", "before": END_EXCLUSIVE_MS + 10**10},
    ).json()
    assert older["partial"] is None
    assert all(b["close_utc_ms"] <= cursor for b in older["bars"])


@pytest.mark.parametrize(
    ("small", "per_large", "large"), [("1m", 240, "4H"), ("30m", 2, "1H"), ("5m", 3, "15m")]
)
def test_step_size_does_not_change_what_is_seen(
    api: TestClient, small: str, per_large: int, large: str
) -> None:
    fine, coarse, batched = new_session(api), new_session(api), new_session(api)
    for _ in range(per_large):
        step(api, fine, unit=small)
    step(api, coarse, unit=large)
    step(api, batched, unit=small, count=per_large)
    assert fine["cursor_utc_ms"] == coarse["cursor_utc_ms"] == batched["cursor_utc_ms"]
    assert fine["state"] == coarse["state"] == batched["state"] == "PAUSED"
    for timeframe in TIMEFRAMES:
        reference = bars(api, coarse, timeframe.value)
        assert bars(api, fine, timeframe.value) == reference, timeframe
        assert bars(api, batched, timeframe.value) == reference, timeframe


def test_the_bars_sent_while_stepping_add_up_to_the_full_history(api: TestClient) -> None:
    """A chart that only applies the deltas ends up identical to a fresh load."""
    session = new_session(api)
    shown = {tf: bars(api, session, tf)["bars"] for tf in ("5m", "1H")}
    partial: dict[str, Any] = {}
    for unit, count in [("1m", 7), ("5m", 3), ("1m", 1), ("1H", 2), ("15m", 1), ("1m", 13)]:
        body = step(api, session, unit=unit, count=count, timeframes=["5m", "1H"])
        for tf in ("5m", "1H"):
            shown[tf] += body["bars"][tf]["closed"]
            partial[tf] = body["bars"][tf]["partial"]
    for tf in ("5m", "1H"):
        fresh = bars(api, session, tf)
        assert shown[tf] == fresh["bars"], tf
        assert partial[tf] == fresh["partial"], tf
        opens = [b["open_utc_ms"] for b in shown[tf]]
        assert opens == sorted(set(opens))  # no duplicates, in order


def test_resending_a_step_does_not_move_twice(api: TestClient) -> None:
    session = new_session(api)
    command_id = str(uuid.uuid4())
    first = advance(api, session, unit="5m", timeframes=["1H"], command_id=command_id).json()
    again = advance(api, session, unit="5m", timeframes=["1H"], command_id=command_id)
    assert again.status_code == 200
    body = again.json()
    assert body["replayed"] is True
    assert body["session"]["cursor_utc_ms"] == first["session"]["cursor_utc_ms"]
    assert body["session"]["revision"] == 1
    assert (body["from_cursor_utc_ms"], body["to_cursor_utc_ms"], body["bars"]) == (
        first["from_cursor_utc_ms"],
        first["to_cursor_utc_ms"],
        first["bars"],
    )
    # The same id may not be reused for a different step.
    reused = advance(api, session, unit="1H", command_id=command_id)
    assert (reused.status_code, reused.json()["code"]) == (409, "COMMAND_ID_REUSED")
    current = api.get(f"/api/v1/sessions/{session['id']}").json()
    assert current["cursor_utc_ms"] == first["session"]["cursor_utc_ms"]

    # A resend still answers after the session has moved on, with the original outcome.
    session.update(first["session"])
    step(api, session, unit="1H")
    late = advance(api, session, unit="5m", command_id=command_id, expected_revision=0).json()
    assert late["replayed"] is True
    assert late["to_cursor_utc_ms"] == first["to_cursor_utc_ms"]


def test_a_stale_command_is_rejected(api: TestClient) -> None:
    session = new_session(api)
    step(api, session)
    stale = advance(api, session, expected_revision=0)
    assert (stale.status_code, stale.json()["code"]) == (409, "REVISION_CONFLICT")
    assert api.get(f"/api/v1/sessions/{session['id']}").json()["revision"] == 1


def test_two_racing_commands_apply_once(api: TestClient) -> None:
    session = new_session(api)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: advance(api, session, unit="1H"), range(2)))
    assert sorted(r.status_code for r in results) == [200, 409]
    current = api.get(f"/api/v1/sessions/{session['id']}").json()
    assert (current["revision"], current["cursor_utc_ms"]) == (1, START_MS + HOUR)


def test_steps_skip_closed_markets(api: TestClient, market_root: Path) -> None:
    closes = [
        row["close_utc_ms"]
        for row in pq.read_table(
            market_root / EURUSD / "bars" / "timeframe=1m" / "bars.parquet"
        ).to_pylist()
        if row["close_utc_ms"] > START_MS
    ]
    gaps = [(b - a, i) for i, (a, b) in enumerate(zip(closes, closes[1:], strict=False))]
    weekend, index = max(gaps)
    assert weekend > 24 * HOUR  # the dataset spans a weekend
    session = new_session(api)
    remaining = index + 1
    while remaining:
        count = min(remaining, 500)
        step(api, session, count=count)
        remaining -= count
    assert session["cursor_utc_ms"] == closes[index]  # last minute before the weekend
    body = step(api, session, timeframes=["1m"])
    assert session["cursor_utc_ms"] == closes[index + 1]  # first minute after it
    assert len(body["bars"]["1m"]["closed"]) == 1  # no bars were invented for the weekend


def test_reaching_the_end_completes_the_session(api: TestClient) -> None:
    session = new_session(api)
    for _ in range(20):
        if session["state"] == "COMPLETED":
            break
        step(api, session, unit="1D")
    assert session["state"] == "COMPLETED"
    assert session["cursor_utc_ms"] == END_EXCLUSIVE_MS
    finished = advance(api, session)
    assert (finished.status_code, finished.json()["code"]) == (409, "SESSION_COMPLETED")
    for timeframe in TIMEFRAMES:
        page = bars(api, session, timeframe.value)
        assert all(b["close_utc_ms"] <= END_EXCLUSIVE_MS for b in page["bars"]), timeframe
        if page["partial"]:
            assert page["partial"]["close_utc_ms"] == END_EXCLUSIVE_MS


def test_a_huge_step_stops_at_the_end_date(api: TestClient) -> None:
    session = new_session(api, start_date="2025-03-10", end_date="2025-03-10")
    step(api, session, unit="1W", count=500)
    assert (session["state"], session["cursor_utc_ms"]) == ("COMPLETED", END_EXCLUSIVE_MS)


def test_only_manual_sessions_step_and_inputs_are_validated(api: TestClient) -> None:
    auto = new_session(api, mode="AUTO")
    refused = advance(api, auto)
    assert (refused.status_code, refused.json()["code"]) == (409, "NOT_A_MANUAL_SESSION")
    manual = new_session(api)
    assert advance(api, manual, count=0).status_code == 422
    assert advance(api, manual, count=501).status_code == 422
    assert advance(api, manual, unit="2H").status_code == 422
    assert advance(api, manual, timeframes=["1m", "5m", "1H"]).status_code == 422
    missing = api.post(
        "/api/v1/sessions/nope/advance",
        json={"command_id": str(uuid.uuid4()), "expected_revision": 0},
    )
    assert (missing.status_code, missing.json()["code"]) == (404, "SESSION_NOT_FOUND")
    assert api.get(f"/api/v1/sessions/{manual['id']}").json()["revision"] == 0


def test_position_survives_a_restart(market_root: Path, tmp_path: Path) -> None:
    first = make_client(market_root, tmp_path)
    session = new_session(first)
    step(first, session, unit="1H", count=3)
    step(first, session, unit="1m", count=17)
    before = {tf.value: bars(first, session, tf.value) for tf in (Timeframe.M1, Timeframe.H1)}
    first.close()

    second = make_client(market_root, tmp_path)
    restored = second.get(f"/api/v1/sessions/{session['id']}").json()
    assert (restored["cursor_utc_ms"], restored["revision"], restored["state"]) == (
        START_MS + 3 * HOUR + 17 * MINUTE,
        2,
        "PAUSED",
    )
    for timeframe, page in before.items():
        assert bars(second, restored, timeframe) == page
    step(second, restored)
    assert restored["cursor_utc_ms"] == START_MS + 3 * HOUR + 18 * MINUTE
