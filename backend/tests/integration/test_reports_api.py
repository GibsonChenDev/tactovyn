"""T08/T09/T12: the report and the risk-reward study, checked against the raw ticks and the
stored trades by an independent tick-by-tick calculation."""

from __future__ import annotations

import csv
import io
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from tests.integration.support import END_EXCLUSIVE_MS, EURUSD, START_MS, XAUUSD
from tests.integration.test_auto_api import FAST, STRUCTURE, auto_session, intents, queue, run
from tests.integration.test_auto_api import signals as all_signals
from tests.integration.test_replay_api import new_session, step
from tests.integration.test_trading_api import order, pts, submit, trading

TickArrays = tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]
TARGETS = [Fraction(i, 2) for i in range(1, 21)]


@pytest.fixture(scope="module")
def ticks(market_root: Path) -> TickArrays:
    table = pq.read_table(market_root / EURUSD / "ticks").sort_by(
        [("ts_utc_ms", "ascending"), ("seq", "ascending")]
    )
    return (
        table.column("ts_utc_ms").to_numpy(),
        table.column("seq").to_numpy(),
        table.column("bid").to_numpy().astype(np.int64),
        table.column("ask").to_numpy().astype(np.int64),
    )


def get(api: TestClient, session: dict[str, Any], path: str, **params: Any) -> Any:
    response = api.get(f"/api/v1/sessions/{session['id']}/{path}", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def two(value: Fraction | None) -> str | None:
    if value is None:
        return None
    return str((Decimal(value.numerator) / Decimal(value.denominator)).quantize(Decimal("0.01")))


def brute_force(
    ticks: TickArrays, side: str, entry: int, stop: int, entry_ts: int, until: int
) -> dict[str, Any]:
    """Walk the ticks one by one, the slow and obvious way."""
    ts, _, bid, ask = ticks
    sign = 1 if side == "BUY" else -1
    risk = (entry - stop) * sign
    prices = bid if side == "BUY" else ask
    start = int(np.searchsorted(ts, entry_ts, side="left"))
    end = int(np.searchsorted(ts, until, side="left"))
    best_before: Fraction | None = None
    best_all: Fraction | None = None
    stopped_ts = None
    outcome = {target: "UNRESOLVED" for target in TARGETS}
    for i in range(start, end):
        r = Fraction((int(prices[i]) - entry) * sign, risk)
        best_all = r if best_all is None else max(best_all, r)
        if stopped_ts is not None:
            continue
        best_before = r if best_before is None else max(best_before, r)
        for target in TARGETS:
            if outcome[target] == "UNRESOLVED" and r >= target:
                outcome[target] = "HIT"
        if r <= -1:
            stopped_ts = int(ts[i])
            for target in TARGETS:
                if outcome[target] == "UNRESOLVED":
                    outcome[target] = "STOPPED"
    return {
        "max_r_before_stop": two(best_before),
        "max_r_until_end": two(best_all),
        "stopped_ts_ms": stopped_ts,
        "outcome": outcome,
    }


def check_study(study: dict[str, Any], ticks: TickArrays, until: int) -> None:
    counts = {target: {"HIT": 0, "STOPPED": 0, "UNRESOLVED": 0} for target in TARGETS}
    for sample in study["samples"]:
        expected = brute_force(
            ticks,
            sample["side"],
            pts(sample["entry_price"]),
            pts(sample["sl_price"]),
            sample["entry_ts_ms"],
            until,
        )
        for name in ("max_r_before_stop", "max_r_until_end", "stopped_ts_ms"):
            assert sample[name] == expected[name], (sample["key"], name)
        assert sample["status"] == ("STOPPED" if expected["stopped_ts_ms"] else "OPEN")
        for name in ("max_r_before_stop_ts_ms", "max_r_until_end_ts_ms"):
            assert sample["entry_ts_ms"] <= sample[name] < until
        for target in TARGETS:
            counts[target][expected["outcome"][target]] += 1
    n = study["valid"]
    assert n == len(study["samples"])
    assert study["total"] == n + study["excluded_count"] == n + len(study["excluded"])
    assert [Fraction(row["target"]) for row in study["targets"]] == TARGETS
    previous = n
    for row, target in zip(study["targets"], TARGETS, strict=True):
        assert (row["hit"], row["stopped"], row["unresolved"]) == (
            counts[target]["HIT"],
            counts[target]["STOPPED"],
            counts[target]["UNRESOLVED"],
        )
        assert row["hit"] + row["stopped"] + row["unresolved"] == n
        assert row["hit"] <= previous  # a farther target is never hit more often
        previous = row["hit"]
        assert row["resolved"] == row["hit"] + row["stopped"]
        if n:
            rates = [row["hit_rate_pct"], row["stop_rate_pct"], row["unresolved_rate_pct"]]
            assert abs(sum(Decimal(rate) for rate in rates) - 100) <= Decimal("0.1")
        else:
            assert row["hit_rate_pct"] is None and row["mean_alternative_r"] is None
    threshold = Decimal(study["threshold_pct"])
    meeting = [
        row["target"]
        for row in study["targets"]
        if n and Fraction(row["hit"], n) * 100 >= Fraction(threshold)
    ]
    assert study["largest_target_meeting_threshold"] == (meeting[-1] if meeting else None)


@pytest.fixture
def completed(api: TestClient) -> dict[str, Any]:
    session = auto_session(api)
    run(api, session)
    return session


def test_performance_matches_the_trades_added_up_by_hand(
    api: TestClient, completed: dict[str, Any]
) -> None:
    report = get(api, completed, "report")
    book = trading(api, completed)
    assert report["provisional"] is False
    assert report["as_of_utc_ms"] == END_EXCLUSIVE_MS
    assert len(report["trades"]) == len(book["trades"]) >= 2

    closed = [t for t in book["trades"] if t["state"] == "CLOSED"]
    closed.sort(key=lambda t: (t["exit_ts_ms"], t["id"]))
    pnl = [Decimal(t["pnl"]) for t in closed]
    p = report["performance"]
    assert p["closed"] == len(closed)
    assert p["open_at_end"] == len(book["trades"]) - len(closed)
    assert Decimal(p["net_pnl"]) == sum(pnl)
    assert Decimal(p["return_pct"]) == (sum(pnl) / 100).quantize(Decimal("0.01"))  # of 10,000
    assert (p["wins"], p["losses"], p["flat"]) == (
        sum(x > 0 for x in pnl),
        sum(x < 0 for x in pnl),
        sum(x == 0 for x in pnl),
    )
    assert (p["exits_sl"], p["exits_tp"]) == (
        sum(t["exit_reason"] == "SL" for t in closed),
        sum(t["exit_reason"] == "TP" for t in closed),
    )
    run_sl = best_sl = run_loss = best_loss = 0
    for t, x in zip(closed, pnl, strict=True):
        run_sl = run_sl + 1 if t["exit_reason"] == "SL" else 0
        run_loss = run_loss + 1 if x < 0 else 0
        best_sl, best_loss = max(best_sl, run_sl), max(best_loss, run_loss)
    assert (p["max_consecutive_sl"], p["max_consecutive_losses"]) == (best_sl, best_loss)
    gains, losses = sum(x for x in pnl if x > 0), -sum(x for x in pnl if x < 0)
    if losses:
        assert Decimal(p["profit_factor"]) == (gains / losses).quantize(Decimal("0.01"))
    else:
        assert (p["profit_factor"], p["profit_factor_na"]) == (None, "NO_LOSSES")

    account = report["account"]
    assert account["initial_balance"] == "10000.00"
    assert Decimal(account["balance"]) == 10000 + sum(pnl) == Decimal(book["account"]["balance"])
    unrealised = sum(Decimal(t["end_unrealized_pnl"] or 0) for t in book["trades"])
    assert Decimal(account["unrealized"]) == unrealised
    assert Decimal(account["equity"]) == Decimal(account["balance"]) + unrealised
    assert account["equity"] == book["account"]["equity"]  # the workspace shows the same
    for name in ("max_equity_drawdown", "max_balance_drawdown", "max_equity_drawdown_pct"):
        assert account[name] == book["account"][name]

    counts = report["counts"]
    placed = intents(api, completed)
    assert counts["signals_total"] == len(all_signals(api, completed)) == len(placed)
    assert counts["signals_ordered"] == sum(i["outcome"] == "ORDER" for i in placed)
    assert counts["signals_filled"] == len(book["trades"])
    assert counts["orders_total"] == len(book["orders"])

    by_id = {t["id"]: t for t in book["trades"]}
    for row in report["trades"]:
        same = by_id[row["id"]]
        for name in ("side", "lots", "entry_price", "exit_price", "pnl", "pips", "r_multiple"):
            assert row[name] == same[name]
        assert row["source"] == "AUTO" and row["signal_id"] and row["setup_id"]
        # Measured on the exit side, so both include the entry spread: a long that never
        # recovered the spread has a negative best move.
        assert Decimal(row["mfe_pips"]) >= -Decimal(row["mae_pips"])
        if row["pips"] is not None:
            assert -Decimal(row["mae_pips"]) <= Decimal(row["pips"]) <= Decimal(row["mfe_pips"])


def test_the_curve_keeps_the_real_extremes(api: TestClient, completed: dict[str, Any]) -> None:
    report = get(api, completed, "report")
    curve = report["equity_curve"]
    assert curve[0] == {"t": START_MS, "balance": "10000.00", "equity": "10000.00"}
    assert [p["t"] for p in curve] == sorted(p["t"] for p in curve)
    # The largest drop from a running peak on the drawn curve is the engine's tick-level
    # figure, or less (the engine sees every tick; the curve is sampled each minute).
    peak, worst = Decimal(0), Decimal(0)
    for point in curve:
        peak = max(peak, Decimal(point["equity"]))
        worst = max(worst, peak - Decimal(point["equity"]))
    assert 0 < worst <= Decimal(report["account"]["max_equity_drawdown"])
    # Every completed trade's close is on the curve, at its new balance, so the flat
    # stretch until the next trade is drawn flat.
    points = {p["t"]: p for p in curve}
    balance = Decimal("10000.00")
    closed = [t for t in report["trades"] if t["state"] == "CLOSED"]
    for trade in sorted(closed, key=lambda t: (t["exit_ts_ms"], t["id"])):
        balance += Decimal(trade["pnl"])
        assert trade["exit_ts_ms"] in points
    assert Decimal(curve[-1]["balance"]) == balance or report["performance"]["open_at_end"]


def test_trade_cohort_matches_a_tick_by_tick_walk(
    api: TestClient, completed: dict[str, Any], ticks: TickArrays
) -> None:
    study = get(api, completed, "rr", cohort="TRADES")
    book = trading(api, completed)
    assert study["valid"] + study["excluded_count"] == len(book["trades"])
    assert study["valid"] >= 2
    check_study(study, ticks, END_EXCLUSIVE_MS)
    by_id = {t["id"]: t for t in book["trades"]}
    for sample in study["samples"]:
        trade = by_id[sample["trade_id"]]
        assert (sample["entry_price"], sample["sl_price"]) == (
            trade["entry_price"],
            trade["sl_price"],
        )
        assert sample["realized_r"] == trade["r_multiple"]  # None while not completed
        # A trade that is still open at the end is a sample all the same.
    assert {t["id"] for t in book["trades"] if t["state"] == "OPEN_AT_BACKTEST_END"} <= {
        s["trade_id"] for s in study["samples"]
    }


def test_signal_cohort_needs_no_money(
    api: TestClient, completed: dict[str, Any], ticks: TickArrays
) -> None:
    study = get(api, completed, "rr", cohort="SIGNALS")
    found = all_signals(api, completed)
    assert study["total"] == len(found)
    check_study(study, ticks, END_EXCLUSIVE_MS)
    ts, _, bid, ask = ticks
    for sample in study["samples"]:
        signal = next(s for s in found if s["id"] == sample["signal_id"])
        i = int(np.searchsorted(ts, signal["detected_at_utc_ms"], side="left"))
        assert sample["entry_ts_ms"] == ts[i]
        entry = int(ask[i]) if sample["side"] == "BUY" else int(bid[i])
        sign = 1 if sample["side"] == "BUY" else -1
        assert pts(sample["entry_price"]) == entry
        assert pts(sample["sl_price"]) == entry - sign * 80  # 8 pips from the fill
    # Signals whose order filled are the same entries as the account's trades.
    trades = get(api, completed, "rr", cohort="TRADES")
    by_signal = {s["signal_id"]: s for s in study["samples"]}
    for sample in trades["samples"]:
        twin = by_signal[sample["signal_id"]]
        for name in ("entry_price", "sl_price", "entry_ts_ms", "max_r_before_stop", "realized_r"):
            assert twin[name] == sample[name]

    # The same setup on an account that cannot afford a single order: no trades at all,
    # yet every signal is still studied, with identical results.
    poor = auto_session(api, account={"initial_balance": "20"})
    run(api, poor)
    assert trading(api, poor)["trades"] == []
    poor_study = get(api, poor, "rr", cohort="SIGNALS")
    assert poor_study["valid"] == study["valid"] > 0
    assert poor_study["targets"] == study["targets"]
    for a, b in zip(poor_study["samples"], study["samples"], strict=True):
        assert a["realized_r"] is None  # no account trade, so no actual R
        assert {**a, "realized_r": None, "trade_id": None} == {
            **b,
            "realized_r": None,
            "trade_id": None,
        }
    empty = get(api, poor, "rr", cohort="TRADES")
    assert (empty["total"], empty["valid"], empty["largest_target_meeting_threshold"]) == (
        0,
        0,
        None,
    )
    assert all(row["hit_rate_pct"] is None for row in empty["targets"])
    report = get(api, poor, "report")["performance"]
    assert (report["closed"], report["win_rate_pct"], report["profit_factor_na"]) == (
        0,
        None,
        "NO_TRADES",
    )


def test_structure_stops_and_exclusions(api: TestClient, ticks: TickArrays) -> None:
    session = auto_session(api, STRUCTURE)
    run(api, session)
    for cohort in ("SIGNALS", "TRADES"):
        study = get(api, session, "rr", cohort=cohort)
        check_study(study, ticks, END_EXCLUSIVE_MS)
        assert study["valid"] >= 2
        assert sum(study["excluded_reasons"].values()) == study["excluded_count"]
        for item in study["excluded"]:
            assert item["reason"] in {"NO_VALID_SL", "NO_FILL_TICK", "INVALID_INITIAL_RISK"}
    book = trading(api, session)
    invalid = {t["id"] for t in book["trades"] if t["initial_risk"] is None}
    trades = get(api, session, "rr", cohort="TRADES")
    assert {e["trade_id"] for e in trades["excluded"]} == invalid


def test_threshold_and_grid_can_be_changed(api: TestClient, completed: dict[str, Any]) -> None:
    base = get(api, completed, "rr", cohort="SIGNALS")
    custom = get(
        api, completed, "rr", cohort="SIGNALS", low="1", high="3", step="1", threshold="0.1"
    )
    assert [row["target"] for row in custom["targets"]] == ["1.00", "2.00", "3.00"]
    by_target = {row["target"]: row for row in base["targets"]}
    for row in custom["targets"]:
        assert row == by_target[row["target"]]
    hit = [row["target"] for row in custom["targets"] if row["hit"]]
    assert custom["largest_target_meeting_threshold"] == (hit[-1] if hit else None)
    for bad in (
        {"low": "0.01", "high": "10", "step": "0.01"},  # a thousand levels
        {"low": "2", "high": "1", "step": "0.5"},
        {"threshold": "0"},
        {"cohort": "EVERYONE"},
    ):
        response = api.get(f"/api/v1/sessions/{completed['id']}/rr", params=bad)
        assert response.status_code == 422, bad


def test_an_unfinished_automatic_backtest_has_no_report(api: TestClient) -> None:
    session = auto_session(api)
    for path in ("report", "rr", "report/trades.csv", "rr.csv"):
        response = api.get(f"/api/v1/sessions/{session['id']}/{path}")
        assert response.status_code == 409, path
        assert response.json()["code"] == "REPORT_NOT_READY"
    queue(api, session)
    assert api.get(f"/api/v1/sessions/{session['id']}/report").status_code == 409
    results = api.get("/api/v1/session-results").json()
    assert session["id"] not in {r["session_id"] for r in results}


def manual_with_trades(api: TestClient, ticks: TickArrays) -> dict[str, Any]:
    """A manual backtest stopped half way, with one long and one short placed by hand."""
    ts, _, bid, ask = ticks
    session = new_session(api, **FAST)
    step(api, session, unit="1H", count=2)
    for side in ("BUY", "SELL"):
        i = int(np.searchsorted(ts, session["cursor_utc_ms"], side="left"))
        sign = 1 if side == "BUY" else -1
        entry = int(ask[i]) if side == "BUY" else int(bid[i])
        submit(api, session, order(side, entry - sign * 60, entry + sign * 90))
        step(api, session, unit="1H", count=6)
    return session


def test_a_manual_backtest_in_progress_sees_nothing_after_its_clock(
    api: TestClient, ticks: TickArrays
) -> None:
    session = manual_with_trades(api, ticks)
    cursor = session["cursor_utc_ms"]
    assert START_MS < cursor < END_EXCLUSIVE_MS
    report = get(api, session, "report")
    assert (report["provisional"], report["as_of_utc_ms"]) == (True, cursor)
    assert len(report["trades"]) == 2
    assert all(point["t"] < cursor for point in report["equity_curve"])

    for cohort in ("TRADES", "SIGNALS"):
        study = get(api, session, "rr", cohort=cohort)
        assert (study["provisional"], study["observed_until_utc_ms"]) == (True, cursor)
        check_study(study, ticks, cursor)  # brute force stops at the clock, like the study
    known = {s["id"] for s in all_signals(api, session)}
    signals = get(api, session, "rr", cohort="SIGNALS")
    assert {s["signal_id"] for s in signals["samples"] + signals["excluded"]} <= known
    assert all(s["entry_ts_ms"] < cursor for s in signals["samples"])

    # Later the same samples have been observed for longer; nothing earlier changes.
    before = {s["key"]: s for s in get(api, session, "rr", cohort="TRADES")["samples"]}
    while session["state"] != "COMPLETED":
        step(api, session, unit="1D", count=1)
    after = get(api, session, "rr", cohort="TRADES")
    assert after["provisional"] is False
    check_study(after, ticks, END_EXCLUSIVE_MS)
    for sample in after["samples"]:
        earlier = before[sample["key"]]
        assert Decimal(sample["max_r_until_end"]) >= Decimal(earlier["max_r_until_end"])
        if earlier["stopped_ts_ms"] is not None:
            assert sample["stopped_ts_ms"] == earlier["stopped_ts_ms"]
            assert sample["max_r_before_stop"] == earlier["max_r_before_stop"]


def test_manual_and_automatic_results_stand_side_by_side(
    api: TestClient, completed: dict[str, Any], ticks: TickArrays
) -> None:
    manual = manual_with_trades(api, ticks)
    assert get(api, completed, "report")["comparable"] == []  # the manual one is not finished
    while manual["state"] != "COMPLETED":
        step(api, manual, unit="1D", count=1)
    other_period = new_session(api, end_date="2025-03-09", **FAST)
    while other_period["state"] != "COMPLETED":
        step(api, other_period, unit="1D", count=1)

    listed = get(api, completed, "report")["comparable"]
    assert [(c["id"], c["mode"]) for c in listed] == [(manual["id"], "MANUAL")]
    mine = get(api, manual, "report")
    assert listed[0]["net_pnl"] == mine["performance"]["net_pnl"]
    assert listed[0]["closed"] == mine["performance"]["closed"]
    assert [(c["id"], c["mode"]) for c in mine["comparable"]] == [(completed["id"], "AUTO")]

    results = {r["session_id"]: r for r in api.get("/api/v1/session-results").json()}
    for session in (completed, manual):
        p = get(api, session, "report")["performance"]
        row = results[session["id"]]
        assert (row["closed"], row["net_pnl"], row["return_pct"]) == (
            p["closed"],
            p["net_pnl"],
            p["return_pct"],
        )


def test_gold_results_use_gold_money_units(api: TestClient) -> None:
    gold = auto_session(
        api,
        {"sl_mode": "FIXED_PIPS", "sl_pips": "300", "tp_rr": "2"},
        symbol="XAUUSD",
        dataset_id=XAUUSD,
    )
    run(api, gold)
    p = get(api, gold, "report")["performance"]
    assert p["closed"] >= 1 and Decimal(p["net_pnl"]) != 0
    row = next(
        r for r in api.get("/api/v1/session-results").json() if r["session_id"] == gold["id"]
    )
    assert (row["closed"], row["net_pnl"], row["return_pct"]) == (
        p["closed"],
        p["net_pnl"],
        p["return_pct"],
    )


def test_a_note_changes_no_fact(api: TestClient, completed: dict[str, Any]) -> None:
    before = get(api, completed, "report")
    trade = before["trades"][0]
    url = f"/api/v1/sessions/{completed['id']}/trades/{trade['id']}/note"
    response = api.put(url, json={"note": "  追高了，下次等回測  "})
    assert response.status_code == 200, response.text
    assert response.json() == {"id": trade["id"], "note": "追高了，下次等回測"}
    after = get(api, completed, "report")
    assert after["trades"][0] == {**trade, "note": "追高了，下次等回測"}
    assert after["performance"] == before["performance"]
    assert after["session"]["revision"] == before["session"]["revision"]
    assert api.put(url, json={"note": ""}).json()["note"] is None
    assert api.put(url, json={"note": "x" * 501}).status_code == 422
    missing = f"/api/v1/sessions/{completed['id']}/trades/9999/note"
    assert api.put(missing, json={"note": "?"}).status_code == 404


def read_csv(response: Any) -> tuple[dict[str, str], list[dict[str, str]]]:
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    assert response.content.startswith(b"\xef\xbb\xbf")  # Excel needs the mark for UTF-8
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    blanks = [i for i, row in enumerate(rows) if not row]
    metadata = {row[0]: row[1] for row in rows[: blanks[0]]}
    header_at = blanks[-1] + 1
    header = rows[header_at]
    return metadata, [dict(zip(header, row, strict=True)) for row in rows[header_at + 1 :]]


def test_trades_csv_says_what_the_screen_says(api: TestClient, completed: dict[str, Any]) -> None:
    api.put(f"/api/v1/sessions/{completed['id']}/trades/1/note", json={"note": '逗號, 與 "引號"'})
    report = get(api, completed, "report")
    metadata, rows = read_csv(api.get(f"/api/v1/sessions/{completed['id']}/report/trades.csv"))
    config = completed["config"]
    assert metadata["回測 ID"] == completed["id"]
    assert metadata["商品"] == "EURUSD"
    assert metadata["資料集"] == EURUSD
    assert metadata["設定雜湊"] == completed["config_hash"]
    assert metadata["報表版本"] == report["report_version"]
    assert metadata["期間（含首尾）"] == f"{config['start_date']} ~ {config['end_date']}"
    assert metadata["顯示時區"] == "Asia/Taipei"
    assert metadata["已實現損益"] == report["performance"]["net_pnl"]
    assert metadata["已完成交易"] == str(report["performance"]["closed"])
    assert "0.1.0" in metadata["策略"] and "PROVISIONAL" in metadata["策略"]
    assert len(rows) == len(report["trades"])
    for row, trade in zip(rows, report["trades"], strict=True):
        assert row["編號"] == str(trade["id"])
        assert row["進場價"] == trade["entry_price"]
        assert row["出場價"] == (trade["exit_price"] or "")
        assert row["損益"] == (trade["pnl"] or "")
        assert row["R"] == (trade["r_multiple"] or "")
        assert row["訊號 ID"] == trade["signal_id"]
        assert row["備註"] == (trade["note"] or "")
    assert rows[0]["備註"] == '逗號, 與 "引號"'
    # 2025-03-07 is in winter time nowhere that matters: Taipei is UTC+8 all year.
    first = report["trades"][0]
    assert rows[0]["進場時間 UTC"].endswith("Z")
    hour_utc = int(rows[0]["進場時間 UTC"][11:13])
    assert int(rows[0]["進場時間"][11:13]) == (hour_utc + 8) % 24
    assert first["entry_ts_ms"] % 1000 == int(rows[0]["進場時間 UTC"][20:23])


def test_rr_csv_says_what_the_screen_says(api: TestClient, completed: dict[str, Any]) -> None:
    params = {"cohort": "SIGNALS", "low": "1", "high": "3", "step": "1", "threshold": "40"}
    study = get(api, completed, "rr", **params)
    response = api.get(f"/api/v1/sessions/{completed['id']}/rr.csv", params=params)
    metadata, rows = read_csv(response)
    assert metadata["母體"].startswith("策略訊號")
    assert metadata["RR 級距"] == "1.00R ~ 3.00R，每 1.00R"
    assert metadata["目標觸及率門檻 %"] == "40.0"
    assert metadata["有效樣本"] == str(study["valid"])
    assert metadata["達門檻的最大 RR"] == (study["largest_target_meeting_threshold"] or "N/A")
    assert len(rows) == study["valid"] + study["excluded_count"]
    text = response.content.decode("utf-8-sig")
    for row in study["targets"]:
        line = f"{row['target']}R,{row['hit']},{row['stopped']},{row['unresolved']},"
        assert line in text
    for row, sample in zip(rows, study["samples"], strict=False):
        assert row["樣本"] == sample["key"]
        assert row["停損前最大 R"] == sample["max_r_before_stop"]
        assert row["期末前最大 R"] == sample["max_r_until_end"]
        assert row["實際 R"] == (sample["realized_r"] or "")
        assert {row["1.00R"], row["2.00R"], row["3.00R"]} <= {"達標", "停損", "未完成"}
        assert (row["1.00R 時間 UTC"] != "") == (row["1.00R"] == "達標")
    hits = sum(row["1.00R"] == "達標" for row in rows)
    assert hits == study["targets"][0]["hit"]
