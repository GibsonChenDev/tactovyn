"""Structure on the timeframes a backtest did not choose: worked out on request, equal to
the strategy fed directly, never ahead of the clock and the same however it is asked for."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.application import structure
from app.domain.market.timeframe import TIMEFRAMES, Timeframe
from app.domain.strategy.events import StrategyEvent
from app.domain.strategy.smc_v1.v0_1_0 import SmcV1Structure
from app.infrastructure.db.models import StrategyEventRow, StrategyStateRow
from tests.integration.support import END_EXCLUSIVE_MS, START_MS
from tests.integration.test_replay_api import advance, bars, new_session, step
from tests.integration.test_strategy_api import _bars, strategy

SMC = {"strategy_id": "smc_v1", "strategy_version": "0.1.0", "anchor_timeframe": "15m"}
OTHERS = [tf.value for tf in TIMEFRAMES if tf.value != "15m"]


def ask(
    api: TestClient,
    session: dict[str, Any],
    timeframe: str,
    after: int = START_MS - 7 * 86_400_000,
    by: int = END_EXCLUSIVE_MS + 10**10,
) -> dict[str, Any]:
    """Everything in ``(after, by]``, asked for in stretches the server allows."""
    longest = structure.MAX_BARS * Timeframe(timeframe).duration_ms
    whole: dict[str, Any] | None = None
    while whole is None or whole["known_until_utc_ms"] == after:
        response = api.get(
            f"/api/v1/sessions/{session['id']}/structure",
            params={"timeframe": timeframe, "after": after, "by": min(by, after + longest)},
        )
        assert response.status_code == 200, response.text
        part = response.json()
        if whole:
            part = {**part, "events": whole["events"] + part["events"]}
        whole = part
        after += longest
    return whole


def directly(market_root: Path, timeframe: str, by: int) -> list[StrategyEvent]:
    runner = SmcV1Structure(timeframe=timeframe, start_utc_ms=START_MS)
    return [e for bar in _bars(market_root, timeframe, by) for e in runner.on_bar(timeframe, bar)]


@pytest.mark.parametrize("timeframe", [tf.value for tf in TIMEFRAMES])
def test_every_timeframe_shows_what_the_strategy_finds_on_its_bars(
    api: TestClient, market_root: Path, timeframe: str
) -> None:
    session = new_session(api, **SMC)
    for _ in range(3):
        served = ask(api, session, timeframe)
        cursor = session["cursor_utc_ms"]
        assert served["known_until_utc_ms"] == cursor
        expected = directly(market_root, timeframe, cursor)
        assert [e["id"] for e in served["events"]] == [e.event_id for e in expected]
        assert [e["detected_at_utc_ms"] for e in served["events"]] == [
            e.detected_at_utc_ms for e in expected
        ]
        assert {e["timeframe"] for e in served["events"]} <= {timeframe}
        assert all(e["detected_at_utc_ms"] <= cursor for e in served["events"])
        step(api, session, unit="1D", count=1)
    if timeframe in ("1m", "5m", "15m", "30m"):
        assert served["events"]  # the test data is five days: too short for the others


def test_the_backtest_s_own_timeframe_reads_the_same_either_way(api: TestClient) -> None:
    session = new_session(api, **SMC)
    step(api, session, unit="1D", count=2)
    stored = strategy(api, session)
    assert (stored["timeframes"], stored["any_timeframe"]) == (["15m"], True)
    asked = ask(api, session, "15m")
    assert asked["events"] == stored["events"] != []
    assert asked["pending_swings"] == stored["pending_swings"]


def test_steps_carry_the_structure_of_the_timeframes_on_screen(api: TestClient) -> None:
    session = new_session(api, **SMC)
    start = session["cursor_utc_ms"]
    known: dict[str, list[Any]] = {"5m": [], "1m": []}
    for unit, count in [("5m", 3), ("1m", 7), ("4H", 1), ("1H", 20), ("1m", 1), ("1D", 1)]:
        body = step(api, session, unit=unit, count=count, timeframes=["5m", "1m"])
        assert set(body["structure"]) == {"5m", "1m"}
        assert {e["timeframe"] for e in body["strategy"]["events"]} <= {"15m"}
        for timeframe, part in body["structure"].items():
            assert part["from_utc_ms"] == body["from_cursor_utc_ms"]
            assert part["known_until_utc_ms"] == body["to_cursor_utc_ms"]
            known[timeframe] += part["events"]
    for timeframe, events in known.items():
        asked = ask(api, session, timeframe, after=start)
        assert events == asked["events"] != []
        assert body["structure"][timeframe]["pending_swings"] == asked["pending_swings"]


def test_the_timeframe_of_the_backtest_is_not_sent_twice(api: TestClient) -> None:
    session = new_session(api, **SMC)
    body = step(api, session, unit="1H", timeframes=["15m", "1m"])
    assert set(body["structure"]) == {"1m"}


def test_a_resent_step_reports_the_same_structure(api: TestClient) -> None:
    session = new_session(api, **SMC)
    command_id, revision = str(uuid.uuid4()), session["revision"]
    first = step(api, session, unit="4H", timeframes=["1m"], command_id=command_id)
    assert first["structure"]["1m"]["events"]
    again = advance(
        api,
        session,
        unit="4H",
        timeframes=["1m"],
        command_id=command_id,
        expected_revision=revision,
    ).json()
    assert again["replayed"] is True
    assert again["structure"] == first["structure"]


def test_a_step_longer_than_one_request_leaves_the_timeframe_out(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(structure, "MAX_BARS", 60)
    session = new_session(api, **SMC)
    body = step(api, session, unit="4H", timeframes=["1m", "5m"])
    assert set(body["structure"]) == {"5m"}


def test_asking_for_less_gives_a_part_of_the_same(api: TestClient) -> None:
    session = new_session(api, **SMC)
    step(api, session, unit="1D", count=2)
    whole = ask(api, session, "1m", after=START_MS)
    middle = START_MS + 9 * 3_600_000
    early = ask(api, session, "1m", after=START_MS, by=middle)
    late = ask(api, session, "1m", after=middle)
    assert early["known_until_utc_ms"] == middle
    assert early["events"] + late["events"] == whole["events"]
    assert late["has_older"] and whole["has_older"]
    oldest = bars(api, session, "1H")["bars"][0]["open_utc_ms"]
    assert not ask(api, session, "1H", after=oldest)["has_older"]


def test_what_cannot_be_asked_for(api: TestClient) -> None:
    session = new_session(api, **SMC)
    url = f"/api/v1/sessions/{session['id']}/structure"
    too_long = structure.MAX_BARS * 60_000 + 1
    response = api.get(
        url, params={"timeframe": "1m", "after": START_MS - too_long, "by": START_MS}
    )
    assert (response.status_code, response.json()["code"]) == (422, "RANGE_TOO_LONG")
    # Nothing is known after the clock, so asking only for that gives nothing.
    ahead = api.get(url, params={"timeframe": "1m", "after": START_MS + 1, "by": START_MS + 10**9})
    assert ahead.json()["events"] == []
    two = new_session(api)  # a strategy that needs its two timeframes together
    assert strategy(api, two)["any_timeframe"] is False
    response = api.get(
        f"/api/v1/sessions/{two['id']}/structure",
        params={"timeframe": "1m", "after": 0, "by": 1},
    )
    assert (response.status_code, response.json()["code"]) == (422, "ONE_TIMEFRAME_ONLY")
    assert step(api, two, unit="1H", timeframes=["1m"])["structure"] == {}


def test_a_backtest_made_before_shows_every_timeframe_too(api: TestClient) -> None:
    """v0.1.10 and v0.1.11 stored the events and the state of four more timeframes."""
    session, twin = new_session(api, **SMC), new_session(api, **SMC)
    for each in (session, twin):
        step(api, each, unit="1D", count=1)
    hourly = SmcV1Structure(timeframe="1H", start_utc_ms=START_MS)
    with api.app.state.session_factory() as db:  # type: ignore[attr-defined]
        saved = db.get(StrategyStateRow, session["id"])
        saved.state = {"frames": {"15m": saved.state, "1H": hourly.state_json()}}
        db.add(
            StrategyEventRow(
                session_id=session["id"],
                event_id="SW-1H-H-1",
                type="SWING_CONFIRMED",
                timeframe="1H",
                event_time_utc_ms=START_MS,
                detected_at_utc_ms=START_MS + 1,
                reason_code="ZIGZAG_HIGH_FINAL",
                payload={"referenced_swings": {}, "price_levels": {}, "details": {}},
            )
        )
        db.commit()
    for each in (session, twin):
        step(api, each, unit="1D", count=1)
    now, expected = strategy(api, session), strategy(api, twin)
    assert now == expected
    assert now["timeframes"] == ["15m"]
    for timeframe in OTHERS:
        assert ask(api, session, timeframe) == ask(api, twin, timeframe)


def test_a_long_backtest_leaves_its_events_to_be_asked_for(api: TestClient) -> None:
    session = new_session(api, **SMC)
    step(api, session, unit="1D", count=2)
    whole = strategy(api, session)
    count = len(whole["events"])
    url = f"/api/v1/sessions/{session['id']}/strategy"
    assert api.get(url, params={"max_events": count}).json() == whole
    short = api.get(url, params={"max_events": count - 1}).json()
    assert short == {**whole, "events": [], "events_left_out": True}
    # Not from a strategy whose events cannot be had any other way.
    two = new_session(api)
    url = f"/api/v1/sessions/{two['id']}/strategy"
    assert api.get(url, params={"max_events": 0}).json() == strategy(api, two)


def test_bars_can_be_paged_forwards_from_any_moment(api: TestClient) -> None:
    session = new_session(api, **SMC)
    step(api, session, unit="1D", count=1)
    step(api, session, unit="1m", count=7)
    url = f"/api/v1/sessions/{session['id']}/bars"
    whole = bars(api, session, "5m")
    assert whole["partial"] and not whole["has_more"]
    shown = whole["bars"][:100]
    while True:
        page = api.get(
            url, params={"timeframe": "5m", "after": shown[-1]["open_utc_ms"], "limit": 90}
        ).json()
        shown += page["bars"]
        assert len(page["bars"]) <= 90
        if not page["has_more"]:
            break
        assert page["partial"] is None  # it follows the newest closed bar only
    assert shown == whole["bars"]
    assert page["partial"] == whole["partial"]
    both = api.get(url, params={"timeframe": "5m", "after": 1, "before": 2})
    assert (both.status_code, both.json()["code"]) == (422, "BEFORE_AND_AFTER")
