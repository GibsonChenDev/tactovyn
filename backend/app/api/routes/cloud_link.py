"""Desktop: link this program to a cloud report service and upload backtests to it."""

from __future__ import annotations

import contextlib
import datetime as dt

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api import cloud_package
from app.api.deps import DbDep, StoreDep, UserDep
from app.application import sessions as session_use_cases
from app.application.errors import AppError, Conflict, Invalid
from app.infrastructure import cloud_client
from app.infrastructure.db.models import BacktestSession, CloudLink, CloudUpload, User, utcnow

router = APIRouter(prefix="/api/v1", tags=["cloud-link"])


class CloudError(AppError):
    status = 502
    code = "CLOUD_UNREACHABLE"


def _transport(request: Request) -> cloud_client.Transport:
    transport: cloud_client.Transport = request.app.state.cloud_transport
    return transport


def _ms(moment: dt.datetime) -> int:
    aware = moment if moment.tzinfo else moment.replace(tzinfo=dt.UTC)
    return int(aware.timestamp() * 1000)


def _call(
    request: Request, method: str, url: str, *, token: str | None = None, payload: object = None
) -> cloud_client.Reply:
    try:
        reply = cloud_client.call(_transport(request), method, url, token=token, payload=payload)
    except cloud_client.Unreachable as error:
        raise CloudError(
            "連不上雲端後台。請確認網址與網路；免費主機閒置後第一次連線約需一分鐘，可稍後再試。"
        ) from error
    if reply.status >= 500:
        raise CloudError(f"雲端後台暫時無法服務（{reply.status}），請稍後再試。")
    return reply


def _message(reply: cloud_client.Reply, fallback: str) -> str:
    if isinstance(reply.body, dict) and isinstance(reply.body.get("message"), str):
        return str(reply.body["message"])
    return fallback


class LinkOut(BaseModel):
    linked: bool
    url: str | None = None
    username: str | None = None
    linked_at_utc_ms: int | None = None


def _link_out(link: CloudLink | None) -> LinkOut:
    if link is None:
        return LinkOut(linked=False)
    return LinkOut(
        linked=True, url=link.url, username=link.username, linked_at_utc_ms=_ms(link.linked_at)
    )


@router.get("/cloud/link")
def get_link(db: DbDep, user: UserDep) -> LinkOut:
    return _link_out(db.get(CloudLink, user.id))


class LinkBody(BaseModel):
    url: str = Field(max_length=300)
    username: str = Field(max_length=80)
    password: str = Field(max_length=200)


@router.put("/cloud/link")
def put_link(body: LinkBody, request: Request, db: DbDep, user: UserDep) -> LinkOut:
    """Sign in to the cloud once. Only the token it returns is kept; the password is not."""
    url = cloud_client.normalize_url(body.url)
    if url is None:
        raise Invalid(
            "後台網址需以 https:// 開頭，例如 https://example.onrender.com",
            code="INVALID_CLOUD_URL",
        )
    reply = _call(
        request,
        "POST",
        f"{url}/api/v1/auth/device",
        payload={"username": body.username, "password": body.password},
    )
    token = reply.body.get("token") if isinstance(reply.body, dict) else None
    if reply.status != 200 or not isinstance(token, str):
        if reply.status in (401, 429):
            raise Invalid(_message(reply, "帳號或密碼不正確。"), code="CLOUD_SIGN_IN_FAILED")
        raise Invalid("這個網址不是 Tactovyn 雲端後台，請確認網址。", code="NOT_A_TACTOVYN_CLOUD")
    _unlink(request, db, user)
    link = CloudLink(
        owner_id=user.id,
        url=url,
        username=str(reply.body.get("username", body.username)),
        token=token,
        linked_at=utcnow(),
    )
    db.add(link)
    db.flush()
    return _link_out(link)


def _unlink(request: Request, db: DbDep, user: User) -> None:
    link = db.get(CloudLink, user.id)
    if link is None:
        return
    # Best effort: the token is forgotten here even if the cloud cannot be told.
    with contextlib.suppress(cloud_client.Unreachable):
        cloud_client.call(
            _transport(request), "DELETE", f"{link.url}/api/v1/auth/device", token=link.token
        )
    db.delete(link)
    db.flush()


@router.delete("/cloud/link")
def delete_link(request: Request, db: DbDep, user: UserDep) -> LinkOut:
    _unlink(request, db, user)
    return LinkOut(linked=False)


class UploadStateOut(BaseModel):
    session_id: str
    uploaded_at_utc_ms: int
    username: str
    url: str
    cloud_report_id: str
    #: False when the backtest changed after it was uploaded.
    current: bool


def _upload_out(upload: CloudUpload, session: BacktestSession) -> UploadStateOut:
    return UploadStateOut(
        session_id=upload.session_id,
        uploaded_at_utc_ms=_ms(upload.uploaded_at),
        username=upload.username,
        url=upload.url,
        cloud_report_id=upload.cloud_report_id,
        current=upload.revision == session.revision,
    )


@router.get("/cloud/uploads")
def list_uploads(db: DbDep, user: UserDep) -> list[UploadStateOut]:
    rows = db.execute(
        select(CloudUpload, BacktestSession)
        .join(BacktestSession, BacktestSession.id == CloudUpload.session_id)
        .where(BacktestSession.owner_id == user.id)
    ).all()
    return [_upload_out(upload, session) for upload, session in rows]


@router.post("/sessions/{session_id}/upload")
def upload_session(
    session_id: str, request: Request, db: DbDep, store: StoreDep, user: UserDep
) -> UploadStateOut:
    link = db.get(CloudLink, user.id)
    if link is None:
        raise Conflict("還沒有連結雲端後台。請先到「設定」頁連結。", code="CLOUD_NOT_LINKED")
    session = session_use_cases.get_session(db, user, session_id)
    package = cloud_package.build(db, store, user, session_id)
    reply = _call(
        request,
        "POST",
        f"{link.url}/api/v1/cloud/reports",
        token=link.token,
        payload=package.model_dump(mode="json"),
    )
    if reply.status == 401:
        raise Conflict(
            "雲端後台的連結已失效（密碼已變更或帳號停用）。請到「設定」頁重新連結。",
            code="CLOUD_LINK_EXPIRED",
        )
    report_id = reply.body.get("id") if isinstance(reply.body, dict) else None
    if reply.status != 200 or not isinstance(report_id, str):
        raise Invalid(
            _message(reply, f"雲端後台沒有接受這次上傳（{reply.status}）。"), code="CLOUD_REJECTED"
        )
    upload = db.get(CloudUpload, session_id)
    if upload is None:
        upload = CloudUpload(session_id=session_id)
        db.add(upload)
    upload.url, upload.username = link.url, link.username
    upload.cloud_report_id = report_id
    upload.revision = session.revision
    upload.uploaded_at = utcnow()
    db.flush()
    return _upload_out(upload, session)
