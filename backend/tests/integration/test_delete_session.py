"""Deleting a backtest removes it and everything recorded for it, and nothing else."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.infrastructure.db import models

from .test_auto_api import auto_session, queue, run, worker

#: Every table that holds rows of a backtest.
CHILD_TABLES = (
    models.SessionDrawings,
    models.SessionEvent,
    models.SessionAccount,
    models.OrderRow,
    models.TradeRow,
    models.EquitySampleRow,
    models.StrategyStateRow,
    models.StrategyEventRow,
    models.AutoJob,
    models.SignalIntent,
    models.CloudUpload,
)


def rows_of(api: TestClient, session_id: str) -> dict[str, int]:
    with api.app.state.session_factory() as db:  # type: ignore[attr-defined]
        return {
            table.__tablename__: db.scalar(
                select(func.count()).select_from(table).where(table.session_id == session_id)
            )
            or 0
            for table in CHILD_TABLES
        }


def test_every_table_that_references_a_backtest_is_covered() -> None:
    """A table added later must be added to this test, or its rows would go unchecked."""
    referencing = {
        table.name
        for table in models.Base.metadata.tables.values()
        if any(key.column.table.name == "backtest_sessions" for key in table.foreign_keys)
    }
    assert referencing == {table.__tablename__ for table in CHILD_TABLES}


def test_deleting_removes_the_backtest_and_all_its_records_and_leaves_the_others(
    api: TestClient,
) -> None:
    doomed = auto_session(api)
    kept = auto_session(api, name="kept")
    run(api, doomed)
    run(api, kept)
    api.put(f"/api/v1/sessions/{doomed['id']}/drawings", json={"drawings": []})
    before = rows_of(api, doomed["id"])
    assert before["trades"] > 0 and before["orders"] > 0 and before["equity_samples"] > 0
    kept_before = rows_of(api, kept["id"])

    def report_of_kept() -> dict[str, object]:
        report: dict[str, object] = api.get(f"/api/v1/sessions/{kept['id']}/report").json()
        report.pop("comparable")  # the list of other backtests, which is what changes
        return report

    kept_report = report_of_kept()
    datasets = api.get("/api/v1/datasets").json()

    assert api.delete(f"/api/v1/sessions/{doomed['id']}").status_code == 204

    assert all(count == 0 for count in rows_of(api, doomed["id"]).values())
    assert api.get(f"/api/v1/sessions/{doomed['id']}").status_code == 404
    assert api.get(f"/api/v1/sessions/{doomed['id']}/report").status_code == 404
    assert [s["id"] for s in api.get("/api/v1/sessions").json()] == [kept["id"]]
    # The other backtest and the market data are exactly as they were.
    assert rows_of(api, kept["id"]) == kept_before
    assert report_of_kept() == kept_report
    assert api.get("/api/v1/datasets").json() == datasets
    # Deleting again, or something that never existed, is "not found", not an error.
    assert api.delete(f"/api/v1/sessions/{doomed['id']}").status_code == 404
    assert api.delete("/api/v1/sessions/nope").status_code == 404


def test_a_backtest_that_is_queued_or_running_cannot_be_deleted(api: TestClient) -> None:
    session = auto_session(api)
    queue(api, session)
    refused = api.delete(f"/api/v1/sessions/{session['id']}")
    assert (refused.status_code, refused.json()["code"]) == (409, "BACKTEST_RUNNING")
    assert api.get(f"/api/v1/sessions/{session['id']}").status_code == 200

    assert worker(api).run_next()
    assert api.delete(f"/api/v1/sessions/{session['id']}").status_code == 204
