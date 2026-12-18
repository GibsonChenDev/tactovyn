"""Cloud report service: sign-in, uploads, and the report pages' data.

The report endpoints have the same paths and shapes as on the desktop, so the same pages
read them; here they return what was uploaded instead of computing it.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from app.api.auth import (
    COOKIE,
    AccountDep,
    BrowserAccountDep,
    require_request_header,
)
from app.api.cloud_package import Package
from app.api.deps import DbDep
from app.application import accounts, cloud_reports
from app.application.errors import AppError, Conflict
from app.infrastructure.db.models import CloudReport, User

router = APIRouter(prefix="/api/v1", tags=["cloud"])

WEB_COOKIE_SECONDS = int(accounts.TOKEN_LIFETIME["WEB"].total_seconds())

# ------------------------------------------------------------------------ sign-in


class Credentials(BaseModel):
    username: str = Field(max_length=80)
    password: str = Field(max_length=accounts.MAX_PASSWORD_LENGTH)


class UserOut(BaseModel):
    username: str
    role: str


def _user_out(user: User) -> UserOut:
    return UserOut(username=user.username, role=user.role)


def _authenticate(db: DbDep, body: Credentials) -> User:
    try:
        return accounts.authenticate(db, body.username, body.password)
    except AppError:
        db.commit()  # keep the count of failed attempts
        raise


@router.post("/auth/login")
def login(body: Credentials, request: Request, response: Response, db: DbDep) -> UserOut:
    require_request_header(request)
    user = _authenticate(db, body)
    token = accounts.issue_token(db, user, "WEB")
    response.set_cookie(
        COOKIE,
        token,
        max_age=WEB_COOKIE_SECONDS,
        httponly=True,
        samesite="strict",
        secure=request.app.state.settings.cookie_secure,
        path="/",
    )
    return _user_out(user)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: DbDep) -> None:
    require_request_header(request)
    token = request.cookies.get(COOKIE)
    if token:
        accounts.revoke_token(db, token)
    response.delete_cookie(COOKIE, path="/")


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=accounts.MAX_PASSWORD_LENGTH)
    new_password: str = Field(max_length=accounts.MAX_PASSWORD_LENGTH)


@router.post("/auth/password", status_code=204)
def change_password(body: PasswordChange, db: DbDep, account: BrowserAccountDep) -> None:
    accounts.change_password(
        db, account.user, body.current_password, body.new_password, keep_token=account.token
    )


class DeviceToken(BaseModel):
    token: str
    username: str
    role: str


@router.post("/auth/device")
def link_device(body: Credentials, db: DbDep) -> DeviceToken:
    """A desktop program exchanges the account's password for its own token, so the
    password is never stored on that computer."""
    user = _authenticate(db, body)
    token = accounts.issue_token(db, user, "DEVICE")
    return DeviceToken(token=token, username=user.username, role=user.role)


@router.delete("/auth/device", status_code=204)
def unlink_device(db: DbDep, account: AccountDep) -> None:
    if account.kind == "DEVICE":
        accounts.revoke_token(db, account.token)


# ------------------------------------------------------------------------ uploads


class CloudReportOut(BaseModel):
    id: str
    owner: str
    uploaded_at_utc_ms: int
    uploads: int
    package_hash: str
    summary: dict[str, Any]


def _ms(moment: dt.datetime) -> int:
    # SQLite returns naive datetimes; they were stored as UTC.
    aware = moment if moment.tzinfo else moment.replace(tzinfo=dt.UTC)
    return int(aware.timestamp() * 1000)


def _report_out(row: CloudReport, owner: str) -> CloudReportOut:
    return CloudReportOut(
        id=row.id,
        owner=owner,
        uploaded_at_utc_ms=_ms(row.uploaded_at),
        uploads=row.uploads,
        package_hash=row.package_hash,
        summary=row.summary,
    )


class UploadOut(BaseModel):
    id: str
    replaced: bool
    package_hash: str


@router.post("/cloud/reports")
def upload_report(package: Package, db: DbDep, account: AccountDep) -> UploadOut:
    package.check()
    row, replaced = cloud_reports.store(
        db,
        account.user,
        package.report.session.id,
        package.summary(),
        package.model_dump(mode="json"),
    )
    return UploadOut(id=row.id, replaced=replaced, package_hash=row.package_hash)


@router.get("/cloud/reports")
def list_reports(db: DbDep, account: AccountDep) -> list[CloudReportOut]:
    return [_report_out(row, owner) for row, owner in cloud_reports.visible(db, account.user)]


@router.delete("/cloud/reports/{report_id}", status_code=204)
def delete_report(report_id: str, db: DbDep, account: BrowserAccountDep) -> None:
    cloud_reports.delete(db, account.user, report_id)


# ---------------------------------------------------------- report pages' data


def _package(db: DbDep, account: AccountDep, report_id: str) -> dict[str, Any]:
    return cloud_reports.load(cloud_reports.get(db, account.user, report_id))


def _as_session(payload: dict[str, Any], report_id: str) -> dict[str, Any]:
    """Pages address a report by its cloud id, so the uploaded session carries that id."""
    payload["session"]["id"] = report_id
    return payload


@router.get("/sessions/{report_id}/report")
def get_report(report_id: str, db: DbDep, account: AccountDep) -> dict[str, Any]:
    report = _as_session(_package(db, account, report_id)["report"], report_id)
    # "Same conditions" compares backtests on the uploader's computer; their ids mean
    # nothing here.
    report["comparable"] = []
    return report


Cohort = Literal["SIGNALS", "TRADES"]


def _same_number(asked: str | None, stored: str) -> bool:
    if asked is None:
        return True
    try:
        return Decimal(asked) == Decimal(stored)
    except InvalidOperation:
        return False


def _study(
    db: DbDep,
    account: AccountDep,
    report_id: str,
    cohort: Cohort,
    asked: dict[str, str | None],
) -> dict[str, Any]:
    study: dict[str, Any] = _package(db, account, report_id)["rr"][cohort]
    stored = {key: study[key] for key in ("low", "high", "step")}
    stored["threshold"] = study["threshold_pct"]
    if not all(_same_number(asked[key], stored[key]) for key in stored):
        raise Conflict(
            "雲端後台只保存上傳時的 RR 級距，無法在這裡重新計算其他級距。", code="RR_GRID_FIXED"
        )
    study["session_id"] = report_id
    return study


@router.get("/sessions/{report_id}/rr")
def get_rr(
    report_id: str,
    db: DbDep,
    account: AccountDep,
    cohort: Cohort = "SIGNALS",
    low: str | None = None,
    high: str | None = None,
    step: str | None = None,
    threshold: str | None = None,
) -> dict[str, Any]:
    asked = {"low": low, "high": high, "step": step, "threshold": threshold}
    return _study(db, account, report_id, cohort, asked)


@router.get("/sessions/{report_id}/strategy")
def get_strategy(report_id: str, db: DbDep, account: AccountDep) -> dict[str, Any]:
    strategy: dict[str, Any] = _package(db, account, report_id)["strategy"]
    return strategy


@router.get("/sessions/{report_id}/intents")
def get_intents(report_id: str, db: DbDep, account: AccountDep) -> list[dict[str, Any]]:
    intents: list[dict[str, Any]] = _package(db, account, report_id)["intents"]
    return intents


@router.get("/sessions/{report_id}/trading")
def get_trading(report_id: str, db: DbDep, account: AccountDep) -> dict[str, Any]:
    return _as_session(_package(db, account, report_id)["trading"], report_id)


class ContextOut(BaseModel):
    """What the report header needs besides the report: on the desktop these come from
    the lists of datasets and strategies installed there."""

    dataset: dict[str, Any] | None
    strategies: list[dict[str, Any]]
    owner: str
    uploaded_at_utc_ms: int
    package_hash: str
    app_version: str


@router.get("/cloud/reports/{report_id}/context")
def get_context(report_id: str, db: DbDep, account: AccountDep) -> ContextOut:
    row = cloud_reports.get(db, account.user, report_id)
    package = cloud_reports.load(row)
    owner = db.get(User, row.owner_id)
    return ContextOut(
        dataset=package["dataset"],
        strategies=package["strategies"],
        owner=owner.username if owner else "",
        uploaded_at_utc_ms=_ms(row.uploaded_at),
        package_hash=row.package_hash,
        app_version=package["app_version"],
    )


def _csv(text: str, filename: str) -> Response:
    return Response(
        text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/sessions/{report_id}/report/trades.csv")
def get_trades_csv(report_id: str, db: DbDep, account: AccountDep) -> Response:
    files = _package(db, account, report_id)["csv"]
    return _csv(files["trades"], f"tactovyn-trades-{report_id[:8]}.csv")


@router.get("/sessions/{report_id}/rr.csv")
def get_rr_csv(
    report_id: str,
    db: DbDep,
    account: AccountDep,
    cohort: Cohort = "SIGNALS",
    low: str | None = None,
    high: str | None = None,
    step: str | None = None,
    threshold: str | None = None,
) -> Response:
    asked = {"low": low, "high": high, "step": step, "threshold": threshold}
    _study(db, account, report_id, cohort, asked)  # same access and grid rules as the table
    files = _package(db, account, report_id)["csv"]
    text = files["rr_signals"] if cohort == "SIGNALS" else files["rr_trades"]
    return _csv(text, f"tactovyn-rr-{cohort.lower()}-{report_id[:8]}.csv")
