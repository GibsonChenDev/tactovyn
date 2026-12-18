"""Who is asking, on the cloud report service.

A browser carries an HttpOnly, SameSite=Strict cookie. A linked desktop program sends a
bearer token. Requests that change something and are authorised by the cookie must also
carry a custom header, which a page on another site cannot add without the browser asking
this server first (CSRF protection); the same header is required to sign in.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from app.api.deps import DbDep
from app.application import accounts
from app.infrastructure.db.models import User

COOKIE = "tactovyn_session"
REQUEST_HEADER = "x-tactovyn-request"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass(frozen=True)
class Account:
    user: User
    token: str
    kind: accounts.TokenKind


def require_request_header(request: Request) -> None:
    if request.headers.get(REQUEST_HEADER) != "1":
        raise accounts.Forbidden("這個請求不是從 Tactovyn 的頁面送出的。", code="CSRF_REJECTED")


def optional_account(request: Request, db: DbDep) -> Account | None:
    scheme, _, bearer = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and bearer:
        user = accounts.resolve_token(db, bearer, "DEVICE")
        return Account(user, bearer, "DEVICE") if user else None
    cookie = request.cookies.get(COOKIE)
    if not cookie:
        return None
    user = accounts.resolve_token(db, cookie, "WEB")
    if user is None:
        return None
    if request.method not in _SAFE_METHODS:
        require_request_header(request)
    return Account(user, cookie, "WEB")


def get_account(account: Annotated[Account | None, Depends(optional_account)]) -> Account:
    if account is None:
        raise accounts.Unauthorized("請先登入。")
    return account


def get_browser_account(account: Annotated[Account, Depends(get_account)]) -> Account:
    """Account settings are changed from a signed-in browser, not with a device token."""
    if account.kind != "WEB":
        raise accounts.Forbidden("請從瀏覽器登入後操作。")
    return account


AccountDep = Annotated[Account, Depends(get_account)]
BrowserAccountDep = Annotated[Account, Depends(get_browser_account)]
OptionalAccountDep = Annotated[Account | None, Depends(optional_account)]
