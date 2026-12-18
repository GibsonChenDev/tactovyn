"""Applying a command to a session exactly once.

Every change to a session (moving the clock, placing or cancelling an order, closing a
trade) is a command with a client-chosen id and the revision the client last saw:

* the same id arriving again finds its record and is not applied twice;
* a stale revision is rejected, so two windows cannot both act on the same position;
* of two commands racing on the same revision exactly one wins (compare-and-set).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application.errors import Conflict, NotFound
from app.domain.backtesting.config import SessionConfig
from app.infrastructure.db.models import BacktestSession, SessionEvent
from app.infrastructure.marketdata.reader import MarketDataStore

_STALE = "回測已在別處前進，請重新載入。"


def find_applied(
    db: Session, session: BacktestSession, command_id: str, kind: str, payload: dict[str, Any]
) -> SessionEvent | None:
    """The record of this command if it was already applied. A different command under
    the same id is a conflict."""
    previous = db.scalar(
        select(SessionEvent).where(
            SessionEvent.session_id == session.id, SessionEvent.command_id == command_id
        )
    )
    if previous is None:
        return None
    if previous.type != kind or {k: previous.payload.get(k) for k in payload} != payload:
        raise Conflict("同一個 command_id 已用於不同的內容。", code="COMMAND_ID_REUSED")
    return previous


def require_open_manual_session(
    session: BacktestSession, config: SessionConfig, store: MarketDataStore
) -> None:
    if session.mode != "MANUAL":
        raise Conflict("只有人工回放可以這樣操作。", code="NOT_A_MANUAL_SESSION")
    if session.state == "COMPLETED":
        raise Conflict("這個回測已經到達迄日。", code="SESSION_COMPLETED")
    manifest = store.get_dataset(config.dataset_id)
    if manifest is None:
        raise NotFound("這個回測使用的資料集已不存在。", code="DATASET_MISSING")
    if manifest.content_hash() != config.dataset_content_hash:
        # Continuing on different data would mix two histories in one result.
        raise Conflict("行情資料在建立回測之後有變動，無法繼續。", code="DATASET_CHANGED")


def claim_revision(
    db: Session,
    session: BacktestSession,
    expected_revision: int,
    *,
    cursor_utc_ms: int,
    state: str,
) -> None:
    """Take the next revision or fail. After this the session row is locked by this
    transaction, so whatever follows sees a position nobody else can change."""
    if session.revision != expected_revision:
        raise Conflict(_STALE, code="REVISION_CONFLICT")
    applied = db.execute(
        update(BacktestSession)
        .where(BacktestSession.id == session.id, BacktestSession.revision == expected_revision)
        .values(cursor_utc_ms=cursor_utc_ms, revision=expected_revision + 1, state=state)
        .execution_options(synchronize_session=False)
    )
    if applied.rowcount != 1:  # type: ignore[attr-defined]
        db.rollback()
        raise Conflict(_STALE, code="REVISION_CONFLICT")


def record(
    db: Session,
    session: BacktestSession,
    command_id: str,
    kind: str,
    cursor_utc_ms: int,
    payload: dict[str, Any],
) -> None:
    last_seq = db.scalar(
        select(func.max(SessionEvent.seq)).where(SessionEvent.session_id == session.id)
    )
    db.add(
        SessionEvent(
            session_id=session.id,
            seq=(last_seq or 0) + 1,
            command_id=command_id,
            type=kind,
            cursor_utc_ms=cursor_utc_ms,
            payload=payload,
        )
    )
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise Conflict(_STALE, code="REVISION_CONFLICT") from None
    db.refresh(session)
