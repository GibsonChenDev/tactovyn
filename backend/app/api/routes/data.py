"""Downloading market data from inside the application (desktop installs).

Months are fetched in the background, one import at a time; backtests that need months
queue them too. This page-level API shows the queue and adds whole ranges to it."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import FetcherDep, UserDep
from app.application.errors import Conflict, NotFound
from app.application.market_data import Activity, Failure, MonthFetcher, check_months
from app.infrastructure.marketdata.monthly import Month, month_text, parse_month_text

router = APIRouter(prefix="/api/v1/data", tags=["data"])

MonthText = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


class DownloadBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=3, max_length=16)
    first_month: str = MonthText
    last_month: str = MonthText


class MonthOut(BaseModel):
    symbol: str
    month: str


class ActivityOut(MonthOut):
    phase: str
    bytes_done: int
    #: None when Exness does not state the size of the file.
    bytes_total: int | None


class FailureOut(MonthOut):
    error: str


class DownloadStatus(BaseModel):
    #: False on the cloud report service, which holds no market data.
    available: bool
    downloading: ActivityOut | None = None
    importing: ActivityOut | None = None
    #: Months still to fetch, in order; the ones in progress included.
    queued: list[MonthOut] = []
    failed: list[FailureOut] = []
    #: Months that arrived since the program started, most recent last.
    finished: list[MonthOut] = []
    #: Months the last request added to the queue.
    added: list[MonthOut] = []


def _month(symbol: str, month: Month) -> MonthOut:
    return MonthOut(symbol=symbol, month=month_text(month))


def _activity(activity: Activity | None) -> ActivityOut | None:
    if activity is None:
        return None
    return ActivityOut(
        symbol=activity.symbol,
        month=month_text(activity.month),
        phase=activity.phase,
        bytes_done=activity.bytes_done,
        bytes_total=activity.bytes_total,
    )


def _failure(failure: Failure) -> FailureOut:
    return FailureOut(symbol=failure.symbol, month=month_text(failure.month), error=failure.error)


def status_of(fetcher: MonthFetcher | None) -> DownloadStatus:
    if fetcher is None:
        return DownloadStatus(available=False)
    status = fetcher.status()
    return DownloadStatus(
        available=True,
        downloading=_activity(status.downloading),
        importing=_activity(status.importing),
        queued=[_month(s, m) for s, m in status.queued],
        failed=[_failure(f) for f in status.failed],
        finished=[_month(s, m) for s, m in status.finished],
    )


@router.get("/download")
def get_download(fetcher: FetcherDep, _user: UserDep) -> DownloadStatus:
    return status_of(fetcher)


@router.post("/download", status_code=202)
def start_download(body: DownloadBody, fetcher: FetcherDep, _user: UserDep) -> DownloadStatus:
    """Queue every month of the range that is not on this computer. There is no limit on
    the number of months: each is imported on its own."""
    if fetcher is None:
        raise NotFound("這個服務不提供行情下載。", code="DOWNLOAD_UNAVAILABLE")
    months = check_months(
        body.symbol,
        parse_month_text(body.first_month),
        parse_month_text(body.last_month),
        fetcher.today(),
    )
    if all(fetcher.is_stored(body.symbol, m) for m in months):
        raise Conflict("這段期間的資料都已經下載過了。", code="DATASET_EXISTS")
    added = fetcher.request(body.symbol, months)
    result = status_of(fetcher)
    result.added = [_month(body.symbol, m) for m in added]
    return result
