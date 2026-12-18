"""Manual replay: moving a session's clock forward.

The clock only moves forward, always lands on a one-minute boundary, and is the single
limit on what the session may read. A step is defined by the bars of a timeframe, so
"step 1H" from any position ends at the next 1H close; stepping sixty 1m bars across the
same hour ends at the same instant with the same bars (spec 04 §1, test T03).
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application.errors import Conflict, Invalid, NotFound
from app.application.sessions import get_session, session_config
from app.domain.market.timeframe import Timeframe
from app.infrastructure.db.models import BacktestSession, SessionEvent, User
from app.infrastructure.marketdata.reader import BarRow, MarketDataStore

MAX_STEP_COUNT = 500
MAX_VIEW_TIMEFRAMES = 2
ADVANCE = "ADVANCE"


@dataclass(frozen=True, slots=True)
class BarDelta:
    """What became visible on one timeframe because the clock moved."""

    closed: list[BarRow]
    partial: BarRow | None


@dataclass(frozen=True, slots=True)
class AdvanceResult:
    session: BacktestSession
    from_cursor_utc_ms: int
    to_cursor_utc_ms: int
    bars: dict[Timeframe, BarDelta]
    #: True when this command id had already been applied and nothing changed now.
    replayed: bool


def _target_cursor(
    store: MarketDataStore,
    dataset_id: str,
    cursor_utc_ms: int,
    end_exclusive_utc_ms: int,
    unit: Timeframe,
    count: int,
) -> int:
    closes = store.bar_closes_after(dataset_id, unit, cursor_utc_ms, count)
    if len(closes) < count:
        return end_exclusive_utc_ms  # the data runs out before the step does
    return min(closes[-1], end_exclusive_utc_ms)


def _delta(
    store: MarketDataStore,
    dataset_id: str,
    timeframes: list[Timeframe],
    from_utc_ms: int,
    to_utc_ms: int,
) -> dict[Timeframe, BarDelta]:
    return {
        timeframe: BarDelta(
            closed=store.read_bars_closed_between(
                dataset_id, timeframe, after_utc_ms=from_utc_ms, closed_by_utc_ms=to_utc_ms
            ),
            partial=store.read_partial_bar(dataset_id, timeframe, to_utc_ms),
        )
        for timeframe in timeframes
    }


def advance(
    db: Session,
    store: MarketDataStore,
    owner: User,
    session_id: str,
    *,
    command_id: str,
    expected_revision: int,
    unit: Timeframe,
    count: int,
    timeframes: list[Timeframe],
) -> AdvanceResult:
    """Move the clock forward by ``count`` bars of ``unit``.

    Safe to resend: the same ``command_id`` returns the original outcome without moving
    again. ``expected_revision`` rejects a command issued against a stale view, so two
    windows cannot both step the same session from the same position.
    """
    if not 1 <= count <= MAX_STEP_COUNT:
        raise Invalid(f"一次最多前進 {MAX_STEP_COUNT} 根。", code="STEP_COUNT_OUT_OF_RANGE")
    if len(timeframes) > MAX_VIEW_TIMEFRAMES:
        raise Invalid("一次最多查詢兩個週期。", code="TOO_MANY_TIMEFRAMES")
    session = get_session(db, owner, session_id)
    config = session_config(session)
    payload = {"unit": unit.value, "count": count}

    previous = db.scalar(
        select(SessionEvent).where(
            SessionEvent.session_id == session.id, SessionEvent.command_id == command_id
        )
    )
    if previous is not None:
        if previous.type != ADVANCE or {k: previous.payload.get(k) for k in payload} != payload:
            raise Conflict("同一個 command_id 已用於不同的內容。", code="COMMAND_ID_REUSED")
        start, end = int(previous.payload["from"]), previous.cursor_utc_ms
        bars = _delta(store, config.dataset_id, timeframes, start, end)
        return AdvanceResult(session, start, end, bars, replayed=True)

    if session.mode != "MANUAL":
        raise Conflict("只有人工回放可以逐步前進。", code="NOT_A_MANUAL_SESSION")
    if session.state == "COMPLETED":
        raise Conflict("這個回測已經到達迄日。", code="SESSION_COMPLETED")
    manifest = store.get_dataset(config.dataset_id)
    if manifest is None:
        raise NotFound("這個回測使用的資料集已不存在。", code="DATASET_MISSING")
    if manifest.content_hash() != config.dataset_content_hash:
        # Continuing on different data would mix two histories in one result.
        raise Conflict("行情資料在建立回測之後有變動，無法繼續。", code="DATASET_CHANGED")
    if session.revision != expected_revision:
        raise Conflict("回測已在別處前進，請重新載入。", code="REVISION_CONFLICT")

    start = session.cursor_utc_ms
    end = _target_cursor(store, config.dataset_id, start, config.end_exclusive_utc_ms, unit, count)
    state = "COMPLETED" if end >= config.end_exclusive_utc_ms else "PAUSED"

    # Compare-and-set on the revision: of two racing commands exactly one applies.
    applied = db.execute(
        update(BacktestSession)
        .where(BacktestSession.id == session.id, BacktestSession.revision == expected_revision)
        .values(cursor_utc_ms=end, revision=expected_revision + 1, state=state)
        .execution_options(synchronize_session=False)
    )
    if applied.rowcount != 1:  # type: ignore[attr-defined]
        db.rollback()
        raise Conflict("回測已在別處前進，請重新載入。", code="REVISION_CONFLICT")
    last_seq = db.scalar(
        select(func.max(SessionEvent.seq)).where(SessionEvent.session_id == session.id)
    )
    db.add(
        SessionEvent(
            session_id=session.id,
            seq=(last_seq or 0) + 1,
            command_id=command_id,
            type=ADVANCE,
            cursor_utc_ms=end,
            payload={**payload, "from": start},
        )
    )
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise Conflict("回測已在別處前進，請重新載入。", code="REVISION_CONFLICT") from None
    db.refresh(session)
    bars = _delta(store, config.dataset_id, timeframes, start, end)
    return AdvanceResult(session, start, end, bars, replayed=False)
