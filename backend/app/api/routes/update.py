"""Desktop: the program's own update."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import func, select

from app.application.auto import ACTIVE
from app.application.errors import Conflict
from app.application.market_data import DownloadManager
from app.application.updates import Updater
from app.infrastructure.db.models import AutoJob

router = APIRouter(prefix="/api/v1/update", tags=["update"])


class UpdateOut(BaseModel):
    state: str
    current: str
    latest: str | None
    progress: float | None
    message: str | None
    page_url: str | None
    just_updated: bool


def _updater(request: Request) -> Updater:
    updater: Updater = request.app.state.updater
    return updater


def _out(updater: Updater) -> UpdateOut:
    return UpdateOut(**asdict(updater.status()))


@router.get("")
def get_update(request: Request) -> UpdateOut:
    return _out(_updater(request))


@router.post("/check")
def check_now(request: Request) -> UpdateOut:
    updater = _updater(request)
    updater.start()
    return _out(updater)


@router.post("/restart")
def restart_now(request: Request) -> UpdateOut:
    """Close the program; the launcher installs the downloaded version and starts it."""
    updater = _updater(request)
    if updater.status().state != "READY":
        raise Conflict("還沒有下載好的新版本。", code="NO_UPDATE_READY")
    # Restarting ends the program, so it must not cut off work the user is waiting for.
    with request.app.state.session_factory() as db:
        running = db.scalar(
            select(func.count()).select_from(AutoJob).where(AutoJob.state.in_(ACTIVE))
        )
    if running:
        raise Conflict("有自動回測正在執行，請等它完成後再更新。", code="BACKTEST_RUNNING")
    download: DownloadManager | None = getattr(request.app.state, "download_manager", None)
    if download is not None and download.job is not None and download.job.state == "RUNNING":
        raise Conflict("行情資料正在下載，請等它完成後再更新。", code="DOWNLOAD_RUNNING")
    updater.restart_requested.set()
    return _out(updater)
