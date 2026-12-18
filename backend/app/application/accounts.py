"""Cloud accounts: invited users, passwords and sign-in tokens.

There is no public registration. An administrator creates accounts from the command
line (``tactovyn user add``). Passwords are stored as scrypt hashes; sign-in tokens are
random secrets of which only the SHA-256 is stored.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import re
import secrets
import uuid
from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.application.errors import AppError, Conflict, Invalid, NotFound
from app.infrastructure.db.models import AuthToken, User, utcnow

Role = Literal["INVESTOR", "ADMIN"]
TokenKind = Literal["WEB", "DEVICE"]

MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 200
MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 15
TOKEN_LIFETIME = {"WEB": dt.timedelta(days=7), "DEVICE": dt.timedelta(days=365)}

_USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{2,39}$")
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P, _KEY_BYTES = 2**14, 8, 1, 32


class Unauthorized(AppError):
    status = 401
    code = "UNAUTHORIZED"


class Forbidden(AppError):
    status = 403
    code = "FORBIDDEN"


class TooManyAttempts(AppError):
    status = 429
    code = "TOO_MANY_ATTEMPTS"


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(
        password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=_KEY_BYTES
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${_b64(salt)}${_b64(key)}"


def verify_password(password: str, stored: str | None) -> bool:
    """Constant-time. A missing hash still costs one derivation, so an unknown account
    cannot be told from a wrong password by timing."""
    try:
        scheme, n, r, p, salt, key = (stored or _DUMMY_HASH).split("$")
        expected = base64.b64decode(key)
        actual = hashlib.scrypt(
            password.encode(),
            salt=base64.b64decode(salt),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
        )
    except (ValueError, TypeError):
        return False
    return scheme == "scrypt" and stored is not None and hmac.compare_digest(actual, expected)


_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def normalize_username(username: str) -> str:
    return username.strip().lower()


def check_password(password: str) -> None:
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise Invalid(
            f"密碼長度需為 {MIN_PASSWORD_LENGTH} 到 {MAX_PASSWORD_LENGTH} 個字元。",
            code="WEAK_PASSWORD",
        )


def generate_password() -> str:
    return secrets.token_urlsafe(12)


def find_user(db: Session, username: str) -> User | None:
    return db.scalar(select(User).where(User.username == normalize_username(username)))


def _require(db: Session, username: str) -> User:
    user = find_user(db, username)
    if user is None or user.role == "LOCAL":
        raise NotFound(f"沒有這個帳號：{username}")
    return user


def create_user(db: Session, username: str, password: str, role: Role) -> User:
    name = normalize_username(username)
    if not _USERNAME.match(name) or name == "local":
        raise Invalid(
            "帳號需為 3 到 40 個字元，只能用小寫英數字與 . _ -，並以英數字開頭。",
            code="INVALID_USERNAME",
        )
    check_password(password)
    if find_user(db, name) is not None:
        raise Conflict(f"帳號已存在：{name}", code="USERNAME_TAKEN")
    user = User(
        id=str(uuid.uuid4()), username=name, role=role, password_hash=hash_password(password)
    )
    db.add(user)
    db.flush()
    return user


def list_users(db: Session) -> list[User]:
    return list(db.scalars(select(User).where(User.role != "LOCAL").order_by(User.username)))


def revoke_tokens(db: Session, user: User, keep: str | None = None) -> None:
    statement = delete(AuthToken).where(AuthToken.user_id == user.id)
    if keep is not None:
        statement = statement.where(AuthToken.token_hash != _digest(keep))
    db.execute(statement)


def set_password(db: Session, username: str, password: str) -> User:
    """Administrator reset: every existing sign-in of the account ends."""
    user = _require(db, username)
    check_password(password)
    user.password_hash = hash_password(password)
    user.failed_logins, user.locked_until = 0, None
    revoke_tokens(db, user)
    return user


def set_active(db: Session, username: str, active: bool) -> User:
    user = _require(db, username)
    user.active = active
    if not active:
        revoke_tokens(db, user)
    return user


def change_password(db: Session, user: User, current: str, new: str, keep_token: str) -> None:
    """By the account's owner. Other browsers and linked programs are signed out."""
    if not verify_password(current, user.password_hash):
        raise Invalid("目前的密碼不正確。", code="WRONG_PASSWORD")
    check_password(new)
    user.password_hash = hash_password(new)
    revoke_tokens(db, user, keep=keep_token)


def ensure_admin(db: Session, username: str, password: str) -> None:
    """First start of a cloud service: create the configured administrator. An existing
    account is left alone, so a password changed later is not reset by a restart."""
    if username and password and find_user(db, username) is None:
        create_user(db, username, password, "ADMIN")


def authenticate(db: Session, username: str, password: str) -> User:
    """The caller must commit even when this raises: failed attempts are counted."""
    found = find_user(db, username)
    user = found if found is not None and found.role != "LOCAL" else None
    now = utcnow()
    if user is not None and user.locked_until and _aware(user.locked_until) > now:
        raise TooManyAttempts(f"登入失敗次數過多，請 {LOCK_MINUTES} 分鐘後再試。")
    valid = verify_password(password, user.password_hash if user else None)
    if user is None:
        raise Unauthorized("帳號或密碼不正確。", code="BAD_CREDENTIALS")
    if not valid:
        user.failed_logins += 1
        if user.failed_logins >= MAX_FAILED_LOGINS:
            user.failed_logins = 0
            user.locked_until = now + dt.timedelta(minutes=LOCK_MINUTES)
        raise Unauthorized("帳號或密碼不正確。", code="BAD_CREDENTIALS")
    if not user.active:
        raise Unauthorized("這個帳號已停用。", code="ACCOUNT_DISABLED")
    user.failed_logins, user.locked_until = 0, None
    return user


def _aware(moment: dt.datetime) -> dt.datetime:
    # SQLite returns naive datetimes; they were stored as UTC.
    return moment if moment.tzinfo else moment.replace(tzinfo=dt.UTC)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(db: Session, user: User, kind: TokenKind) -> str:
    now = utcnow()
    db.execute(delete(AuthToken).where(AuthToken.expires_at < now))
    token = secrets.token_urlsafe(32)
    db.add(
        AuthToken(
            token_hash=_digest(token),
            user_id=user.id,
            kind=kind,
            created_at=now,
            expires_at=now + TOKEN_LIFETIME[kind],
        )
    )
    return token


def resolve_token(db: Session, token: str, kind: TokenKind) -> User | None:
    row = db.get(AuthToken, _digest(token))
    if row is None or row.kind != kind or _aware(row.expires_at) <= utcnow():
        return None
    user = db.get(User, row.user_id)
    return user if user is not None and user.active else None


def revoke_token(db: Session, token: str) -> None:
    db.execute(delete(AuthToken).where(AuthToken.token_hash == _digest(token)))
