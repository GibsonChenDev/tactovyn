"""Running an automatic backtest: start, progress, cancel, and what became of each signal."""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import DbDep, FetcherDep, StoreDep, UserDep
from app.api.routes.sessions import SessionOut, session_out
from app.application import auto
from app.application.market_data import MonthFetcher
from app.application.sessions import complete_data, session_config
from app.infrastructure.db.models import AutoJob, BacktestSession
from app.infrastructure.marketdata.reader import MarketDataStore

router = APIRouter(prefix="/api/v1/sessions", tags=["auto"])


class JobOut(BaseModel):
    state: str
    attempt: int
    #: Replay time the run has reached, and the period it has to cover.
    progress_utc_ms: int
    start_utc_ms: int
    end_exclusive_utc_ms: int
    #: Share of the period covered, 0–100. Measured, never estimated.
    progress_pct: float
    cancel_requested: bool
    error_code: str | None
    error_message: str | None
    queued_at: dt.datetime
    started_at: dt.datetime | None
    finished_at: dt.datetime | None


class JobResponse(BaseModel):
    session: SessionOut
    #: None when the session has never been run.
    job: JobOut | None


class IntentOut(BaseModel):
    signal_id: str
    at_utc_ms: int
    side: str
    outcome: str
    order_id: int | None
    reason_code: str | None
    reason_message: str | None


def _job(session: BacktestSession, job: AutoJob | None) -> JobOut | None:
    if job is None:
        return None
    config = session_config(session)
    start, end = config.start_utc_ms, config.end_exclusive_utc_ms
    covered = min(max(job.progress_utc_ms - start, 0), end - start)
    return JobOut(
        state=job.state,
        attempt=job.attempt,
        progress_utc_ms=job.progress_utc_ms,
        start_utc_ms=start,
        end_exclusive_utc_ms=end,
        progress_pct=round(covered / (end - start) * 100, 1),
        cancel_requested=job.cancel_requested,
        error_code=job.error_code,
        error_message=job.error_message,
        queued_at=job.queued_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


def _response(
    session: BacktestSession,
    job: AutoJob | None,
    store: MarketDataStore,
    fetcher: MonthFetcher | None,
) -> JobResponse:
    return JobResponse(session=session_out(session, store, fetcher), job=_job(session, job))


@router.post("/{session_id}/run", status_code=202)
def run_session(
    session_id: str, db: DbDep, store: StoreDep, user: UserDep, fetcher: FetcherDep
) -> JobResponse:
    """Queue the run. A session whose months are still downloading is queued as well and
    starts when the last month has arrived."""
    session, job = auto.queue_run(db, store, user, session_id)
    return _response(session, job, store, fetcher)


@router.get("/{session_id}/job")
def get_job(
    session_id: str, db: DbDep, store: StoreDep, user: UserDep, fetcher: FetcherDep
) -> JobResponse:
    session, job = auto.get_job(db, user, session_id)
    complete_data(db, store, session)
    return _response(session, job, store, fetcher)


@router.post("/{session_id}/job/cancel")
def cancel_job(
    session_id: str, db: DbDep, store: StoreDep, user: UserDep, fetcher: FetcherDep
) -> JobResponse:
    session, job = auto.cancel_run(db, user, session_id)
    return _response(session, job, store, fetcher)


@router.get("/{session_id}/intents")
def get_intents(session_id: str, db: DbDep, user: UserDep) -> list[IntentOut]:
    return [
        IntentOut(
            signal_id=row.signal_id,
            at_utc_ms=row.at_utc_ms,
            side=row.side,
            outcome=row.outcome,
            order_id=row.order_seq,
            reason_code=row.reason_code,
            reason_message=row.reason_message,
        )
        for row in auto.list_intents(db, user, session_id)
    ]
