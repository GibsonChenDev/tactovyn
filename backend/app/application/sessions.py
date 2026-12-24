"""Backtest session use cases: create, list, read, and the user's drawings."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application.errors import Conflict, Invalid, NotFound
from app.domain.backtesting.config import (
    DatasetPart,
    ExecutionPolicy,
    SessionConfig,
    SessionRequest,
    date_range_utc_ms,
    local_date_of,
)
from app.domain.backtesting.policy import PolicyRejected, check_policy
from app.domain.market.instrument import SUPPORTED_SYMBOLS, get_instrument
from app.domain.market.timeframe import BAR_CALENDAR_ID, MS_DAY, MS_HOUR, Timeframe
from app.domain.strategy.registry import (
    DEFAULT_WARMUP_BARS,
    InvalidStrategyParams,
    StrategyDescriptor,
    get_strategy,
)
from app.infrastructure.db.models import AutoJob, BacktestSession, SessionDrawings, User
from app.infrastructure.marketdata.exness import archive_spans, span_of
from app.infrastructure.marketdata.manifest import DatasetManifest
from app.infrastructure.marketdata.monthly import (
    Month,
    add_months,
    month_dataset_id,
    month_of_utc_ms,
    month_range,
    month_text,
    parse_series_id,
    series_id,
)
from app.infrastructure.marketdata.reader import BarRow, MarketDataStore

if TYPE_CHECKING:
    from sqlalchemy.orm import sessionmaker

    from app.application.market_data import MonthFetcher

log = logging.getLogger(__name__)

#: Months before the start month fetched for warm-up, at most. A 1D anchor needs about
#: five for 100 bars; a 1W anchor would need two years and gets six months (the notice
#: says so).
MAX_WARMUP_MONTHS = 6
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


def exness_prefix(symbol: str) -> str:
    return f"exness-{symbol.lower()}"


def spans_text(symbol: str, today_month: Month) -> str:
    """ "2021-10 至 2024-07、2025-10 至 2026-11": the months Exness has for ``symbol``."""
    return "、".join(
        f"{month_text(first)} 至 {month_text(last)}"
        for first, last in archive_spans(symbol, today_month)
    )


def strategy_of(config: SessionConfig) -> StrategyDescriptor | None:
    return get_strategy(config.strategy_id, config.strategy_version)


def warmup_bars(config: SessionConfig) -> int:
    """Closed bars of each timeframe the session's strategy reads before the start."""
    strategy = strategy_of(config)
    return strategy.warmup_bars if strategy else DEFAULT_WARMUP_BARS


def gives_signals(config: SessionConfig) -> bool:
    """False when the session's strategy only marks structure."""
    strategy = strategy_of(config)
    return strategy.gives_signals if strategy else True


def any_timeframe(config: SessionConfig) -> bool:
    """True when the session's strategy can describe charts of other timeframes too."""
    strategy = strategy_of(config)
    return strategy is not None and strategy.any_timeframe


def strategy_timeframes(config: SessionConfig) -> list[tuple[str, Timeframe]]:
    """The timeframes the session's strategy reads, with the role of each."""
    strategy = strategy_of(config)
    if strategy is not None and strategy.timeframe_count == 1:
        return [("anchor", config.anchor_timeframe)]
    return [("anchor", config.anchor_timeframe), ("confirm", config.confirm_timeframe)]


def warmup_span_ms(
    anchor: Timeframe, bars: int = DEFAULT_WARMUP_BARS, hours_at_least: int = 0
) -> int:
    """Calendar time that holds about ``bars`` closed anchor bars, with a few days to
    spare for holidays. Markets trade five days in seven; weekly bars do not care."""
    span = bars * anchor.duration_ms
    if anchor is not Timeframe.W1:
        span = span * 7 // 5
    span = max(span, hours_at_least * MS_HOUR * 7 // 5)
    return span + 4 * MS_DAY


def plan_months(
    start_utc_ms: int,
    end_exclusive_utc_ms: int,
    anchor: Timeframe,
    first_available: Month,
    warmup: int = DEFAULT_WARMUP_BARS,
    warmup_hours_at_least: int = 0,
) -> list[Month]:
    """Every UTC month a backtest reads: its warm-up, then its period."""
    start_month = month_of_utc_ms(start_utc_ms)
    first = max(
        month_of_utc_ms(start_utc_ms - warmup_span_ms(anchor, warmup, warmup_hours_at_least)),
        add_months(start_month, -MAX_WARMUP_MONTHS),
        first_available,
    )
    return month_range(min(first, start_month), month_of_utc_ms(end_exclusive_utc_ms - 1))


def fetch_order(months: list[Month], start_month: Month) -> list[Month]:
    """The start month first, then the warm-up nearest first, then the rest in order: what
    a replay needs first comes first."""
    before = [m for m in months if m < start_month]
    after = [m for m in months if m > start_month]
    return [start_month, *reversed(before), *after]


def build_config(
    request: SessionRequest,
    store: MarketDataStore,
    *,
    today: dt.date | None = None,
) -> SessionConfig:
    """Validate a request against the data that exists or can be fetched, and freeze it."""
    strategy = get_strategy(request.strategy_id, request.strategy_version)
    if strategy is None:
        raise Invalid("找不到這個策略版本。", code="STRATEGY_NOT_FOUND")
    try:
        strategy_params = strategy.resolve_params(request.strategy_params)
    except InvalidStrategyParams as refused:
        raise Invalid(f"策略設定不正確：{refused}。", code="STRATEGY_PARAMS_INVALID") from None
    # A one-timeframe strategy has no second timeframe to choose; both are stored alike.
    confirm_timeframe = (
        request.anchor_timeframe if strategy.timeframe_count == 1 else request.confirm_timeframe
    )
    zone = request.display_time_zone
    start_ms, end_exclusive_ms = date_range_utc_ms(request.start_date, request.end_date, zone)

    manifest: DatasetManifest | None
    if request.dataset_id is not None:
        manifest = store.get_dataset(request.dataset_id)
        if manifest is None:
            raise Invalid("找不到這個資料集。", code="DATASET_NOT_FOUND")
        if manifest.symbol != request.symbol:
            raise Invalid("資料集與商品不一致。", code="DATASET_SYMBOL_MISMATCH")
        first_day = local_date_of(manifest.coverage.first_tick_utc_ms, zone)
        last_day = local_date_of(manifest.coverage.last_tick_utc_ms, zone)
        if request.start_date < first_day or request.end_date > last_day:
            raise Invalid(
                f"日期超出資料範圍（{first_day:%Y-%m-%d} 至 {last_day:%Y-%m-%d}）。",
                code="DATE_OUT_OF_COVERAGE",
            )
        dataset_id = manifest.id
        spec_version, calendar = manifest.instrument_spec_version, manifest.bar_calendar
    else:
        if request.symbol not in SUPPORTED_SYMBOLS:
            raise Invalid(f"不支援的商品：{request.symbol}。", code="UNSUPPORTED_SYMBOL")
        today = today or dt.datetime.now(dt.UTC).date()
        this_month = (today.year, today.month)
        first_month, last_month = month_of_utc_ms(start_ms), month_of_utc_ms(end_exclusive_ms - 1)
        if last_month >= this_month:
            raise Invalid(
                "Exness 只提供已經結束的月份，迄日請選到上個月底為止。", code="MONTH_NOT_COMPLETE"
            )
        span = span_of(request.symbol, first_month, this_month)
        if span is None or last_month > span[1]:
            raise Invalid(
                f"{request.symbol} 在這段期間沒有完整的 Exness 資料。"
                f"可以回測的期間：{spans_text(request.symbol, this_month)}。",
                code="DATE_OUTSIDE_ARCHIVE",
            )
        # The warm-up stops at the start of the span: there is nothing before it to read.
        months = plan_months(
            start_ms,
            end_exclusive_ms,
            request.anchor_timeframe,
            span[0],
            strategy.warmup_bars,
            strategy.warmup_hours_at_least,
        )
        dataset_id = series_id(exness_prefix(request.symbol), months[0], months[-1])
        manifest = store.get_dataset(dataset_id)
        spec_version = get_instrument(request.symbol).version
        calendar = BAR_CALENDAR_ID

    execution = request.execution or ExecutionPolicy(
        sl_mode="FIXED_PIPS", sl_pips=get_instrument(request.symbol).default_sl_pips
    )
    try:
        check_policy(execution, get_instrument(request.symbol, spec_version))
    except PolicyRejected as refused:
        raise Invalid(refused.message, code=refused.code) from None
    config = SessionConfig(
        mode=request.mode,
        symbol=request.symbol,
        dataset_id=dataset_id,
        dataset_content_hash=None,
        instrument_spec_version=spec_version,
        bar_calendar=calendar,
        start_date=request.start_date,
        end_date=request.end_date,
        display_time_zone=zone,
        start_utc_ms=start_ms,
        end_exclusive_utc_ms=end_exclusive_ms,
        strategy_id=strategy.id,
        strategy_version=strategy.version,
        strategy_status=strategy.status,
        anchor_timeframe=request.anchor_timeframe,
        confirm_timeframe=confirm_timeframe,
        account=request.account,
        execution=execution,
        strategy_params=strategy_params,
    )
    if manifest is not None:
        config = _with_data(config, store, manifest)
    return config


def _with_data(
    config: SessionConfig, store: MarketDataStore, manifest: DatasetManifest
) -> SessionConfig:
    """The configuration with the fingerprint of the data it reads, recorded once."""
    if (manifest.instrument_spec_version, manifest.bar_calendar) != (
        config.instrument_spec_version,
        config.bar_calendar,
    ):
        raise Conflict(
            "下載的行情使用不同的商品規格或 K 線行事曆，無法用於這個回測。",
            code="DATASET_MISMATCH",
        )
    parts = (
        [
            DatasetPart(dataset_id=part.id, content_hash=part.content_hash())
            for part in store.dataset_parts(config.dataset_id)
        ]
        if parse_series_id(config.dataset_id)
        else None
    )
    return config.model_copy(
        update={"dataset_content_hash": manifest.content_hash(), "dataset_parts": parts}
    )


def create_session(
    db: Session,
    store: MarketDataStore,
    owner: User,
    command_id: str,
    request: SessionRequest,
    *,
    fetcher: MonthFetcher | None = None,
) -> BacktestSession:
    """Create a session. Resending the same command returns the original; a different
    payload under the same command id is a conflict (spec 02 §5).

    A session on Exness months whose months are not all here yet is created at once and
    its missing months are queued; it cannot be replayed or run until they arrive."""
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

    config = build_config(request, store, today=fetcher.today() if fetcher else None)
    if not config.data_ready:
        missing = [
            m
            for m in session_months(config)
            if not store.has_dataset(month_dataset_id(exness_prefix(config.symbol), m))
        ]
        if fetcher is None and missing:
            raise Invalid(
                f"這台電腦沒有 {config.symbol} {month_text(missing[0])} 的行情，"
                "而且這裡不能下載行情。",
                code="DATA_NOT_AVAILABLE",
            )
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
    if not config.data_ready and fetcher is not None:
        fetcher.request(config.symbol, _fetch_order(config))
    return session


# ---------------------------------------------------------------- data of a session


def session_months(config: SessionConfig) -> list[Month]:
    """The months a session on monthly data reads; empty for an imported dataset."""
    ref = parse_series_id(config.dataset_id)
    return ref.months if ref else []


def _start_month(config: SessionConfig) -> Month:
    return month_of_utc_ms(config.start_utc_ms)


def _fetch_order(config: SessionConfig) -> list[Month]:
    return fetch_order(session_months(config), _start_month(config))


DataState = Literal["READY", "PENDING", "FAILED"]


@dataclass(frozen=True, slots=True)
class DataStatus:
    state: DataState
    months: int
    months_ready: int
    #: The month being downloaded or imported for this session, if any.
    month: str | None = None
    phase: str | None = None
    bytes_done: int | None = None
    bytes_total: int | None = None
    error: str | None = None


def data_status(
    session: BacktestSession, store: MarketDataStore, fetcher: MonthFetcher | None
) -> DataStatus:
    config = session_config(session)
    months = session_months(config)
    if config.data_ready:
        return DataStatus("READY", len(months) or 1, len(months) or 1)
    prefix = exness_prefix(config.symbol)
    present = [m for m in months if store.has_dataset(month_dataset_id(prefix, m))]
    missing = [m for m in fetch_order(months, _start_month(config)) if m not in present]
    if fetcher is None:
        return DataStatus(
            "FAILED", len(months), len(present), error="這裡不能下載行情，無法補齊缺少的月份。"
        )
    for month in missing:
        failure = fetcher.failure(config.symbol, month)
        if failure is not None:
            return DataStatus(
                "FAILED", len(months), len(present), month=month_text(month), error=failure.error
            )
    for month in missing:
        activity = fetcher.activity(config.symbol, month)
        if activity is not None:
            return DataStatus(
                "PENDING",
                len(months),
                len(present),
                month=month_text(month),
                phase=activity.phase,
                bytes_done=activity.bytes_done,
                bytes_total=activity.bytes_total,
            )
    return DataStatus(
        "PENDING", len(months), len(present), month=month_text(missing[0]) if missing else None
    )


def complete_data(db: Session, store: MarketDataStore, session: BacktestSession) -> bool:
    """Record the fingerprints of a waiting session whose months have all arrived.
    Returns True when the session became ready."""
    config = session_config(session)
    if config.data_ready:
        return False
    manifest = store.get_dataset(config.dataset_id)
    if manifest is None:
        return False
    ready = _with_data(config, store, manifest)
    session.config = ready.model_dump(mode="json")
    session.config_hash = ready.config_hash()
    db.flush()
    return True


def waiting_sessions(db: Session) -> list[BacktestSession]:
    """Sessions whose data has not all arrived, oldest first."""
    return [
        session
        for session in db.scalars(
            select(BacktestSession).order_by(BacktestSession.created_at, BacktestSession.id)
        )
        if session.config.get("dataset_content_hash") is None
    ]


def complete_waiting(sessions: sessionmaker[Session], store: MarketDataStore) -> int:
    """Complete every waiting session whose data is here. Returns how many."""
    with sessions() as db:
        done = 0
        for session in waiting_sessions(db):
            try:
                done += complete_data(db, store, session)
            except Conflict:
                log.exception("session %s cannot use its downloaded data", session.id)
        db.commit()
        return done


def resume_waiting(
    sessions: sessionmaker[Session], store: MarketDataStore, fetcher: MonthFetcher
) -> None:
    """On start: finish what arrived, and queue again what waiting sessions still need."""
    complete_waiting(sessions, store)
    with sessions() as db:
        for session in waiting_sessions(db):
            config = session_config(session)
            fetcher.request(config.symbol, _fetch_order(config))


def retry_data(
    db: Session, store: MarketDataStore, fetcher: MonthFetcher | None, session: BacktestSession
) -> None:
    config = session_config(session)
    if config.data_ready or complete_data(db, store, session):
        return
    if fetcher is None:
        raise Conflict("這裡不能下載行情。", code="DOWNLOAD_UNAVAILABLE")
    fetcher.request(config.symbol, _fetch_order(config), first=True)


def require_data(config: SessionConfig, store: MarketDataStore) -> DatasetManifest:
    """The session's data, or the reason it cannot be read now."""
    if not config.data_ready:
        raise Conflict("這個回測的行情還在下載，完成後就能使用。", code="DATA_NOT_READY")
    manifest = store.get_dataset(config.dataset_id)
    if manifest is None:
        raise NotFound("這個回測使用的資料集已不存在。", code="DATASET_MISSING")
    return manifest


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


def delete_session(db: Session, owner: User, session_id: str) -> None:
    """Remove a backtest with everything recorded for it: orders, trades, equity, the
    strategy's events, drawings and the note that it was uploaded. Market data is shared
    by all backtests and stays. A copy uploaded to the cloud service is not on this
    computer and is not touched."""
    session = get_session(db, owner, session_id)
    job = db.get(AutoJob, session.id)
    if job is not None and job.state in ("QUEUED", "RUNNING"):
        # The worker is writing this backtest's results right now.
        raise Conflict("這筆自動回測正在執行，請等它完成後再刪除。", code="BACKTEST_RUNNING")
    db.delete(session)
    db.commit()


def session_config(session: BacktestSession) -> SessionConfig:
    return SessionConfig.model_validate(session.config)


def session_notices(session: BacktestSession, store: MarketDataStore) -> list[SessionNotice]:
    """Data conditions the user should know about. They never block a session."""
    config = session_config(session)
    notices: list[SessionNotice] = []
    if not config.data_ready:
        return notices  # the data status says what is happening
    manifest = store.get_dataset(config.dataset_id)
    if manifest is None:
        return [SessionNotice("DATASET_MISSING", {"dataset_id": config.dataset_id})]
    if manifest.content_hash() != config.dataset_content_hash:
        notices.append(SessionNotice("DATASET_CHANGED", {"dataset_id": config.dataset_id}))
    target = warmup_bars(config)
    for role, timeframe in strategy_timeframes(config):
        available = store.count_bars_closed_by(config.dataset_id, timeframe, config.start_utc_ms)
        if available < target:
            notices.append(
                SessionNotice(
                    "WARMUP_SHORT",
                    {
                        "role": role,
                        "timeframe": timeframe.value,
                        "available": available,
                        "target": target,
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
    before_utc_ms: int | None = None,
    after_utc_ms: int | None = None,
    limit: int,
) -> list[BarRow]:
    """Bars the session is allowed to see: fully closed by its cursor, never past its end.
    The newest ``limit`` of them, or the first after ``after_utc_ms`` when it is given.

    Bars before the start are the warm-up history and are readable; nothing after the
    cursor is, whatever the caller asks for (spec 02 §6).
    """
    config = session_config(session)
    require_data(config, store)
    visible_until = min(session.cursor_utc_ms, config.end_exclusive_utc_ms)
    if after_utc_ms is not None:
        return store.read_bars_after(
            config.dataset_id,
            timeframe,
            after_utc_ms=after_utc_ms,
            closed_by_utc_ms=visible_until,
            limit=limit,
        )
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
