"""T10/T11: an automatic backtest uses the manual engine and strategy, places one order
per signal by the frozen policy, and is all-or-nothing: cancelled, failed or abandoned
runs leave no result and can be run again."""

from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from app.application import auto
from app.application.auto import Worker
from tests.integration.support import END_EXCLUSIVE_MS, EURUSD, START_MS
from tests.integration.test_replay_api import new_session, step
from tests.integration.test_strategy_api import strategy
from tests.integration.test_trading_api import command, order, pts, trading

FAST = {"anchor_timeframe": "15m", "confirm_timeframe": "5m"}
FIXED = {"sl_mode": "FIXED_PIPS", "sl_pips": "8", "tp_rr": "2"}
STRUCTURE = {"sl_mode": "STRUCTURE", "sl_buffer_pips": "0.35", "tp_rr": "1.5"}


def auto_session(api: TestClient, execution: dict[str, Any] = FIXED, **more: Any) -> dict[str, Any]:
    return new_session(api, mode="AUTO", execution=execution, **{**FAST, **more})


def worker(api: TestClient) -> Worker:
    state: Any = api.app.state  # type: ignore[attr-defined]
    return Worker(state.session_factory, state.market_store)


def job(api: TestClient, session: dict[str, Any]) -> dict[str, Any] | None:
    response = api.get(f"/api/v1/sessions/{session['id']}/job")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    session.update(body["session"])
    result: dict[str, Any] | None = body["job"]
    return result


def queue(api: TestClient, session: dict[str, Any]) -> dict[str, Any]:
    response = api.post(f"/api/v1/sessions/{session['id']}/run")
    assert response.status_code == 202, response.text
    session.update(response.json()["session"])
    result: dict[str, Any] = response.json()["job"]
    return result


def run(api: TestClient, session: dict[str, Any]) -> dict[str, Any]:
    queue(api, session)
    assert worker(api).run_next() is True
    result = job(api, session)
    assert result is not None
    return result


def intents(api: TestClient, session: dict[str, Any]) -> list[dict[str, Any]]:
    response = api.get(f"/api/v1/sessions/{session['id']}/intents")
    assert response.status_code == 200
    result: list[dict[str, Any]] = response.json()
    return result


def signals(api: TestClient, session: dict[str, Any]) -> list[dict[str, Any]]:
    return [e for e in strategy(api, session)["events"] if e["type"] == "SIGNAL_READY"]


@pytest.fixture(scope="module")
def ticks(market_root: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    table = pq.read_table(market_root / EURUSD / "ticks").sort_by(
        [("ts_utc_ms", "ascending"), ("seq", "ascending")]
    )
    return (
        table.column("ts_utc_ms").to_numpy(),
        table.column("bid").to_numpy().astype(np.int64),
        table.column("ask").to_numpy().astype(np.int64),
    )


def test_a_run_covers_the_period_and_gives_every_signal_one_intent(
    api: TestClient, ticks: tuple[np.ndarray, np.ndarray, np.ndarray]
) -> None:
    session = auto_session(api)
    assert session["state"] == "DRAFT"
    assert job(api, session) is None
    queued = queue(api, session)
    assert (queued["state"], queued["attempt"], queued["progress_pct"]) == ("QUEUED", 1, 0.0)
    assert session["state"] == "QUEUED"
    assert queue(api, session)["attempt"] == 1  # asking again changes nothing

    assert worker(api).run_next() is True
    done = job(api, session)
    assert done is not None
    assert (done["state"], done["progress_pct"], done["error_code"]) == ("COMPLETED", 100.0, None)
    assert (session["state"], session["cursor_utc_ms"]) == ("COMPLETED", END_EXCLUSIVE_MS)

    found = signals(api, session)
    placed = intents(api, session)
    assert len(found) >= 2, "the scenario needs more than one signal"
    assert [i["signal_id"] for i in placed] == [s["id"] for s in found]
    assert [i["at_utc_ms"] for i in placed] == [s["detected_at_utc_ms"] for s in found]
    assert [i["side"] for i in placed] == [
        "BUY" if s["direction"] == "LONG" else "SELL" for s in found
    ]

    book = trading(api, session)
    orders = {o["id"]: o for o in book["orders"]}
    trades = {t["order_id"]: t for t in book["trades"]}
    ts, bid, ask = ticks
    filled = 0
    for intent in placed:
        assert intent["outcome"] == "ORDER", intent
        placed_order = orders[intent["order_id"]]
        assert (placed_order["source"], placed_order["signal_id"], placed_order["type"]) == (
            "AUTO",
            intent["signal_id"],
            "MARKET",
        )
        assert placed_order["submitted_at_ms"] == intent["at_utc_ms"]
        # Filled on the first tick at or after the bar close that completed the signal.
        i = int(np.searchsorted(ts, intent["at_utc_ms"], side="left"))
        if i >= len(ts) or ts[i] >= END_EXCLUSIVE_MS:
            assert placed_order["state"] == "EXPIRED_AT_END"
            continue
        if placed_order["state"] != "FILLED":
            assert placed_order["state"] == "REJECTED" and placed_order["reason"]
            continue
        filled += 1
        trade = trades[placed_order["id"]]
        buy = trade["side"] == "BUY"
        entry = int(ask[i]) if buy else int(bid[i])
        assert (trade["entry_ts_ms"], pts(trade["entry_price"])) == (int(ts[i]), entry)
        # Fixed stop 8 pips = 80 points from the actual fill; target 2R from the fill.
        sign = 1 if buy else -1
        assert pts(trade["sl_price"]) == entry - sign * 80
        assert pts(trade["tp_price"]) == entry + sign * 160
        # Sized at submission on the fixed distance: 3% of the balance then / 80 points.
        assert Decimal(placed_order["planned_risk"]) <= Decimal("0.03") * Decimal("10000") * 2
        assert Decimal(trade["lots"]) == Decimal(placed_order["lots"])
    assert filled >= 2

    # A finished run cannot be run again or cancelled.
    assert api.post(f"/api/v1/sessions/{session['id']}/run").json()["code"] == "RUN_COMPLETED"
    assert (
        api.post(f"/api/v1/sessions/{session['id']}/job/cancel").json()["code"] == "RUN_NOT_ACTIVE"
    )


def test_the_same_period_gives_the_same_signals_as_a_manual_replay(api: TestClient) -> None:
    automatic = auto_session(api)
    run(api, automatic)
    manual = new_session(api, **FAST)
    while manual["state"] != "COMPLETED":
        step(api, manual, unit="1D", count=1)
    assert strategy(api, manual)["events"] == strategy(api, automatic)["events"]
    assert len(signals(api, automatic)) >= 2


def test_the_same_orders_placed_by_hand_give_the_same_trades(api: TestClient) -> None:
    """T10: the automatic run's order timeline, replayed through the manual commands."""
    automatic = auto_session(api)
    run(api, automatic)
    auto_book = trading(api, automatic)
    auto_orders = sorted(auto_book["orders"], key=lambda o: o["id"])
    auto_trades = {t["order_id"]: t for t in auto_book["trades"]}
    assert len(auto_trades) >= 2

    # Same account, but a generous risk limit: the hand-placed copies name the volume and
    # the final prices outright, so the manual sizing rule must not get in the way.
    manual = new_session(api, account={"risk_pct": "50"}, **FAST)
    for placed in auto_orders:
        while manual["cursor_utc_ms"] < placed["submitted_at_ms"]:
            step(api, manual, unit="5m", count=1)
        assert manual["cursor_utc_ms"] == placed["submitted_at_ms"]
        trade = auto_trades.get(placed["id"])
        if trade is None:
            continue  # never filled in the automatic run either
        draft = order(
            trade["side"], pts(trade["sl_price"]), pts(trade["tp_price"]), lots=trade["lots"]
        )
        response = command(api, manual, "orders", {"order": draft})
        assert response.status_code == 201, response.text
        manual.update(response.json()["session"])
    while manual["state"] != "COMPLETED":
        step(api, manual, unit="1D", count=1)

    manual_book = trading(api, manual)
    facts = [
        "side",
        "lots",
        "entry_price",
        "entry_ts_ms",
        "sl_price",
        "tp_price",
        "state",
        "exit_price",
        "exit_ts_ms",
        "exit_reason",
        "pnl",
        "end_price",
        "end_unrealized_pnl",
    ]

    def rows(book: dict[str, Any]) -> list[list[Any]]:
        return [[t[f] for f in facts] for t in sorted(book["trades"], key=lambda t: t["id"])]

    assert rows(manual_book) == rows(auto_book)
    for name in ("balance", "equity", "max_equity_drawdown", "max_balance_drawdown"):
        assert manual_book["account"][name] == auto_book["account"][name]


def test_structure_stop_uses_the_signal_reference_and_the_actual_fill(api: TestClient) -> None:
    session = auto_session(api, STRUCTURE)
    run(api, session)
    by_id = {s["id"]: s for s in signals(api, session)}
    book = trading(api, session)
    orders = {o["id"]: o for o in book["orders"]}
    trades = {t["order_id"]: t for t in book["trades"]}
    checked = 0
    for intent in intents(api, session):
        if intent["outcome"] != "ORDER" or intent["order_id"] not in trades:
            assert intent["outcome"] == "ORDER" or intent["reason_code"]
            continue
        trade = trades[intent["order_id"]]
        reference = pts(by_id[intent["signal_id"]]["levels"]["sl_reference"])
        sign = 1 if trade["side"] == "BUY" else -1
        # 0.35 pips is 3.5 points: rounded away from the entry to 4.
        stop = reference - sign * 4
        assert pts(trade["sl_price"]) == stop
        distance = (pts(trade["entry_price"]) - stop) * sign
        if distance > 0:
            # 1.5R from the actual fill, rounded away from the entry.
            assert pts(trade["tp_price"]) == pts(trade["entry_price"]) + sign * -(
                -distance * 3 // 2
            )
            assert trade["initial_risk"] is not None
        else:  # gapped through the stop before filling: closed at once, risk not valid
            assert (trade["exit_reason"], trade["initial_risk"]) == ("SL", None)
            assert trade["exit_ts_ms"] == trade["entry_ts_ms"]
        assert orders[intent["order_id"]]["source"] == "AUTO"
        checked += 1
    assert checked >= 2


def test_a_signal_the_account_cannot_trade_is_kept_with_the_reason(api: TestClient) -> None:
    # 3% of 20 USD cannot pay for the smallest volume at an 8-pip stop.
    session = auto_session(api, account={"initial_balance": "20"})
    assert run(api, session)["state"] == "COMPLETED"
    placed = intents(api, session)
    assert len(placed) == len(signals(api, session)) >= 2
    assert {(i["outcome"], i["reason_code"], i["order_id"]) for i in placed} == {
        ("REJECTED", "RISK_BELOW_MIN_LOT", None)
    }
    assert all(i["reason_message"] for i in placed)
    book = trading(api, session)
    assert (book["orders"], book["trades"], book["account"]["balance"]) == ([], [], "20.00")


def test_two_runs_of_the_same_setup_are_identical(api: TestClient) -> None:
    first, second = auto_session(api), auto_session(api)
    run(api, first)
    run(api, second)
    assert trading(api, first) == trading(api, second)
    assert intents(api, first) == intents(api, second)
    assert strategy(api, first)["events"] == strategy(api, second)["events"]


def nothing_stored(api: TestClient, session: dict[str, Any]) -> None:
    book = trading(api, session)
    assert (book["orders"], book["trades"], book["account"]["balance"]) == ([], [], "10000.00")
    assert intents(api, session) == []
    view = strategy(api, session)
    assert view["cursor_utc_ms"] == START_MS == session["cursor_utc_ms"]
    assert all(e["detected_at_utc_ms"] <= START_MS for e in view["events"])  # warm-up only


def test_cancelled_before_it_starts(api: TestClient) -> None:
    session = auto_session(api)
    queue(api, session)
    response = api.post(f"/api/v1/sessions/{session['id']}/job/cancel")
    assert response.status_code == 200
    assert response.json()["job"]["state"] == "CANCELLED"
    assert response.json()["session"]["state"] == "CANCELLED"
    assert worker(api).run_next() is False  # nothing left to run
    nothing_stored(api, session)

    again = run(api, session)
    assert (again["state"], again["attempt"], again["cancel_requested"]) == ("COMPLETED", 2, False)


def test_cancelled_while_running_leaves_no_result_and_can_be_run_again(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    reference = auto_session(api)
    run(api, reference)

    session = auto_session(api)
    queue(api, session)
    monkeypatch.setattr(auto, "CHECKPOINT_SECONDS", 0.0)
    runner = worker(api)
    reports: list[dict[str, Any]] = []
    checkpoint = runner._checkpoint

    def cancel_on_the_third_report(session_id: str, clock: int) -> bool:
        current = job(api, session)
        assert current is not None
        reports.append(current)
        if len(reports) == 3:
            assert api.post(f"/api/v1/sessions/{session_id}/job/cancel").status_code == 200
        return checkpoint(session_id, clock)

    monkeypatch.setattr(runner, "_checkpoint", cancel_on_the_third_report)
    assert runner.run_next() is True
    # While it ran, it said so, and its progress only moved forward.
    assert [r["state"] for r in reports] == ["RUNNING"] * 3
    assert reports[0]["progress_pct"] <= reports[1]["progress_pct"] <= reports[2]["progress_pct"]
    assert reports[2]["progress_pct"] < 100

    stopped = job(api, session)
    assert stopped is not None
    assert (stopped["state"], session["state"]) == ("CANCELLED", "CANCELLED")
    assert stopped["finished_at"] is not None
    nothing_stored(api, session)

    monkeypatch.undo()
    again = run(api, session)
    assert (again["state"], again["attempt"]) == ("COMPLETED", 2)
    assert trading(api, session) == trading(api, reference)


def test_a_failed_run_says_so_and_can_be_retried(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = auto_session(api)
    queue(api, session)

    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(auto, "simulate", broken)
    assert worker(api).run_next() is True
    failed = job(api, session)
    assert failed is not None
    assert (failed["state"], failed["error_code"], session["state"]) == (
        "FAILED",
        "RUN_ERROR",
        "FAILED",
    )
    assert "RuntimeError" in failed["error_message"]
    assert "disk on fire" not in failed["error_message"]  # internals stay in the log
    nothing_stored(api, session)

    monkeypatch.undo()
    retried = run(api, session)
    assert (retried["state"], retried["attempt"], retried["error_code"]) == ("COMPLETED", 2, None)
    assert len(intents(api, session)) >= 2


def test_a_run_whose_worker_died_is_failed_not_left_running(api: TestClient) -> None:
    session = auto_session(api)
    queue(api, session)
    dead = worker(api)
    assert dead.claim() == session["id"]  # claimed, then the process disappears
    running = job(api, session)
    assert running is not None and running["state"] == "RUNNING"

    survivor = worker(api)
    assert survivor.fail_abandoned() == 0  # still within the heartbeat window
    later = dt.datetime.now(dt.UTC) + auto.HEARTBEAT_TIMEOUT + dt.timedelta(seconds=1)
    assert survivor.fail_abandoned(now=later) == 1
    failed = job(api, session)
    assert failed is not None
    assert (failed["state"], failed["error_code"], session["state"]) == (
        "FAILED",
        "WORKER_STOPPED",
        "FAILED",
    )
    # Whatever the dead worker might still try to write is refused.
    assert dead._checkpoint(session["id"], START_MS + 1) is True
    nothing_stored(api, session)
    assert run(api, session)["state"] == "COMPLETED"


def test_only_one_worker_can_claim_a_run(api: TestClient) -> None:
    session = auto_session(api)
    queue(api, session)
    workers = [worker(api) for _ in range(6)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        claims = list(pool.map(lambda w: w.claim(), workers))
    assert sorted(c for c in claims if c) == [session["id"]]


def test_runs_are_taken_in_the_order_they_were_queued(api: TestClient) -> None:
    first, second = auto_session(api), auto_session(api)
    queue(api, first)
    queue(api, second)
    runner = worker(api)
    assert runner.run_next() and job(api, first)["state"] == "COMPLETED"  # type: ignore[index]
    assert job(api, second)["state"] == "QUEUED"  # type: ignore[index]
    assert runner.run_next() and job(api, second)["state"] == "COMPLETED"  # type: ignore[index]
    assert runner.run_next() is False


def test_only_automatic_sessions_run_and_they_cannot_be_stepped_by_hand(api: TestClient) -> None:
    manual = new_session(api, **FAST)
    for path in ("run", "job/cancel"):
        response = api.post(f"/api/v1/sessions/{manual['id']}/{path}")
        assert (response.status_code, response.json()["code"]) == (409, "NOT_AN_AUTO_SESSION")
    assert api.get(f"/api/v1/sessions/{manual['id']}/job").status_code == 409
    assert intents(api, manual) == []

    automatic = auto_session(api)
    response = command(api, automatic, "advance", {"unit": "1H", "count": 1, "timeframes": []})
    assert (response.status_code, response.json()["code"]) == (409, "NOT_A_MANUAL_SESSION")
    response = command(api, automatic, "orders", {"order": order("BUY", 100000, 120000)})
    assert (response.status_code, response.json()["code"]) == (409, "NOT_A_MANUAL_SESSION")
    assert api.get("/api/v1/sessions/unknown/job").status_code == 404


def test_a_stop_that_the_price_grid_cannot_express_is_refused_at_creation(api: TestClient) -> None:
    from tests.integration.support import request_body

    body = request_body(mode="AUTO", execution={"sl_mode": "FIXED_PIPS", "sl_pips": "8.05"})
    response = api.post("/api/v1/sessions", json=body)
    assert (response.status_code, response.json()["code"]) == (422, "SL_PIPS_OFF_TICK_GRID")
