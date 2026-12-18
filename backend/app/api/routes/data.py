"""Downloading market data from inside the application (desktop installs)."""

from __future__ import annotations

import datetime as dt
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import UserDep
from app.application.errors import NotFound
from app.application.market_data import MAX_MONTHS, DownloadJob, DownloadManager, month_text

router = APIRouter(prefix="/api/v1/data", tags=["data"])

MonthText = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


class DownloadBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=3, max_length=16)
    first_month: str = MonthText
    last_month: str = MonthText


class DownloadOut(BaseModel):
    id: str
    symbol: str
    first_month: str
    last_month: str
    dataset_id: str
    state: str
    phase: str | None
    month: str | None
    month_index: int | None
    months: int | None
    bytes_done: int | None
    #: None when Exness does not state the size of the file.
    bytes_total: int | None
    error: str | None
    started_at: dt.datetime
    finished_at: dt.datetime | None


class DownloadStatus(BaseModel):
    #: False on the cloud report service, which holds no market data.
    available: bool
    max_months: int
    download: DownloadOut | None


def _manager(request: Request) -> DownloadManager | None:
    manager: DownloadManager | None = getattr(request.app.state, "download_manager", None)
    return manager


ManagerDep = Annotated[DownloadManager | None, Depends(_manager)]


def _out(job: DownloadJob | None) -> DownloadOut | None:
    if job is None:
        return None
    progress = job.progress
    return DownloadOut(
        id=job.id,
        symbol=job.symbol,
        first_month=month_text(job.first),
        last_month=month_text(job.last),
        dataset_id=job.dataset_id,
        state=job.state,
        phase=progress.phase if progress else None,
        month=month_text(progress.month) if progress else None,
        month_index=progress.month_index if progress else None,
        months=progress.months if progress else None,
        bytes_done=progress.bytes_done if progress else None,
        bytes_total=progress.bytes_total if progress else None,
        error=job.error,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


def _month(text: str) -> tuple[int, int]:
    return int(text[:4]), int(text[5:])


@router.get("/download")
def get_download(manager: ManagerDep, _user: UserDep) -> DownloadStatus:
    return DownloadStatus(
        available=manager is not None,
        max_months=MAX_MONTHS,
        download=_out(manager.job) if manager else None,
    )


@router.post("/download", status_code=202)
def start_download(body: DownloadBody, manager: ManagerDep, _user: UserDep) -> DownloadStatus:
    if manager is None:
        raise NotFound("這個服務不提供行情下載。", code="DOWNLOAD_UNAVAILABLE")
    job = manager.start(body.symbol, _month(body.first_month), _month(body.last_month))
    return DownloadStatus(available=True, max_months=MAX_MONTHS, download=_out(job))
