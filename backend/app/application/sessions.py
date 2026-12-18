"""Backtest session use cases: create, list, read, and the user's drawings."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application.errors import Conflict, Invalid, NotFound
from app.domain.backtesting.config import (
    DEFAULT_FIXED_SL_PIPS,
    ExecutionPolicy,
    SessionConfig,
    SessionRequest,
    date_range_utc_ms,
    local_date_of,
)
from app.domain.backtesting.policy import PolicyRejected, check_policy
from app.domain.market.instrument import get_instrument
from app.domain.market.timeframe import Timeframe
from app.domain.strategy.registry import get_strategy
from app.infrastructure.db.models import BacktestSession, SessionDrawings, User
from app.infrastructure.marketdata.reader import BarRow, MarketDataStore

# Spec 03 §3.1: up to 100 closed bars of each timeframe are read before the start.
WARMUP_TARGET_BARS = 100
MAX_DRAWINGS = 500


@dataclass(frozen=True, slots=True)
class SessionNotice:
    code: str
    detail: dict[str, Any]


def _request_hash(request: SessionRequest) -> str:
    canonical = json.dumps(request.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _default_name(request: SessionRequest) -> str:
    mode = "人工回放" if request.mode == "MANUAL" else "自動回測"
    return f"{request.symbol} {mode} {request.start_date:%m/%d}–{request.end_date:%m/%d}"


def build_config(request: SessionRequest, store: MarketDataStore) -> SessionConfig:
    """Validate a request against the data that actually exists and freeze it."""
    manifest = store.get_dataset(request.dataset_id)
    if manifest is None:
        raise Invalid("找不到這個資料集。", code="DATASET_NOT_FOUND")
    if manifest.symbol != request.symbol:
        raise Invalid("資料集與商品不一致。", code="DATASET_SYMBOL_MISMATCH")
    strategy = get_strategy(request.strategy_id, request.strategy_version)
    if strategy is None:
        raise Invalid("找不到這個策略版本。", code="STRATEGY_NOT_FOUND")

    zone = request.display_time_zone
    first_day = local_date_of(manifest.coverage.first_tick_utc_ms, zone)
    last_day = local_date_of(manifest.coverage.last_tick_utc_ms, zone)
    if request.start_date < first_day or request.end_date > last_day:
        raise Invalid(
            f"日期超出資料範圍（{first_day:%Y-%m-%d} 至 {last_day:%Y-%m-%d}）。",
            code="DATE_OUT_OF_COVERAGE",
        )
    start_ms, end_exclusive_ms = date_range_utc_ms(request.start_date, request.end_date, zone)

    execution = request.execution or ExecutionPolicy(
        sl_mode="FIXED_PIPS", sl_pips=DEFAULT_FIXED_SL_PIPS[request.symbol]
    )
    try:
        check_policy(execution, get_instrument(request.symbol, manifest.instrument_spec_version))
    except PolicyRejected as refused:
        raise Invalid(refused.message, code=refused.code) from None
    return SessionConfig(
        mode=request.mode,
        symbol=request.symbol,
        dataset_id=manifest.id,
        dataset_content_hash=manifest.content_hash(),
        instrument_spec_version=manifest.instrument_spec_version,
        bar_calendar=manifest.bar_calendar,
        start_date=request.start_date,
        end_date=request.end_date,
        display_time_zone=zone,
        start_utc_ms=start_ms,
        end_exclusive_utc_ms=end_exclusive_ms,
        strategy_id=strategy.id,
        strategy_version=strategy.version,
        strategy_status=strategy.status,
        anchor_timeframe=request.anchor_timeframe,
        confirm_timeframe=request.confirm_timeframe,
        account=request.account,
        execution=execution,
    )


def create_session(
    db: Session, store: MarketDataStore, owner: User, command_id: str, request: SessionRequest
) -> BacktestSession:
    """Create a session. Resending the same command returns the original; a different
    payload under the same command id is a conflict (spec 02 §5)."""
    request_hash = _request_hash(request)
    existing = db.scalar(
        select(BacktestSession).where(
            BacktestSession.owner_id == owner.id, BacktestSession.command_id == command_id
        )
    )
    if existing is not None:
        if existing.request_hash != request_hash:
            raise Conflict("同一個 command_id 已用於不同的內容。", code="COMMAND_ID_REUSED")
        return existing

    config = build_config(request, store)
    session = BacktestSession(
        id=str(uuid.uuid4()),
        owner_id=owner.id,
        command_id=command_id,
        request_hash=request_hash,
        name=(request.name or "").strip() or _default_name(request),
        mode=config.mode,
        symbol=config.symbol,
        dataset_id=config.dataset_id,
        state="CREATED" if config.mode == "MANUAL" else "DRAFT",
        cursor_utc_ms=config.start_utc_ms,
        revision=0,
        config=config.model_dump(mode="json"),
        config_hash=config.config_hash(),
    )
    db.add(session)
    try:
        db.flush()
    except IntegrityError:
        # A concurrent resend won the race: return what it created.
        db.rollback()
        winner = db.scalar(
            select(BacktestSession).where(
                BacktestSession.owner_id == owner.id, BacktestSession.command_id == command_id
            )
        )
        if winner is None or winner.request_hash != request_hash:
            raise Conflict(
                "同一個 command_id 已用於不同的內容。", code="COMMAND_ID_REUSED"
            ) from None
        return winner
    return session


def list_sessions(db: Session, owner: User) -> list[BacktestSession]:
    return list(
        db.scalars(
            select(BacktestSession)
            .where(BacktestSession.owner_id == owner.id)
            .order_by(BacktestSession.updated_at.desc(), BacktestSession.id)
        )
    )


def get_session(db: Session, owner: User, session_id: str) -> BacktestSession:
    """Another user's session is reported as missing, never as forbidden."""
    session = db.get(BacktestSession, session_id)
    if session is None or session.owner_id != owner.id:
        raise NotFound("找不到這個回測。", code="SESSION_NOT_FOUND")
    return session


def session_config(session: BacktestSession) -> SessionConfig:
    return SessionConfig.model_validate(session.config)


def session_notices(session: BacktestSession, store: MarketDataStore) -> list[SessionNotice]:
    """Data conditions the user should know about. They never block a session."""
    config = session_config(session)
    notices: list[SessionNotice] = []
    manifest = store.get_dataset(config.dataset_id)
    if manifest is None:
        return [SessionNotice("DATASET_MISSING", {"dataset_id": config.dataset_id})]
    if manifest.content_hash() != config.dataset_content_hash:
        notices.append(SessionNotice("DATASET_CHANGED", {"dataset_id": config.dataset_id}))
    for role, timeframe in (
        ("anchor", config.anchor_timeframe),
        ("confirm", config.confirm_timeframe),
    ):
        available = store.count_bars_closed_by(config.dataset_id, timeframe, config.start_utc_ms)
        if available < WARMUP_TARGET_BARS:
            notices.append(
                SessionNotice(
                    "WARMUP_SHORT",
                    {
                        "role": role,
                        "timeframe": timeframe.value,
                        "available": available,
                        "target": WARMUP_TARGET_BARS,
                    },
                )
            )
    gaps = [
        gap
        for gap in manifest.gaps
        if gap.kind == "unexpected"
        and gap.start_utc_ms < config.end_exclusive_utc_ms
        and gap.end_utc_ms > config.start_utc_ms
    ]
    if gaps:
        notices.append(SessionNotice("UNEXPECTED_GAPS", {"count": len(gaps)}))
    if manifest.synthetic:
        notices.append(SessionNotice("SYNTHETIC_DATA", {}))
    return notices


def read_session_bars(
    session: BacktestSession,
    store: MarketDataStore,
    timeframe: Timeframe,
    *,
    before_utc_ms: int | None,
    limit: int,
) -> list[BarRow]:
    """Bars the session is allowed to see: fully closed by its cursor, never past its end.

    Bars before the start are the warm-up history and are readable; nothing after the
    cursor is, whatever the caller asks for (spec 02 §6).
    """
    config = session_config(session)
    if store.get_dataset(config.dataset_id) is None:
        raise NotFound("這個回測使用的資料集已不存在。", code="DATASET_MISSING")
    visible_until = min(session.cursor_utc_ms, config.end_exclusive_utc_ms)
    return store.read_bars(
        config.dataset_id,
        timeframe,
        before_utc_ms=before_utc_ms,
        closed_by_utc_ms=visible_until,
        limit=limit,
    )


def get_drawings(db: Session, session: BacktestSession) -> list[dict[str, Any]]:
    row = db.get(SessionDrawings, session.id)
    return list(row.drawings) if row else []


def put_drawings(db: Session, session: BacktestSession, drawings: list[dict[str, Any]]) -> None:
    """Replace the session's drawings. Drawings are annotations and never affect results."""
    if len(drawings) > MAX_DRAWINGS:
        raise Invalid(f"一個回測最多保存 {MAX_DRAWINGS} 個圖形。", code="TOO_MANY_DRAWINGS")
    row = db.get(SessionDrawings, session.id)
    if row is None:
        db.add(SessionDrawings(session_id=session.id, drawings=drawings))
    else:
        row.drawings = drawings
