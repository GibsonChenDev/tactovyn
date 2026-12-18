"""T04–T09 through the API: orders fill only on later ticks at Bid/Ask, results do not
depend on step size, commands are safe to resend, and the end of the period closes nothing."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from tests.integration.support import (
    END_EXCLUSIVE_MS,
    EURUSD,
    START_MS,
    XAUUSD,
    make_client,
)
from tests.integration.test_replay_api import new_session, step

Ticks = tuple[np.ndarray, np.ndarray, np.ndarray]
POINT = Decimal("0.00001")


@pytest.fixture(scope="module")
def ticks(market_root: Path) -> Ticks:
    """Every EURUSD tick as (ts_utc_ms, bid points, ask points), in source order."""
    table = pq.read_table(market_root / EURUSD / "ticks").sort_by(
        [("ts_utc_ms", "ascending"), ("seq", "ascending")]
    )
    return (
        table.column("ts_utc_ms").to_numpy(),
        table.column("bid").to_numpy().astype(np.int64),
        table.column("ask").to_numpy().astype(np.int64),
    )


def px(points: int) -> str:
    return str((points * POINT).quantize(POINT))


def pts(price: str) -> int:
    return int(Decimal(price) / POINT)


def trading(api: TestClient, session: dict[str, Any]) -> dict[str, Any]:
    response = api.get(f"/api/v1/sessions/{session['id']}/trading")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    session.update(body["session"])
    result: dict[str, Any] = body["trading"]
    return result


def command(
    api: TestClient, session: dict[str, Any], path: str, extra: dict[str, Any] | None = None
) -> Any:
    return api.post(
        f"/api/v1/sessions/{session['id']}/{path}",
        json={
            "command_id": str(uuid.uuid4()),
            "expected_revision": session["revision"],
            **(extra or {}),
        },
    )


def order(
    side: str, sl: int, tp: int, *, limit: int | None = None, lots: str | None = None
) -> dict[str, Any]:
    return {
        "side": side,
        "type": "MARKET" if limit is None else "LIMIT",
        "limit_price": None if limit is None else px(limit),
        "sl_price": px(sl),
        "tp_price": px(tp),
        "lots": lots,
    }


def submit(api: TestClient, session: dict[str, Any], draft: dict[str, Any]) -> dict[str, Any]:
    response = command(api, session, "orders", {"order": draft})
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    session.update(body["session"])
    result: dict[str, Any] = body["trading"]
    return result


def ok(api: TestClient, session: dict[str, Any], path: str) -> dict[str, Any]:
    response = command(api, session, path)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    session.update(body["session"])
    result: dict[str, Any] = body["trading"]
    return result


def last_before(ticks: Ticks, ms: int) -> tuple[int, int, int]:
    ts, bid, ask = ticks
    i = int(np.searchsorted(ts, ms, side="left")) - 1
    return int(ts[i]), int(bid[i]), int(ask[i])


def first_from(ticks: Ticks, ms: int, condition: Any = None) -> tuple[int, int, int]:
    """First tick at or after ``ms`` (optionally: on which ``condition(bid, ask)`` holds)."""
    ts, bid, ask = ticks
    i = int(np.searchsorted(ts, ms, side="left"))
    if condition is not None:
        hits = np.flatnonzero(condition(bid[i:], ask[i:]))
        assert hits.size, "the scenario never happens in the data"
        i += int(hits[0])
    return int(ts[i]), int(bid[i]), int(ask[i])


# --------------------------------------------------------------------- snapshot


def test_a_new_session_has_the_configured_account_and_the_last_known_quote(
    api: TestClient, ticks: Ticks
) -> None:
    session = new_session(api)
    view = trading(api, session)
    ts, bid, ask = last_before(ticks, START_MS)
    assert view["quote"] == {
        "ts_utc_ms": ts,
        "bid": px(bid),
        "ask": px(ask),
        "spread_pips": f"{(ask - bid) / 10:.1f}",
    }
    assert ts < START_MS  # never a tick at or after the clock
    account = view["account"]
    assert (account["balance"], account["equity"], account["free_margin"]) == (
        "10000.00",
        "10000.00",
        "10000.00",
    )
    assert (account["risk_pct"], account["risk_budget"], account["leverage"]) == (
        "3",
        "300.00",
        100,
    )
    assert view["orders"] == [] and view["trades"] == []


def test_the_quote_follows_the_clock_and_never_runs_ahead(api: TestClient, ticks: Ticks) -> None:
    session = new_session(api)
    for _ in range(5):
        body = step(api, session, unit="5m")
        ts, bid, ask = last_before(ticks, session["cursor_utc_ms"])
        quote = body["trading"]["quote"]
        assert (quote["ts_utc_ms"], quote["bid"], quote["ask"]) == (ts, px(bid), px(ask))


# ---------------------------------------------------------------------- preview


def test_preview_sizes_the_order_and_changes_nothing(api: TestClient, ticks: Ticks) -> None:
    session = new_session(api)
    _, bid, ask = last_before(ticks, START_MS)
    response = api.post(
        f"/api/v1/sessions/{session['id']}/orders/preview",
        json=order("BUY", ask - 300, ask + 600),
    )
    assert response.status_code == 200, response.text
    preview = response.json()["preview"]
    assert preview["expected_entry_price"] == px(ask)
    assert (preview["stop_pips"], preview["target_pips"], preview["reward_to_risk"]) == (
        "30.0",
        "60.0",
        "2.00",
    )
    assert (preview["lots"], preview["max_lots"]) == ("1.00", "1.00")
    assert (preview["planned_risk"], preview["planned_reward"]) == ("300.00", "600.00")
    margin = (Decimal(ask) * POINT * 100000 / 100).quantize(Decimal("0.01"), rounding="ROUND_UP")
    assert Decimal(preview["margin"]) == margin
    assert Decimal(preview["free_margin_after"]) == Decimal("10000") - margin
    assert (preview["open_risk_after"], preview["open_risk_after_pct"]) == ("300.00", "3.00")
    after = trading(api, session)
    assert after["orders"] == [] and session["revision"] == 0


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"sl_price": "9.00000"}, "SL_WRONG_SIDE"),
        ({"tp_price": "0.50000"}, "TP_WRONG_SIDE"),
        ({"lots": "5.00"}, "LOTS_ABOVE_RISK"),
        ({"lots": "0.005"}, "LOTS_OFF_STEP"),
        ({"sl_price": "1.000001"}, "SL_OFF_TICK_GRID"),
        ({"type": "LIMIT", "limit_price": "9.00000"}, "LIMIT_NOT_BELOW_ASK"),
        ({"type": "LIMIT"}, "LIMIT_PRICE_REQUIRED"),
    ],
)
def test_invalid_orders_are_explained_and_not_recorded(
    api: TestClient, ticks: Ticks, change: dict[str, Any], code: str
) -> None:
    session = new_session(api)
    _, _, ask = last_before(ticks, START_MS)
    draft = {**order("BUY", ask - 300, ask + 600), **change}
    preview = api.post(f"/api/v1/sessions/{session['id']}/orders/preview", json=draft)
    assert preview.status_code == 200, preview.text
    assert preview.json()["rejection"]["code"] == code
    assert preview.json()["preview"] is None
    response = command(api, session, "orders", {"order": draft})
    assert response.status_code == 422
    assert response.json()["code"] == code
    view = trading(api, session)
    assert view["orders"] == [] and session["revision"] == 0  # nothing happened


# ----------------------------------------------------------------------- fills


def test_a_market_order_waits_for_the_next_tick_and_fills_at_its_ask(
    api: TestClient, ticks: Ticks
) -> None:
    session = new_session(api)
    step(api, session, unit="1m", count=7)
    cursor = session["cursor_utc_ms"]
    _, ref_bid, ref_ask = last_before(ticks, cursor)
    view = submit(api, session, order("BUY", ref_ask - 5000, ref_ask + 9000, lots="0.05"))
    (pending,) = view["orders"]
    assert (pending["state"], pending["trade_id"]) == ("PENDING", None)
    assert (pending["ref_bid"], pending["ref_ask"]) == (px(ref_bid), px(ref_ask))
    assert view["trades"] == []  # not filled by placing it
    assert view["account"]["used_margin"] == "0.00"  # pending orders hold no margin

    body = step(api, session, unit="1m")
    fill_ts, fill_bid, fill_ask = first_from(ticks, cursor)
    (filled,) = body["trading"]["orders"]
    (trade,) = body["trading"]["trades"]
    assert (filled["state"], filled["trade_id"]) == ("FILLED", trade["id"])
    assert (trade["entry_ts_ms"], trade["entry_price"]) == (fill_ts, px(fill_ask))
    assert fill_ts >= cursor
    assert (trade["state"], trade["lots"], trade["side"]) == ("OPEN", "0.05", "BUY")
    # Marked at the Bid of the last tick before the new clock.
    _, now_bid, _ = last_before(ticks, session["cursor_utc_ms"])
    assert Decimal(trade["unrealized_pnl"]) == Decimal(now_bid - fill_ask) * 5 / 100
    account = body["trading"]["account"]
    assert Decimal(account["equity"]) == Decimal("10000") + Decimal(trade["unrealized_pnl"])
    assert account["balance"] == "10000.00"
    assert Decimal(account["free_margin"]) == Decimal(account["equity"]) - Decimal(trade["margin"])


def test_stop_loss_and_take_profit_exit_at_the_first_tick_that_reaches_them(
    api: TestClient, ticks: Ticks
) -> None:
    session = new_session(api)
    cursor = session["cursor_utc_ms"]
    _, bid, ask = last_before(ticks, cursor)
    # A long with a near stop and a short with a near target: both exits are on record.
    submit(api, session, order("BUY", bid - 40, ask + 4000, lots="0.05"))
    submit(api, session, order("SELL", ask + 4000, bid - 40, lots="0.05"))
    fill_ts, fill_bid, fill_ask = first_from(ticks, cursor)
    long_exit = first_from(ticks, fill_ts + 1, lambda b, a: (b <= bid - 40) | (b >= ask + 4000))
    short_exit = first_from(ticks, fill_ts + 1, lambda b, a: (a <= bid - 40) | (a >= ask + 4000))
    session_hours = (max(long_exit[0], short_exit[0]) - cursor) // 3_600_000 + 1
    body = step(api, session, unit="1H", count=int(session_hours))
    trades = {t["side"]: t for t in body["trading"]["trades"]}
    long, short = trades["BUY"], trades["SELL"]
    assert (long["entry_price"], short["entry_price"]) == (px(fill_ask), px(fill_bid))
    assert (long["state"], long["exit_ts_ms"], long["exit_price"]) == (
        "CLOSED",
        long_exit[0],
        px(long_exit[1]),  # longs leave at the Bid
    )
    assert (short["state"], short["exit_ts_ms"], short["exit_price"]) == (
        "CLOSED",
        short_exit[0],
        px(short_exit[2]),  # shorts leave at the Ask
    )
    assert long["exit_reason"] == ("SL" if long_exit[1] <= bid - 40 else "TP")
    assert short["exit_reason"] == ("TP" if short_exit[2] <= bid - 40 else "SL")
    assert Decimal(long["pnl"]) == Decimal(long_exit[1] - fill_ask) / 20
    assert Decimal(short["pnl"]) == Decimal(fill_bid - short_exit[2]) / 20
    account = body["trading"]["account"]
    assert Decimal(account["balance"]) == 10000 + Decimal(long["pnl"]) + Decimal(short["pnl"])
    assert account["used_margin"] == "0.00"


def test_a_limit_order_fills_only_when_the_ask_reaches_it(api: TestClient, ticks: Ticks) -> None:
    session = new_session(api)
    cursor = session["cursor_utc_ms"]
    _, bid, ask = last_before(ticks, cursor)
    limit = ask - 8
    submit(api, session, order("BUY", limit - 3000, limit + 3000, limit=limit, lots="0.10"))
    hit_ts, _, hit_ask = first_from(ticks, cursor, lambda b, a: a <= limit)
    # One minute before the hit the order is still waiting.
    minutes_before = (hit_ts - cursor) // 60_000
    while minutes_before:
        count = int(min(minutes_before, 500))
        body = step(api, session, unit="1m", count=count)
        minutes_before -= count
        assert body["trading"]["orders"][0]["state"] == "PENDING"
        assert body["trading"]["trades"] == []
    body = step(api, session, unit="1m")
    (trade,) = body["trading"]["trades"]
    assert (trade["entry_ts_ms"], trade["entry_price"]) == (hit_ts, px(hit_ask))
    assert hit_ask <= limit


def test_cancelling_and_closing(api: TestClient, ticks: Ticks) -> None:
    session = new_session(api)
    _, bid, ask = last_before(ticks, session["cursor_utc_ms"])
    submit(api, session, order("BUY", ask - 6000, ask + 6000, lots="0.05"))
    view = submit(api, session, order("BUY", ask - 9000, ask + 3000, limit=ask - 3000, lots="0.05"))
    resting = next(o for o in view["orders"] if o["type"] == "LIMIT")
    step(api, session, unit="1m", count=3)

    view = ok(api, session, f"orders/{resting['id']}/cancel")
    cancelled = next(o for o in view["orders"] if o["id"] == resting["id"])
    assert (cancelled["state"], cancelled["reason"]) == ("CANCELLED", "CANCELLED_BY_USER")
    assert command(api, session, f"orders/{resting['id']}/cancel").json()["code"] == (
        "ORDER_NOT_PENDING"
    )

    cursor = session["cursor_utc_ms"]
    view = ok(api, session, "trades/1/close")
    (trade,) = view["trades"]
    assert (trade["state"], trade["close_requested"]) == ("OPEN", True)  # not closed yet
    body = step(api, session, unit="1m")
    close_ts, close_bid, _ = first_from(ticks, cursor)
    (trade,) = body["trading"]["trades"]
    assert (trade["state"], trade["exit_reason"]) == ("CLOSED", "MANUAL")
    assert (trade["exit_ts_ms"], trade["exit_price"]) == (close_ts, px(close_bid))
    assert command(api, session, "trades/1/close").json()["code"] == "TRADE_NOT_OPEN"
    assert command(api, session, "trades/99/close").status_code == 422


# -------------------------------------------------------- step size (T03 + T04)


def scripted_run(api: TestClient, ticks: Ticks, unit: str, count: int, rounds: int) -> Any:
    """The same orders at the same clock times, with a different step size in between."""
    session = new_session(api)
    for round_index in range(rounds):
        _, bid, ask = last_before(ticks, session["cursor_utc_ms"])
        side = "BUY" if round_index % 2 == 0 else "SELL"
        sign = 1 if side == "BUY" else -1
        entry = ask if side == "BUY" else bid
        submit(api, session, order(side, entry - sign * 60, entry + sign * 90))
        resting = entry - sign * 30
        submit(
            api,
            session,
            order(side, resting - sign * 80, resting + sign * 120, limit=resting, lots="0.20"),
        )
        step(api, session, unit=unit, count=count)
    view = trading(api, session)
    with create_engine(_database_url(api)).connect() as connection:
        samples = connection.execute(
            text(
                "select ts_utc_ms, balance_units, equity_units from equity_samples "
                "where session_id = :s order by id"
            ),
            {"s": session["id"]},
        ).fetchall()
    return view, [tuple(row) for row in samples], session["cursor_utc_ms"]


def _database_url(api: TestClient) -> str:
    return str(api.app.state.session_factory.kw["bind"].url.render_as_string(hide_password=False))  # type: ignore[attr-defined]


def test_results_do_not_depend_on_the_step_size(api: TestClient, ticks: Ticks) -> None:
    by_minute = scripted_run(api, ticks, "1m", 240, rounds=4)
    by_hour = scripted_run(api, ticks, "1H", 4, rounds=4)
    by_block = scripted_run(api, ticks, "4H", 1, rounds=4)
    assert by_minute[2] == by_hour[2] == by_block[2]
    assert by_minute[0] == by_hour[0] == by_block[0]
    assert by_minute[1] == by_hour[1] == by_block[1]
    trades = by_minute[0]["trades"]
    assert len([t for t in trades if t["state"] == "CLOSED"]) >= 4  # the scenario is not empty
    assert by_minute[1], "equity was sampled while positions were open"


def test_single_minute_steps_give_the_same_account_as_one_long_step(
    api: TestClient, ticks: Ticks
) -> None:
    def run(steps: list[tuple[str, int]]) -> dict[str, Any]:
        session = new_session(api)
        _, bid, ask = last_before(ticks, session["cursor_utc_ms"])
        submit(api, session, order("BUY", ask - 70, ask + 70))
        submit(api, session, order("SELL", bid + 70, bid - 70))
        for unit, count in steps:
            step(api, session, unit=unit, count=count)
        return trading(api, session)

    one_by_one = run([("1m", 1)] * 90)
    at_once = run([("30m", 3)])
    assert one_by_one == at_once
    assert one_by_one["account"]["max_equity_drawdown"] != "0.00"


# ------------------------------------------------------------------ idempotency


def test_resending_an_order_does_not_place_it_twice(api: TestClient, ticks: Ticks) -> None:
    session = new_session(api)
    _, _, ask = last_before(ticks, START_MS)
    payload = {
        "command_id": str(uuid.uuid4()),
        "expected_revision": 0,
        "order": order("BUY", ask - 300, ask + 600),
    }
    first = api.post(f"/api/v1/sessions/{session['id']}/orders", json=payload)
    again = api.post(f"/api/v1/sessions/{session['id']}/orders", json=payload)
    assert first.status_code == again.status_code == 201
    assert (first.json()["replayed"], again.json()["replayed"]) == (False, True)
    assert len(again.json()["trading"]["orders"]) == 1
    assert again.json()["session"]["revision"] == 1
    # The same id with different content is refused.
    changed = {**payload, "order": order("BUY", ask - 400, ask + 600)}
    conflict = api.post(f"/api/v1/sessions/{session['id']}/orders", json=changed)
    assert (conflict.status_code, conflict.json()["code"]) == (409, "COMMAND_ID_REUSED")


def test_a_stale_view_cannot_place_an_order(api: TestClient, ticks: Ticks) -> None:
    session = new_session(api)
    stale = dict(session)
    step(api, session, unit="1m")
    _, _, ask = last_before(ticks, START_MS)
    response = command(api, stale, "orders", {"order": order("BUY", ask - 300, ask + 600)})
    assert (response.status_code, response.json()["code"]) == (409, "REVISION_CONFLICT")
    assert trading(api, session)["orders"] == []


def test_two_orders_racing_from_the_same_view_place_exactly_one(
    api: TestClient, ticks: Ticks
) -> None:
    session = new_session(api)
    _, _, ask = last_before(ticks, START_MS)

    def place(_: int) -> int:
        return int(
            command(
                api, session, "orders", {"order": order("BUY", ask - 300, ask + 600)}
            ).status_code
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(pool.map(place, range(2)))
    assert codes == [201, 409]
    assert len(trading(api, session)["orders"]) == 1


def test_state_survives_a_restart(market_root: Path, tmp_path: Path, ticks: Ticks) -> None:
    api = make_client(market_root, tmp_path)
    session = new_session(api)
    _, _, ask = last_before(ticks, START_MS)
    submit(api, session, order("BUY", ask - 5000, ask + 5000, lots="0.05"))
    step(api, session, unit="5m")
    before = trading(api, session)
    api.close()

    restarted = make_client(market_root, tmp_path)
    assert trading(restarted, session) == before
    body = step(restarted, session, unit="5m")
    assert body["trading"]["trades"][0]["state"] == "OPEN"


# ---------------------------------------------------------------- weekend, end


def weekend(ticks: Ticks) -> tuple[int, int]:
    """Index-free view of the weekend: (last tick on Friday, first tick on Monday)."""
    ts = ticks[0]
    gap = int(np.flatnonzero(np.diff(ts) > 24 * 3_600_000)[0])
    return int(ts[gap]), int(ts[gap + 1])


def step_past(api: TestClient, session: dict[str, Any], ms: int) -> None:
    while session["cursor_utc_ms"] <= ms:
        step(api, session, unit="1H")


def test_an_order_placed_before_the_weekend_fills_at_the_first_tick_after_it(
    api: TestClient, ticks: Ticks
) -> None:
    session = new_session(api)
    friday_last, monday_first = weekend(ticks)
    step_past(api, session, friday_last)
    # The clock is now past Friday's last tick and before Monday's first.
    assert friday_last < session["cursor_utc_ms"] <= monday_first
    view = trading(api, session)
    assert view["quote"]["ts_utc_ms"] == friday_last
    ask = pts(view["quote"]["ask"])
    submit(api, session, order("BUY", ask - 9000, ask + 9000, lots="0.01"))
    body = step(api, session, unit="1m")
    (trade,) = body["trading"]["trades"]
    _, _, monday_ask = first_from(ticks, monday_first)
    assert (trade["entry_ts_ms"], trade["entry_price"]) == (monday_first, px(monday_ask))


def test_the_end_of_the_period_closes_nothing(api: TestClient, ticks: Ticks) -> None:
    session = new_session(api)
    _, bid, ask = last_before(ticks, START_MS)
    submit(api, session, order("BUY", ask - 30_000, ask + 30_000, lots="0.01"))  # stays open
    submit(api, session, order("BUY", ask - 45_000, ask - 9000, limit=ask - 20_000, lots="0.01"))
    while session["state"] != "COMPLETED":
        body = step(api, session, unit="1D", count=10)
    view = body["trading"]
    assert session["cursor_utc_ms"] == END_EXCLUSIVE_MS
    (trade,) = view["trades"]
    last_ts, last_bid, _ = last_before(ticks, END_EXCLUSIVE_MS)
    assert trade["state"] == "OPEN_AT_BACKTEST_END"
    assert (trade["exit_price"], trade["exit_ts_ms"], trade["pnl"]) == (None, None, None)
    assert trade["end_price"] == px(last_bid)
    assert (
        Decimal(trade["end_unrealized_pnl"]) == Decimal(last_bid - pts(trade["entry_price"])) / 100
    )
    states = {o["type"]: (o["state"], o["reason"]) for o in view["orders"]}
    assert states == {
        "MARKET": ("FILLED", None),
        "LIMIT": ("EXPIRED_AT_END", "NO_FILL_BEFORE_END"),
    }
    assert view["account"]["balance"] == "10000.00"  # nothing was realised
    assert view["account"]["used_margin"] == "0.00"  # the session is over
    # Equity still carries the trade that was left open, here and after a reload.
    expected_equity = Decimal("10000.00") + Decimal(trade["end_unrealized_pnl"])
    assert Decimal(view["account"]["equity"]) == expected_equity
    assert Decimal(trading(api, session)["account"]["equity"]) == expected_equity
    # Nothing more can be placed, closed or cancelled.
    for path, extra in (
        ("orders", {"order": order("BUY", ask - 300, ask + 600)}),
        ("trades/1/close", None),
        ("orders/2/cancel", None),
    ):
        response = command(api, session, path, extra)
        assert (response.status_code, response.json()["code"]) == (409, "SESSION_COMPLETED")


def test_an_order_with_no_tick_before_the_end_expires(api: TestClient, ticks: Ticks) -> None:
    # The period ends on Saturday (Taipei), while the market is closed.
    session = new_session(api, end_date="2025-03-08")
    friday_last, monday_first = weekend(ticks)
    step_past(api, session, friday_last)
    end = session["config"]["end_exclusive_utc_ms"]
    assert friday_last < session["cursor_utc_ms"] < end < monday_first
    ask = pts(trading(api, session)["quote"]["ask"])
    submit(api, session, order("BUY", ask - 300, ask + 600))
    while session["state"] != "COMPLETED":
        body = step(api, session, unit="1H", count=24)
    (expired,) = body["trading"]["orders"]
    assert (expired["state"], expired["reason"]) == ("EXPIRED_AT_END", "NO_FILL_BEFORE_END")
    assert expired["resolved_at_ms"] == end
    assert body["trading"]["trades"] == []  # Monday's price was never used
    assert body["trading"]["account"]["balance"] == "10000.00"


# ------------------------------------------------------------------------ gold


def test_xauusd_uses_its_own_contract(api: TestClient, market_root: Path) -> None:
    session = new_session(api, symbol="XAUUSD", dataset_id=XAUUSD)
    quote = trading(api, session)["quote"]
    ask = Decimal(quote["ask"])
    response = api.post(
        f"/api/v1/sessions/{session['id']}/orders/preview",
        json={
            "side": "BUY",
            "type": "MARKET",
            "sl_price": str(ask - 5),
            "tp_price": str(ask + 10),
        },
    )
    preview = response.json()["preview"]
    # 5.000 of price = 500 pips; 300 USD / (5 × 100 oz) = 0.60 lot (spec 04 §2).
    assert (preview["stop_pips"], preview["lots"]) == ("500.0", "0.60")
    assert Decimal(preview["planned_risk"]) == Decimal("300")
    assert Decimal(preview["margin"]) == (ask * 100 * Decimal("0.6") / 100).quantize(
        Decimal("0.001"), rounding="ROUND_UP"
    )
