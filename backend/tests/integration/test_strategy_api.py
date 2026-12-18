"""T03/T04 through the API: the strategy's events do not depend on step size, restarts or
resent commands, never run ahead of the clock, and match the algorithm fed directly."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from app.domain.strategy.events import Bar
from app.domain.strategy.mtf_structure_choch.v0_1_0 import MtfStructureChoch
from tests.integration.support import END_EXCLUSIVE_MS, EURUSD, START_MS, make_client
from tests.integration.test_replay_api import advance, new_session, step

FAST = {"anchor_timeframe": "15m", "confirm_timeframe": "5m"}
SETUP_KINDS = {"ANCHOR_SETUP", "CHOCH_CONFIRMED", "SIGNAL_READY", "SETUP_EXPIRED"}


def strategy(api: TestClient, session: dict[str, Any]) -> dict[str, Any]:
    response = api.get(f"/api/v1/sessions/{session['id']}/strategy")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def run_to_end(api: TestClient, session: dict[str, Any], unit: str, count: int) -> list[Any]:
    """Step to the end of the period; returns the events the steps reported, in order."""
    reported: list[Any] = []
    while session["state"] != "COMPLETED":
        body = step(api, session, unit=unit, count=count)
        cursor = body["to_cursor_utc_ms"]
        assert all(
            body["from_cursor_utc_ms"] < e["detected_at_utc_ms"] <= cursor
            for e in body["strategy"]["events"]
        )
        reported += body["strategy"]["events"]
    return reported


def test_a_new_session_shows_warm_up_structure_only(api: TestClient) -> None:
    session = new_session(api, **FAST)
    view = strategy(api, session)
    assert (view["strategy_id"], view["strategy_version"]) == ("mtf_structure_choch", "0.1.0")
    assert (view["anchor_timeframe"], view["confirm_timeframe"]) == ("15m", "5m")
    assert view["cursor_utc_ms"] == START_MS
    assert view["events"], "the synthetic history before the start has swings"
    assert {e["type"] for e in view["events"]} == {"SWING_CONFIRMED"}
    assert all(e["detected_at_utc_ms"] <= START_MS for e in view["events"])
    assert all(e["details"]["warmup"] for e in view["events"])
    assert view["waiting_setups"] == []
    # Reading again changes nothing.
    assert strategy(api, session) == view


def test_events_are_the_same_whatever_the_step_size(api: TestClient) -> None:
    results = []
    for unit, count in (("5m", 7), ("1H", 1), ("1D", 1), ("1m", 500)):
        session = new_session(api, **FAST)
        warmup = strategy(api, session)["events"]
        reported = run_to_end(api, session, unit, count)
        final = strategy(api, session)
        assert final["events"] == warmup + reported
        results.append(final)
    assert all(result["events"] == results[0]["events"] for result in results)
    assert all(result["waiting_setups"] == results[0]["waiting_setups"] for result in results)
    kinds = {e["type"] for e in results[0]["events"]}
    assert kinds >= SETUP_KINDS, kinds  # the scenario exercises the whole rule


def test_nothing_is_reported_before_it_could_be_known(api: TestClient) -> None:
    session = new_session(api, **FAST)
    seen = strategy(api, session)["events"]
    while session["state"] != "COMPLETED":
        step(api, session, unit="1H", count=5)
        view = strategy(api, session)
        cursor = session["cursor_utc_ms"]
        assert view["cursor_utc_ms"] == cursor
        assert all(e["detected_at_utc_ms"] <= cursor for e in view["events"])
        assert all(e["event_time_utc_ms"] <= e["detected_at_utc_ms"] for e in view["events"])
        for event in view["events"]:
            assert all(s["confirmed_at_utc_ms"] <= cursor for s in event["swings"].values())
        # History is only ever appended to.
        assert view["events"][: len(seen)] == seen
        seen = view["events"]
        for setup in view["waiting_setups"]:
            assert setup["created_at_utc_ms"] <= cursor and setup["anchor_bars_left"] > 0
    # Nothing is signalled on the bar that closes exactly at the end of the period.
    assert not [
        e
        for e in seen
        if e["type"] != "SWING_CONFIRMED" and e["detected_at_utc_ms"] >= END_EXCLUSIVE_MS
    ]


def _bars(market_root: Path, timeframe: str, by_ms: int) -> list[Bar]:
    path = market_root / EURUSD / "bars" / f"timeframe={timeframe}" / "bars.parquet"
    table = pq.read_table(path).to_pylist()
    rows = sorted(table, key=lambda row: row["open_utc_ms"])
    return [
        Bar(r["open_utc_ms"], r["close_utc_ms"], r["open"], r["high"], r["low"], r["close"])
        for r in rows
        if r["close_utc_ms"] <= by_ms
    ]


def test_events_match_the_algorithm_fed_directly(api: TestClient, market_root: Path) -> None:
    session = new_session(api, **FAST)
    run_to_end(api, session, "4H", 1)
    served = strategy(api, session)["events"]

    direct = MtfStructureChoch(
        anchor_timeframe="15m",
        confirm_timeframe="5m",
        start_utc_ms=START_MS,
        end_exclusive_utc_ms=END_EXCLUSIVE_MS,
    )
    anchor, confirm = (_bars(market_root, tf, END_EXCLUSIVE_MS) for tf in ("15m", "5m"))

    def last_100_before_start(bars: list[Bar]) -> list[Bar]:
        before = [bar for bar in bars if bar.close_utc_ms <= START_MS][-100:]
        return before + [bar for bar in bars if bar.close_utc_ms > START_MS]

    feed = [(bar.close_utc_ms, 0, bar) for bar in last_100_before_start(anchor)]
    feed += [(bar.close_utc_ms, 1, bar) for bar in last_100_before_start(confirm)]
    expected = []
    for _, role, bar in sorted(feed, key=lambda item: item[:2]):
        expected += direct.on_anchor_bar(bar) if role == 0 else direct.on_confirm_bar(bar)

    assert [e["id"] for e in served] == [e.event_id for e in expected]
    assert [(e["type"], e["detected_at_utc_ms"], e["direction"]) for e in served] == [
        (e.type, e.detected_at_utc_ms, e.direction) for e in expected
    ]
    # Prices leave the API as decimal strings of the same points.
    for got, want in zip(served, expected, strict=True):
        assert {k: round(float(v) * 100000) for k, v in got["levels"].items()} == want.price_levels


def test_a_restart_in_the_middle_changes_nothing(
    api: TestClient, market_root: Path, tmp_path: Path
) -> None:
    straight = new_session(api, **FAST)
    run_to_end(api, straight, "1H", 6)

    resumed = new_session(api, **FAST)
    for _ in range(5):
        step(api, resumed, unit="1H", count=6)
    restarted = make_client(market_root, tmp_path)  # same database, new process state
    run_to_end(restarted, resumed, "1H", 6)
    assert strategy(restarted, resumed)["events"] == strategy(api, straight)["events"]


def test_a_resent_step_reports_the_same_events_once(api: TestClient) -> None:
    session = new_session(api, **FAST)
    command_id = str(uuid.uuid4())
    revision = session["revision"]
    first = step(api, session, unit="1D", count=1, command_id=command_id)
    assert first["strategy"]["events"]
    again = advance(
        api, session, unit="1D", count=1, command_id=command_id, expected_revision=revision
    )
    assert again.status_code == 200
    assert again.json()["replayed"] is True
    assert again.json()["strategy"]["events"] == first["strategy"]["events"]
    ids = [e["id"] for e in strategy(api, session)["events"]]
    assert len(ids) == len(set(ids))


def test_a_session_stepped_before_its_strategy_was_read_catches_up(api: TestClient) -> None:
    """Stepping first and reading later gives the same events as reading first."""
    read_first = new_session(api, **FAST)
    strategy(api, read_first)
    step(api, read_first, unit="1D", count=1)
    stepped_first = new_session(api, **FAST)
    step(api, stepped_first, unit="1D", count=1)
    assert strategy(api, stepped_first)["events"] == strategy(api, read_first)["events"]


@pytest.mark.parametrize("timeframes", [("1H", "30m"), ("4H", "1H")])
def test_default_and_larger_timeframes_run(api: TestClient, timeframes: tuple[str, str]) -> None:
    anchor, confirm = timeframes
    session = new_session(api, anchor_timeframe=anchor, confirm_timeframe=confirm)
    run_to_end(api, session, "1D", 1)
    view = strategy(api, session)
    assert {e["timeframe"] for e in view["events"]} <= {anchor, confirm}
    assert isinstance(view["warming_up"], bool)
