"""Relational schema. Portable between SQLite (desktop) and PostgreSQL (cloud)."""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, list[dict[str, Any]]: JSON}


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    role: Mapped[str] = mapped_column(String(16))  # LOCAL (desktop owner) | INVESTOR | ADMIN
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Cloud accounts only. The desktop owner has no password and cannot sign in anywhere.
    password_hash: Mapped[str | None] = mapped_column(String(200), default=None)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class AuthToken(Base):
    """A sign-in of a cloud account: a browser (WEB) or a linked desktop program (DEVICE).
    Only the SHA-256 of the secret is stored."""

    __tablename__ = "auth_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class CloudReport(Base):
    """Cloud: one uploaded backtest. The package holds everything the report pages show,
    computed by the desktop program; the cloud stores and displays it, and computes nothing."""

    __tablename__ = "cloud_reports"
    __table_args__ = (
        UniqueConstraint("owner_id", "source_session_id", name="uq_cloud_report_owner_source"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    source_session_id: Mapped[str] = mapped_column(String(36))
    # What the list shows, taken from the package when it was stored.
    summary: Mapped[dict[str, Any]] = mapped_column(JSON)
    package: Mapped[bytes] = mapped_column(LargeBinary)  # gzip of the canonical JSON
    package_hash: Mapped[str] = mapped_column(String(64))
    uploads: Mapped[int] = mapped_column(Integer, default=1)
    uploaded_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CloudLink(Base):
    """Desktop: the cloud service this program uploads to, and its device token."""

    __tablename__ = "cloud_links"

    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    url: Mapped[str] = mapped_column(String(300))
    username: Mapped[str] = mapped_column(String(80))
    token: Mapped[str] = mapped_column(String(100))
    linked_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CloudUpload(Base):
    """Desktop: the last upload of a session, to show whether the cloud copy is current."""

    __tablename__ = "cloud_uploads"

    session_id: Mapped[str] = mapped_column(
        ForeignKey("backtest_sessions.id", ondelete="CASCADE"), primary_key=True
    )
    url: Mapped[str] = mapped_column(String(300))
    username: Mapped[str] = mapped_column(String(80))
    cloud_report_id: Mapped[str] = mapped_column(String(36))
    # Session revision that was uploaded; a later revision means the cloud copy is older.
    revision: Mapped[int] = mapped_column(Integer)
    uploaded_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BacktestSession(Base):
    __tablename__ = "backtest_sessions"
    __table_args__ = (UniqueConstraint("owner_id", "command_id", name="uq_session_owner_command"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    # Idempotency key of the create command: a resend returns the original session.
    command_id: Mapped[str] = mapped_column(String(64))
    request_hash: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(80))
    mode: Mapped[str] = mapped_column(String(8))
    symbol: Mapped[str] = mapped_column(String(16))
    dataset_id: Mapped[str] = mapped_column(String(120))
    state: Mapped[str] = mapped_column(String(16))
    # Replay clock: nothing after this instant may be read for the session.
    cursor_utc_ms: Mapped[int] = mapped_column(BigInteger)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    config: Mapped[dict[str, Any]] = mapped_column(JSON)
    config_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class SessionDrawings(Base):
    """The user's manual drawings for one session, stored as time/price coordinates."""

    __tablename__ = "session_drawings"

    session_id: Mapped[str] = mapped_column(
        ForeignKey("backtest_sessions.id", ondelete="CASCADE"), primary_key=True
    )
    drawings: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class SessionEvent(Base):
    """Append-only log of the commands applied to a session (spec 02 §5).

    ``command_id`` is unique per session, which is what makes a resent command safe:
    the second arrival finds the first one's record instead of being applied again.
    """

    __tablename__ = "session_events"
    __table_args__ = (
        UniqueConstraint("session_id", "seq", name="uq_event_session_seq"),
        UniqueConstraint("session_id", "command_id", name="uq_event_session_command"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("backtest_sessions.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer)
    command_id: Mapped[str] = mapped_column(String(64))
    type: Mapped[str] = mapped_column(String(24))
    # Replay clock after the command was applied.
    cursor_utc_ms: Mapped[int] = mapped_column(BigInteger)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SessionAccount(Base):
    """The simulated account of one session.

    Money columns hold integer money units (see ``app.domain.backtesting.engine``):
    0.01 USD for EURUSD and 0.001 USD for XAUUSD, so every amount is exact.
    """

    __tablename__ = "session_accounts"

    session_id: Mapped[str] = mapped_column(
        ForeignKey("backtest_sessions.id", ondelete="CASCADE"), primary_key=True
    )
    balance_units: Mapped[int] = mapped_column(BigInteger)
    peak_equity_units: Mapped[int] = mapped_column(BigInteger)
    max_equity_dd_units: Mapped[int] = mapped_column(BigInteger, default=0)
    max_equity_dd_pct: Mapped[float] = mapped_column(Float, default=0.0)
    peak_balance_units: Mapped[int] = mapped_column(BigInteger)
    max_balance_dd_units: Mapped[int] = mapped_column(BigInteger, default=0)
    max_balance_dd_pct: Mapped[float] = mapped_column(Float, default=0.0)
    next_command_seq: Mapped[int] = mapped_column(Integer, default=1)
    next_trade_seq: Mapped[int] = mapped_column(Integer, default=1)


class OrderRow(Base):
    """One order. ``seq`` is its position among the session's commands and its ticket number."""

    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("session_id", "seq", name="uq_order_session_seq"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("backtest_sessions.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer)
    side: Mapped[str] = mapped_column(String(4))
    type: Mapped[str] = mapped_column(String(8))
    limit_points: Mapped[int | None] = mapped_column(BigInteger)
    sl_points: Mapped[int] = mapped_column(BigInteger)
    tp_points: Mapped[int] = mapped_column(BigInteger)
    lot_steps: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(16))
    submitted_at_ms: Mapped[int] = mapped_column(BigInteger)
    # The quote the order was sized on, frozen at submission (spec 04 §2).
    ref_bid: Mapped[int] = mapped_column(BigInteger)
    ref_ask: Mapped[int] = mapped_column(BigInteger)
    expected_entry_points: Mapped[int] = mapped_column(BigInteger)
    balance_at_submit_units: Mapped[int] = mapped_column(BigInteger)
    planned_risk_units: Mapped[int] = mapped_column(BigInteger)
    source: Mapped[str] = mapped_column(String(8))
    signal_id: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str | None] = mapped_column(String(32))
    resolved_at_ms: Mapped[int | None] = mapped_column(BigInteger)
    trade_seq: Mapped[int | None] = mapped_column(Integer)
    #: Policy orders only: how stop and target follow the fill (engine ``Bracket``).
    bracket: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class TradeRow(Base):
    """One filled position: its own ticket, never netted with another (spec 04 §2)."""

    __tablename__ = "trades"
    __table_args__ = (UniqueConstraint("session_id", "seq", name="uq_trade_session_seq"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("backtest_sessions.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer)
    order_seq: Mapped[int] = mapped_column(Integer)
    side: Mapped[str] = mapped_column(String(4))
    lot_steps: Mapped[int] = mapped_column(Integer)
    entry_points: Mapped[int] = mapped_column(BigInteger)
    entry_ts_ms: Mapped[int] = mapped_column(BigInteger)
    entry_tick_seq: Mapped[int] = mapped_column(BigInteger)
    sl_points: Mapped[int] = mapped_column(BigInteger)
    tp_points: Mapped[int] = mapped_column(BigInteger)
    margin_units: Mapped[int] = mapped_column(BigInteger)
    initial_risk_units: Mapped[int] = mapped_column(BigInteger)
    risk_valid: Mapped[bool] = mapped_column(Boolean)
    best_points: Mapped[int] = mapped_column(BigInteger)
    worst_points: Mapped[int] = mapped_column(BigInteger)
    state: Mapped[str] = mapped_column(String(24))
    close_requested_seq: Mapped[int | None] = mapped_column(Integer)
    exit_points: Mapped[int | None] = mapped_column(BigInteger)
    exit_ts_ms: Mapped[int | None] = mapped_column(BigInteger)
    exit_tick_seq: Mapped[int | None] = mapped_column(BigInteger)
    exit_reason: Mapped[str | None] = mapped_column(String(8))
    pnl_units: Mapped[int | None] = mapped_column(BigInteger)
    end_points: Mapped[int | None] = mapped_column(BigInteger)
    end_unrealized_units: Mapped[int | None] = mapped_column(BigInteger)
    #: The user's own remark. Not a fact of the trade; the engine never reads or writes it.
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)


class EquitySampleRow(Base):
    """Balance and equity at a moment with exposure. Samples for curves, not for statistics:
    drawdown is tracked on every tick in ``SessionAccount``."""

    __tablename__ = "equity_samples"
    __table_args__ = (Index("ix_equity_samples_session_ts", "session_id", "ts_utc_ms"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("backtest_sessions.id", ondelete="CASCADE"))
    ts_utc_ms: Mapped[int] = mapped_column(BigInteger)
    balance_units: Mapped[int] = mapped_column(BigInteger)
    equity_units: Mapped[int] = mapped_column(BigInteger)


class StrategyStateRow(Base):
    """The strategy's memory for one session, saved after every step so a restart or a
    different step size continues from exactly the same structure."""

    __tablename__ = "strategy_states"

    session_id: Mapped[str] = mapped_column(
        ForeignKey("backtest_sessions.id", ondelete="CASCADE"), primary_key=True
    )
    #: Every bar closing at or before this instant has been given to the strategy.
    fed_until_utc_ms: Mapped[int] = mapped_column(BigInteger)
    state: Mapped[dict[str, Any]] = mapped_column(JSON)


class StrategyEventRow(Base):
    """One fact the strategy reported. Append-only: an event is never edited or removed."""

    __tablename__ = "strategy_events"
    __table_args__ = (
        UniqueConstraint("session_id", "event_id", name="uq_strategy_event_session_event"),
        Index("ix_strategy_events_session_detected", "session_id", "detected_at_utc_ms"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("backtest_sessions.id", ondelete="CASCADE"))
    event_id: Mapped[str] = mapped_column(String(96))
    type: Mapped[str] = mapped_column(String(32))
    timeframe: Mapped[str] = mapped_column(String(4))
    event_time_utc_ms: Mapped[int] = mapped_column(BigInteger)
    detected_at_utc_ms: Mapped[int] = mapped_column(BigInteger)
    setup_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    direction: Mapped[str | None] = mapped_column(String(8), nullable=True)
    reason_code: Mapped[str] = mapped_column(String(48))
    #: referenced_swings, price_levels (points) and details, as the strategy reported them.
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)


class AutoJob(Base):
    """The run of an automatic backtest. One row per session; a retry reuses the row.

    A run keeps its work in memory and writes the result in one transaction when it
    completes, so a cancelled or failed run leaves no partial result behind (spec 02 §5).
    """

    __tablename__ = "auto_jobs"

    session_id: Mapped[str] = mapped_column(
        ForeignKey("backtest_sessions.id", ondelete="CASCADE"), primary_key=True
    )
    state: Mapped[str] = mapped_column(String(12), index=True)  # QUEUED RUNNING COMPLETED ...
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    #: Replay time the run has reached; progress is measured on the session's period.
    progress_utc_ms: Mapped[int] = mapped_column(BigInteger)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    #: Identifies the worker that claimed the run, so only it can report on it.
    worker_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    heartbeat_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    queued_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SignalIntent(Base):
    """What the execution policy did with one strategy signal in an automatic backtest:
    an order, or a refusal with its reason. Every signal has exactly one row."""

    __tablename__ = "signal_intents"
    __table_args__ = (
        UniqueConstraint("session_id", "signal_id", name="uq_signal_intent_session_signal"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("backtest_sessions.id", ondelete="CASCADE"), index=True
    )
    signal_id: Mapped[str] = mapped_column(String(96))
    at_utc_ms: Mapped[int] = mapped_column(BigInteger)
    side: Mapped[str] = mapped_column(String(4))
    outcome: Mapped[str] = mapped_column(String(12))  # ORDER | REJECTED
    order_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason_message: Mapped[str | None] = mapped_column(String(200), nullable=True)
