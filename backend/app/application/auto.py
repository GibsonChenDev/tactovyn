"""Automatic backtests: the run itself, and the job that carries it.

A run is the manual replay done by a policy instead of a person. Time moves from one bar
close to the next; the ticks in between go to the same engine through the same function
as a manual step; the bars that closed go to the same strategy; and each signal becomes at
most one market order, submitted at that bar close and filled on the next tick like any
order (spec 04 §1, test T10).

A run works in memory and writes its result in a single transaction when it reaches the
end. A cancelled or failed run therefore leaves nothing behind and can simply be run
again; a partial run can never be mistaken for a result (spec 02 §5, test T11).
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.application import strategy as strategy_app
from app.application import trading
from app.application.errors import Conflict
from app.application.sessions import (
    WARMUP_TARGET_BARS,
    complete_data,
    get_session,
    require_data,
    session_config,
)
from app.domain.backtesting.config import SessionConfig
from app.domain.backtesting.engine import Engine, OrderRejected
from app.domain.backtesting.policy import PolicyRejected, intent_for
from app.domain.market.timeframe import Timeframe
from app.domain.strategy.events import StrategyEvent
from app.infrastructure.db.models import (
    AutoJob,
    BacktestSession,
    SignalIntent,
    StrategyEventRow,
    StrategyStateRow,
    User,
    utcnow,
)
from app.infrastructure.marketdata.reader import BarRow, MarketDataStore

log = logging.getLogger(__name__)

ACTIVE = ("QUEUED", "RUNNING")
#: A running job whose worker has not reported for this long is taken to have died.
HEARTBEAT_TIMEOUT = dt.timedelta(seconds=45)
#: How often a run reports progress and looks for a cancel request.
CHECKPOINT_SECONDS = 0.5

#: A run reads the bars of its period in pieces of this length (see ``simulate``).
RUN_PIECE_MS = 28 * 24 * 3_600_000

#: Called with the replay time reached; returns True when the run must stop.
Checkpoint = Callable[[int], bool]


class RunCancelled(Exception):
    pass


@dataclass(slots=True)
class RunResult:
    engine: Engine
    strategy_state: dict[str, object]
    events: list[StrategyEvent]
    intents: list[SignalIntent] = field(default_factory=list)


def simulate(
    store: MarketDataStore,
    session_id: str,
    config: SessionConfig,
    engine: Engine,
    checkpoint: Checkpoint,
) -> RunResult:
    """Run the whole period in memory. Touches no database."""
    start, end = config.start_utc_ms, config.end_exclusive_utc_ms
    anchor_tf, confirm_tf = config.anchor_timeframe, config.confirm_timeframe
    strategy = strategy_app.build(config, None)

    def history(timeframe: Timeframe) -> list[BarRow]:
        return store.read_bars(
            config.dataset_id,
            timeframe,
            closed_by_utc_ms=start,
            limit=WARMUP_TARGET_BARS,
        )

    events = strategy_app.feed(strategy, history(anchor_tf), history(confirm_tf))

    def period(timeframe: Timeframe, after: int, until: int) -> dict[int, BarRow]:
        rows = store.read_bars_closed_between(
            config.dataset_id,
            timeframe,
            after_utc_ms=after,
            closed_by_utc_ms=until,
        )
        return {row.close_utc_ms: row for row in rows}

    result = RunResult(engine, {}, events)
    clock = start
    last_report = time.monotonic()
    # Bars are read a piece at a time, so a run over years holds no more than a month
    # of them. The pieces only bound memory: every bar close is handled the same way.
    for piece_start in range(start, end, RUN_PIECE_MS):
        piece_end = min(piece_start + RUN_PIECE_MS, end)
        anchor_bars = period(anchor_tf, piece_start, piece_end)
        confirm_bars = period(confirm_tf, piece_start, piece_end)
        for close in sorted(anchor_bars.keys() | confirm_bars.keys()):
            # 1. Everything that happened before this bar close reaches the account.
            trading.feed_ticks(store, config, engine, clock, close)
            clock = close
            # 2. The bars that closed now reach the strategy, the anchor bar first.
            anchor = [anchor_bars[close]] if close in anchor_bars else []
            confirm = [confirm_bars[close]] if close in confirm_bars else []
            reported = strategy_app.feed(strategy, anchor, confirm)
            events += reported
            # 3. Each signal becomes at most one order, on the quote known at this moment.
            for event in reported:
                if event.type == "SIGNAL_READY":
                    engine.account.last_quote = trading.quote_at(store, config, close)
                    result.intents.append(_place(session_id, engine, config, event, close))
            if time.monotonic() - last_report >= CHECKPOINT_SECONDS:
                last_report = time.monotonic()
                if checkpoint(clock):
                    raise RunCancelled
    trading.feed_ticks(store, config, engine, clock, end)
    engine.finish(end)
    engine.account.last_quote = trading.quote_at(store, config, end)
    result.strategy_state = strategy.state.to_json()
    return result


def _place(
    session_id: str, engine: Engine, config: SessionConfig, signal: StrategyEvent, at_ms: int
) -> SignalIntent:
    side = "BUY" if signal.direction == "LONG" else "SELL"
    try:
        intent = intent_for(signal, config.execution, engine.spec)
        order = engine.submit_signal_order(
            at_ms=at_ms,
            side=intent.side,
            stop_distance_points=intent.stop_distance_points,
            sl_points=intent.sl_points,
            rr=intent.rr,
            signal_id=intent.signal_id,
        )
    except (PolicyRejected, OrderRejected) as refused:
        return SignalIntent(
            session_id=session_id,
            signal_id=signal.event_id,
            at_utc_ms=at_ms,
            side=side,
            outcome="REJECTED",
            reason_code=refused.code,
            reason_message=refused.message,
        )
    return SignalIntent(
        session_id=session_id,
        signal_id=signal.event_id,
        at_utc_ms=at_ms,
        side=side,
        outcome="ORDER",
        order_seq=order.seq,
    )


# --------------------------------------------------------------------------- jobs


def _auto_session(db: Session, owner: User, session_id: str) -> BacktestSession:
    session = get_session(db, owner, session_id)
    if session.mode != "AUTO":
        raise Conflict("只有自動回測可以執行。", code="NOT_AN_AUTO_SESSION")
    return session


def get_job(db: Session, owner: User, session_id: str) -> tuple[BacktestSession, AutoJob | None]:
    session = _auto_session(db, owner, session_id)
    return session, db.get(AutoJob, session.id)


def queue_run(
    db: Session, store: MarketDataStore, owner: User, session_id: str
) -> tuple[BacktestSession, AutoJob]:
    """Ask for the session to be run. Asking again while it is queued or running changes
    nothing; a cancelled or failed run is queued again as a new attempt."""
    session = _auto_session(db, owner, session_id)
    complete_data(db, store, session)
    config = session_config(session)
    # A session whose months are still downloading is queued too: the worker leaves it
    # alone until the last month has arrived and its fingerprints are recorded.
    if config.data_ready:
        manifest = require_data(config, store)
        if manifest.content_hash() != config.dataset_content_hash:
            raise Conflict("行情資料在建立回測之後有變動，無法執行。", code="DATASET_CHANGED")
    job = db.get(AutoJob, session.id)
    if job is None:
        job = AutoJob(session_id=session.id, state="QUEUED", progress_utc_ms=config.start_utc_ms)
        db.add(job)
    elif job.state in ACTIVE:
        return session, job
    elif job.state == "COMPLETED":
        raise Conflict("這個回測已經執行完成。要重跑請複製設定建立新的回測。", code="RUN_COMPLETED")
    else:
        job.state = "QUEUED"
        job.attempt += 1
        job.progress_utc_ms = config.start_utc_ms
        job.cancel_requested = False
        job.worker_id = job.heartbeat_at = job.started_at = job.finished_at = None
        job.error_code = job.error_message = None
        job.queued_at = utcnow()
    session.state = "QUEUED"
    db.flush()
    return session, job


def cancel_run(db: Session, owner: User, session_id: str) -> tuple[BacktestSession, AutoJob]:
    session = _auto_session(db, owner, session_id)
    job = db.get(AutoJob, session.id)
    if job is None or job.state not in ACTIVE:
        raise Conflict("目前沒有執行中的工作可以取消。", code="RUN_NOT_ACTIVE")
    # Compare-and-set, so a run that a worker claims at this very moment is not lost.
    cancelled_before_start = db.execute(
        update(AutoJob)
        .where(AutoJob.session_id == session.id, AutoJob.state == "QUEUED")
        .values(state="CANCELLED", finished_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    if cancelled_before_start.rowcount == 1:  # type: ignore[attr-defined]
        session.state = "CANCELLED"
    else:
        db.execute(
            update(AutoJob)
            .where(AutoJob.session_id == session.id, AutoJob.state == "RUNNING")
            .values(cancel_requested=True)
            .execution_options(synchronize_session=False)
        )
    db.flush()
    db.refresh(job)
    return session, job


def list_intents(db: Session, owner: User, session_id: str) -> list[SignalIntent]:
    session = get_session(db, owner, session_id)
    return list(
        db.scalars(
            select(SignalIntent)
            .where(SignalIntent.session_id == session.id)
            .order_by(SignalIntent.at_utc_ms, SignalIntent.id)
        )
    )


# ------------------------------------------------------------------------- worker


class Worker:
    """Runs queued automatic backtests one at a time.

    Claiming is a compare-and-set on the job row, so two workers can never run the same
    job, and everything a worker later writes is conditional on still owning the claim.
    """

    def __init__(self, sessions: sessionmaker[Session], store: MarketDataStore) -> None:
        self._sessions = sessions
        self._store = store
        self.worker_id = str(uuid.uuid4())
        self._stop = threading.Event()

    # -- lifecycle ---------------------------------------------------------------

    def start(self, poll_seconds: float = 0.5) -> threading.Thread:
        def loop() -> None:
            while not self._stop.is_set():
                try:
                    self.fail_abandoned()
                    if not self.run_next():
                        self._stop.wait(poll_seconds)
                except Exception:  # the worker must outlive any one failure
                    log.exception("auto worker iteration failed")
                    self._stop.wait(poll_seconds)

        thread = threading.Thread(target=loop, name="tactovyn-auto-worker", daemon=True)
        thread.start()
        return thread

    def stop(self) -> None:
        self._stop.set()

    # -- claiming ----------------------------------------------------------------

    def fail_abandoned(self, now: dt.datetime | None = None) -> int:
        """Runs whose worker stopped reporting are marked failed, never left 'running'."""
        deadline = (now or utcnow()) - HEARTBEAT_TIMEOUT
        with self._sessions() as db:
            stale = list(
                db.scalars(
                    select(AutoJob).where(
                        AutoJob.state == "RUNNING",
                        AutoJob.worker_id != self.worker_id,
                        (AutoJob.heartbeat_at.is_(None)) | (AutoJob.heartbeat_at < deadline),
                    )
                )
            )
            for job in stale:
                self._finish(
                    db,
                    job.session_id,
                    job.worker_id,
                    "FAILED",
                    "WORKER_STOPPED",
                    "程式在執行途中停止，這次執行沒有完成。可以重新執行。",
                )
            db.commit()
            return len(stale)

    def claim(self) -> str | None:
        """The oldest queued run whose data is all here; runs still waiting for months
        stay queued without holding up the ones behind them."""
        with self._sessions() as db:
            candidate = None
            for session_id in db.scalars(
                select(AutoJob.session_id)
                .where(AutoJob.state == "QUEUED")
                .order_by(AutoJob.queued_at, AutoJob.session_id)
            ):
                session = db.get(BacktestSession, session_id)
                if session is not None and (
                    session_config(session).data_ready or complete_data(db, self._store, session)
                ):
                    candidate = session_id
                    break
            if candidate is None:
                db.commit()  # keep fingerprints recorded on the way
                return None
            now = utcnow()
            claimed = db.execute(
                update(AutoJob)
                .where(AutoJob.session_id == candidate, AutoJob.state == "QUEUED")
                .values(state="RUNNING", worker_id=self.worker_id, started_at=now, heartbeat_at=now)
            )
            if claimed.rowcount != 1:  # type: ignore[attr-defined]
                db.rollback()
                return None  # another worker took it
            db.execute(
                update(BacktestSession)
                .where(BacktestSession.id == candidate)
                .values(state="RUNNING")
            )
            db.commit()
            return candidate

    # -- running -----------------------------------------------------------------

    def run_next(self) -> bool:
        """Claim and run one queued job. Returns False when there was none."""
        session_id = self.claim()
        if session_id is None:
            return False
        try:
            self._run(session_id)
        except RunCancelled:
            self._end(session_id, "CANCELLED", None, None)
        except Exception as error:
            log.exception("automatic backtest %s failed", session_id)
            self._end(session_id, "FAILED", "RUN_ERROR", f"執行時發生錯誤：{type(error).__name__}")
        return True

    def _checkpoint(self, session_id: str, clock_utc_ms: int) -> bool:
        with self._sessions() as db:
            reported = db.execute(
                update(AutoJob)
                .where(
                    AutoJob.session_id == session_id,
                    AutoJob.state == "RUNNING",
                    AutoJob.worker_id == self.worker_id,
                )
                .values(progress_utc_ms=clock_utc_ms, heartbeat_at=utcnow())
            )
            if reported.rowcount != 1:  # type: ignore[attr-defined]
                db.rollback()
                return True  # the claim was lost: stop without writing anything
            cancel = bool(
                db.scalar(select(AutoJob.cancel_requested).where(AutoJob.session_id == session_id))
            )
            db.commit()
            return cancel

    def _run(self, session_id: str) -> None:
        with self._sessions() as db:
            session = db.get(BacktestSession, session_id)
            assert session is not None
            config = session_config(session)
            engine = trading.load_engine(db, self._store, session, config, config.start_utc_ms)
            db.rollback()
        if self._checkpoint(session_id, config.start_utc_ms):
            raise RunCancelled
        result = simulate(
            self._store,
            session_id,
            config,
            engine,
            lambda clock: self._checkpoint(session_id, clock),
        )
        self._store_result(session_id, config, result)

    def _store_result(self, session_id: str, config: SessionConfig, result: RunResult) -> None:
        """The whole result and the COMPLETED state, or nothing."""
        end = config.end_exclusive_utc_ms
        with self._sessions() as db:
            owned = db.execute(
                update(AutoJob)
                .where(
                    AutoJob.session_id == session_id,
                    AutoJob.state == "RUNNING",
                    AutoJob.worker_id == self.worker_id,
                    AutoJob.cancel_requested.is_(False),
                )
                .values(state="COMPLETED", progress_utc_ms=end, finished_at=utcnow())
            )
            if owned.rowcount != 1:  # type: ignore[attr-defined]
                db.rollback()
                raise RunCancelled
            session = db.get(BacktestSession, session_id)
            assert session is not None
            # Looking at a session before running it stores its warm-up structure; the
            # run reports the same events again, so the stored copy is replaced.
            db.execute(delete(StrategyEventRow).where(StrategyEventRow.session_id == session_id))
            db.execute(delete(StrategyStateRow).where(StrategyStateRow.session_id == session_id))
            trading.save_engine(db, session, result.engine)
            db.add_all(strategy_app.event_row(session_id, event) for event in result.events)
            db.add(
                StrategyStateRow(
                    session_id=session_id, fed_until_utc_ms=end, state=result.strategy_state
                )
            )
            db.add_all(result.intents)
            session.cursor_utc_ms = end
            session.state = "COMPLETED"
            session.revision += 1
            db.commit()

    def _end(self, session_id: str, state: str, code: str | None, message: str | None) -> None:
        with self._sessions() as db:
            self._finish(db, session_id, self.worker_id, state, code, message)
            db.commit()

    @staticmethod
    def _finish(
        db: Session,
        session_id: str,
        worker_id: str | None,
        state: str,
        code: str | None,
        message: str | None,
    ) -> None:
        ended = db.execute(
            update(AutoJob)
            .where(
                AutoJob.session_id == session_id,
                AutoJob.state == "RUNNING",
                AutoJob.worker_id == worker_id,
            )
            .values(state=state, error_code=code, error_message=message, finished_at=utcnow())
        )
        if ended.rowcount == 1:  # type: ignore[attr-defined]
            db.execute(
                update(BacktestSession).where(BacktestSession.id == session_id).values(state=state)
            )
