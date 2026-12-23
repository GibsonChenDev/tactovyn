"""Reports: performance, the risk-reward study, trade notes and CSV files.

Figures leave as decimal strings; a figure that does not exist leaves as null and is shown
as N/A, never as zero.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import DbDep, StoreDep, UserDep
from app.api.routes.sessions import SessionOut, session_out
from app.application import reports
from app.domain.analytics import performance as perf
from app.domain.backtesting.engine import money_quantum
from app.domain.market.instrument import InstrumentSpec
from app.infrastructure.db.models import TradeRow
from app.infrastructure.marketdata.reader import MarketDataStore

router = APIRouter(prefix="/api/v1", tags=["reports"])

_CENT = Decimal("0.01")
_TENTH = Decimal("0.1")


def _dec(value: Fraction | None, quantum: Decimal = _CENT) -> str | None:
    if value is None:
        return None
    number = (Decimal(value.numerator) / Decimal(value.denominator)).quantize(
        quantum, rounding=ROUND_HALF_EVEN
    )
    return str(abs(number) if number == 0 else number)  # never "-0.00"


class _Format:
    def __init__(self, spec: InstrumentSpec) -> None:
        self.spec = spec
        self.quantum: Decimal = money_quantum(spec)

    def money(self, units: int | None) -> str | None:
        if units is None:
            return None
        return str((Decimal(units) * self.quantum).quantize(self.quantum))

    def money_mean(self, units: Fraction | None) -> str | None:
        return None if units is None else _dec(units * Fraction(self.quantum), self.quantum)

    def price(self, points: int | None) -> str | None:
        return None if points is None else str(self.spec.points_to_price(points))

    def pips(self, points: int) -> str:
        pips = Decimal(points) * self.spec.tick_size / self.spec.pip_size
        return str(pips.quantize(_TENTH))

    def lots(self, steps: int) -> str:
        return str((Decimal(steps) * self.spec.volume_step).quantize(self.spec.volume_step))


# ------------------------------------------------------------------- performance


class PerformanceOut(BaseModel):
    closed: int
    closed_long: int
    closed_short: int
    wins: int
    losses: int
    flat: int
    open_now: int
    open_at_end: int
    net_pnl: str
    return_pct: str
    gross_profit: str
    gross_loss: str
    win_rate_pct: str | None
    profit_factor: str | None
    profit_factor_na: str | None
    average_pnl: str | None
    average_win: str | None
    average_loss: str | None
    largest_win: str | None
    largest_loss: str | None
    r_count: int
    average_r: str | None
    max_consecutive_sl: int
    max_consecutive_losses: int
    exits_sl: int
    exits_tp: int
    exits_manual: int
    average_holding_ms: float | None
    median_holding_ms: float | None
    average_mfe_r: str | None
    average_mae_r: str | None


class AccountSummaryOut(BaseModel):
    currency: str
    initial_balance: str
    balance: str
    #: Balance plus the unrealised result of trades not closed. Not part of any realised figure.
    equity: str
    unrealized: str
    max_equity_drawdown: str
    max_equity_drawdown_pct: float
    max_balance_drawdown: str
    max_balance_drawdown_pct: float


class CountsOut(BaseModel):
    orders_total: int
    orders_filled: int
    orders_pending: int
    orders_cancelled: int
    orders_expired: int
    signals_total: int
    signals_long: int
    signals_short: int
    signals_ordered: int
    signals_rejected: int
    signals_filled: int
    signals_unfilled: int


class CurvePointOut(BaseModel):
    t: int
    balance: str
    equity: str


class ReportTradeOut(BaseModel):
    id: int
    order_id: int
    source: str
    signal_id: str | None
    setup_id: str | None
    side: str
    state: str
    lots: str
    entry_price: str
    entry_ts_ms: int
    sl_price: str
    tp_price: str
    initial_risk: str | None
    exit_price: str | None
    exit_ts_ms: int | None
    exit_reason: str | None
    pnl: str | None
    pips: str | None
    r_multiple: str | None
    holding_ms: int | None
    mfe_pips: str
    mae_pips: str
    mfe_r: str | None
    mae_r: str | None
    end_price: str | None
    end_unrealized_pnl: str | None
    note: str | None


class ComparableOut(BaseModel):
    id: str
    name: str
    mode: str
    closed: int
    net_pnl: str
    return_pct: str
    win_rate_pct: str | None
    max_consecutive_sl: int
    max_equity_drawdown_pct: float


class ReportOut(BaseModel):
    report_version: str
    session: SessionOut
    provisional: bool
    as_of_utc_ms: int
    account: AccountSummaryOut
    performance: PerformanceOut
    counts: CountsOut
    equity_curve: list[CurvePointOut]
    trades: list[ReportTradeOut]
    comparable: list[ComparableOut]


def _performance(p: perf.Performance, fmt: _Format) -> PerformanceOut:
    return PerformanceOut(
        closed=p.closed,
        closed_long=p.closed_long,
        closed_short=p.closed_short,
        wins=p.wins,
        losses=p.losses,
        flat=p.flat,
        open_now=p.open_now,
        open_at_end=p.open_at_end,
        net_pnl=fmt.money(p.net_pnl_units) or "0",
        return_pct=_dec(p.return_pct) or "0",
        gross_profit=fmt.money(p.gross_profit_units) or "0",
        gross_loss=fmt.money(p.gross_loss_units) or "0",
        win_rate_pct=_dec(None if p.win_rate is None else p.win_rate * 100, _TENTH),
        profit_factor=_dec(p.profit_factor),
        profit_factor_na=p.profit_factor_na,
        average_pnl=fmt.money_mean(p.average_pnl_units),
        average_win=fmt.money_mean(p.average_win_units),
        average_loss=fmt.money_mean(p.average_loss_units),
        largest_win=fmt.money(p.largest_win_units),
        largest_loss=fmt.money(p.largest_loss_units),
        r_count=p.r_count,
        average_r=_dec(p.average_r),
        max_consecutive_sl=p.max_consecutive_sl,
        max_consecutive_losses=p.max_consecutive_losses,
        exits_sl=p.exits_sl,
        exits_tp=p.exits_tp,
        exits_manual=p.exits_manual,
        average_holding_ms=p.average_holding_ms,
        median_holding_ms=p.median_holding_ms,
        average_mfe_r=_dec(p.average_mfe_r),
        average_mae_r=_dec(p.average_mae_r),
    )


def _report_trade(row: TradeRow, report: reports.Report, fmt: _Format) -> ReportTradeOut:
    fact = reports.trade_fact(row)
    order = report.orders.get(row.order_seq)
    signal_id = order.signal_id if order else None
    has_risk = row.risk_valid and row.initial_risk_units > 0
    pips = None
    if row.exit_points is not None:
        pips = fmt.pips((row.exit_points - row.entry_points) * fact.direction)

    def in_r(points: int) -> str | None:
        if not has_risk:
            return None
        return _dec(Fraction(points * row.lot_steps, row.initial_risk_units))

    return ReportTradeOut(
        id=row.seq,
        order_id=row.order_seq,
        source=order.source if order else "MANUAL",
        signal_id=signal_id,
        setup_id=report.setups.get(signal_id) if signal_id else None,
        side=row.side,
        state=row.state,
        lots=fmt.lots(row.lot_steps),
        entry_price=fmt.price(row.entry_points) or "",
        entry_ts_ms=row.entry_ts_ms,
        sl_price=fmt.price(row.sl_points) or "",
        tp_price=fmt.price(row.tp_points) or "",
        initial_risk=fmt.money(row.initial_risk_units) if row.risk_valid else None,
        exit_price=fmt.price(row.exit_points),
        exit_ts_ms=row.exit_ts_ms,
        exit_reason=row.exit_reason,
        pnl=fmt.money(row.pnl_units),
        pips=pips,
        r_multiple=_dec(fact.r_multiple),
        holding_ms=None if row.exit_ts_ms is None else row.exit_ts_ms - row.entry_ts_ms,
        mfe_pips=fmt.pips(fact.mfe_points),
        mae_pips=fmt.pips(fact.mae_points),
        mfe_r=in_r(fact.mfe_points),
        mae_r=in_r(fact.mae_points),
        end_price=fmt.price(row.end_points),
        end_unrealized_pnl=fmt.money(row.end_unrealized_units),
        note=row.note,
    )


def _report_out(report: reports.Report, store: MarketDataStore) -> ReportOut:
    fmt = _Format(report.spec)
    account = report.engine.account
    p = report.performance
    oc, sc = report.order_counts, report.signal_counts
    return ReportOut(
        report_version=reports.REPORT_VERSION,
        session=session_out(report.session, store),
        provisional=report.provisional,
        as_of_utc_ms=report.as_of_utc_ms,
        account=AccountSummaryOut(
            currency=report.spec.quote_currency,
            initial_balance=fmt.money(p.initial_balance_units) or "0",
            balance=fmt.money(account.balance_units) or "0",
            equity=fmt.money(report.equity_units) or "0",
            unrealized=fmt.money(report.unrealized_units) or "0",
            max_equity_drawdown=fmt.money(account.max_equity_dd_units) or "0",
            max_equity_drawdown_pct=account.max_equity_dd_pct,
            max_balance_drawdown=fmt.money(account.max_balance_dd_units) or "0",
            max_balance_drawdown_pct=account.max_balance_dd_pct,
        ),
        performance=_performance(p, fmt),
        counts=CountsOut(
            orders_total=oc.total,
            orders_filled=oc.filled,
            orders_pending=oc.pending,
            orders_cancelled=oc.cancelled,
            orders_expired=oc.expired,
            signals_total=sc.total,
            signals_long=sc.long,
            signals_short=sc.short,
            signals_ordered=sc.ordered,
            signals_rejected=sc.rejected,
            signals_filled=sc.filled,
            signals_unfilled=sc.unfilled,
        ),
        equity_curve=[
            CurvePointOut(
                t=point.ts_utc_ms,
                balance=fmt.money(point.balance_units) or "0",
                equity=fmt.money(point.equity_units) or "0",
            )
            for point in report.curve
        ],
        trades=[_report_trade(row, report, fmt) for row in report.trades],
        comparable=[
            ComparableOut(
                id=c.session.id,
                name=c.session.name,
                mode=c.session.mode,
                closed=c.performance.closed,
                net_pnl=fmt.money(c.performance.net_pnl_units) or "0",
                return_pct=_dec(c.performance.return_pct) or "0",
                win_rate_pct=_dec(
                    None if c.performance.win_rate is None else c.performance.win_rate * 100,
                    _TENTH,
                ),
                max_consecutive_sl=c.performance.max_consecutive_sl,
                max_equity_drawdown_pct=c.max_equity_dd_pct,
            )
            for c in report.comparable
        ],
    )


@router.get("/sessions/{session_id}/report")
def get_report(session_id: str, db: DbDep, store: StoreDep, user: UserDep) -> ReportOut:
    return _report_out(reports.report(db, store, user, session_id), store)


class NoteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(max_length=500)


class NoteOut(BaseModel):
    id: int
    note: str | None


@router.put("/sessions/{session_id}/trades/{trade_id}/note")
def put_trade_note(
    session_id: str, trade_id: int, body: NoteBody, db: DbDep, user: UserDep
) -> NoteOut:
    row = reports.set_trade_note(db, user, session_id, trade_id, body.note)
    return NoteOut(id=row.seq, note=row.note)


class SessionResultOut(BaseModel):
    session_id: str
    closed: int
    net_pnl: str
    return_pct: str


@router.get("/session-results")
def get_session_results(db: DbDep, user: UserDep) -> list[SessionResultOut]:
    out = []
    for result in reports.session_results(db, user):
        out.append(
            SessionResultOut(
                session_id=result.session_id,
                closed=result.closed,
                net_pnl=_Format(result.spec).money(result.net_pnl_units) or "0",
                return_pct=_dec(Fraction(result.net_pnl_units * 100, result.initial_balance_units))
                or "0",
            )
        )
    return out


# ------------------------------------------------------------- risk-reward study


class TargetOut(BaseModel):
    target: str
    hit: int
    stopped: int
    unresolved: int
    hit_rate_pct: str | None
    stop_rate_pct: str | None
    unresolved_rate_pct: str | None
    resolved: int
    #: Hits over finished samples only. Biased towards near targets; never the main figure.
    resolved_hit_rate_pct: str | None
    mean_alternative_r: str | None


class SampleOut(BaseModel):
    key: str
    trade_id: int | None
    signal_id: str | None
    side: str
    entry_ts_ms: int
    entry_price: str
    sl_price: str
    risk_pips: str
    #: R of the actual account trade; null when there is none or it has not completed.
    realized_r: str | None
    max_r_before_stop: str | None
    max_r_before_stop_ts_ms: int | None
    max_r_until_end: str | None
    max_r_until_end_ts_ms: int | None
    #: First touch of the original stop; null when it was never touched in the period.
    stopped_ts_ms: int | None
    status: Literal["STOPPED", "OPEN"]


class ExcludedOut(BaseModel):
    key: str
    trade_id: int | None
    signal_id: str | None
    side: str
    at_utc_ms: int
    reason: str


class StudyOut(BaseModel):
    analysis_version: str
    session_id: str
    cohort: str
    provisional: bool
    start_utc_ms: int
    observed_until_utc_ms: int
    low: str
    high: str
    step: str
    threshold_pct: str
    total: int
    valid: int
    excluded_count: int
    excluded_reasons: dict[str, int]
    unfilled_orders: int
    targets: list[TargetOut]
    largest_target_meeting_threshold: str | None
    best_mean_target: str | None
    best_mean_r: str | None
    samples: list[SampleOut]
    excluded: list[ExcludedOut]


def _rate(part: int, whole: int) -> str | None:
    return _dec(Fraction(part * 100, whole), _TENTH) if whole else None


def _sample_out(row: reports.StudyRow, fmt: _Format) -> SampleOut:
    result, sample, trade = row.result, row.result.sample, row.trade
    realized = reports.trade_fact(trade).r_multiple if trade is not None else None
    return SampleOut(
        key=sample.key,
        trade_id=trade.seq if trade else None,
        signal_id=row.signal_id,
        side=sample.side,
        entry_ts_ms=sample.entry_ts_ms,
        entry_price=fmt.price(sample.entry_points) or "",
        sl_price=fmt.price(sample.sl_points) or "",
        risk_pips=fmt.pips(sample.risk_points),
        realized_r=_dec(realized),
        max_r_before_stop=_dec(result.max_r_before_stop),
        max_r_before_stop_ts_ms=result.max_r_before_stop_ts_ms,
        max_r_until_end=_dec(result.max_r_until_end),
        max_r_until_end_ts_ms=result.max_r_until_end_ts_ms,
        stopped_ts_ms=result.stopped_ts_ms,
        status="STOPPED" if result.stopped_ts_ms is not None else "OPEN",
    )


def _study_out(study: reports.Study) -> StudyOut:
    fmt = _Format(study.spec)
    reasons: dict[str, int] = {}
    for item in study.excluded:
        reasons[item.reason] = reasons.get(item.reason, 0) + 1
    grid = study.grid
    return StudyOut(
        analysis_version=reports.RR_ANALYSIS_VERSION,
        session_id=study.session.id,
        cohort=study.cohort,
        provisional=study.provisional,
        start_utc_ms=study.config.start_utc_ms,
        observed_until_utc_ms=study.observed_until_utc_ms,
        low=_dec(grid.low) or "",
        high=_dec(grid.high) or "",
        step=_dec(grid.step) or "",
        threshold_pct=_dec(grid.threshold * 100, _TENTH) or "",
        total=study.total,
        valid=len(study.rows),
        excluded_count=len(study.excluded),
        excluded_reasons=reasons,
        unfilled_orders=study.unfilled_orders,
        targets=[
            TargetOut(
                target=_dec(row.target) or "",
                hit=row.hit,
                stopped=row.stopped,
                unresolved=row.unresolved,
                hit_rate_pct=_rate(row.hit, row.total),
                stop_rate_pct=_rate(row.stopped, row.total),
                unresolved_rate_pct=_rate(row.unresolved, row.total),
                resolved=row.resolved,
                resolved_hit_rate_pct=_rate(row.hit, row.resolved),
                mean_alternative_r=_dec(row.mean_alternative_r),
            )
            for row in study.targets
        ],
        largest_target_meeting_threshold=_dec(study.largest_target_meeting),
        best_mean_target=_dec(study.best_mean.target) if study.best_mean else None,
        best_mean_r=_dec(study.best_mean.mean_alternative_r) if study.best_mean else None,
        samples=[_sample_out(row, fmt) for row in study.rows],
        excluded=[
            ExcludedOut(
                key=item.key,
                trade_id=item.trade_seq,
                signal_id=item.signal_id,
                side=item.side,
                at_utc_ms=item.at_utc_ms,
                reason=item.reason,
            )
            for item in study.excluded
        ],
    )


CohortParam = Annotated[Literal["SIGNALS", "TRADES"], Query()]
RParam = Annotated[Decimal, Query(gt=0, le=1000, max_digits=8, decimal_places=2)]
ThresholdParam = Annotated[Decimal, Query(gt=0, le=100, max_digits=5, decimal_places=1)]


def _grid(low: Decimal, high: Decimal, step: Decimal, threshold: Decimal) -> reports.Grid:
    return reports.Grid(Fraction(low), Fraction(high), Fraction(step), Fraction(threshold) / 100)


@router.get("/sessions/{session_id}/rr")
def get_rr(
    session_id: str,
    db: DbDep,
    store: StoreDep,
    user: UserDep,
    cohort: CohortParam = "SIGNALS",
    low: RParam = Decimal("0.5"),
    high: RParam = Decimal("10"),
    step: RParam = Decimal("0.5"),
    threshold: ThresholdParam = Decimal("50"),
) -> StudyOut:
    grid = _grid(low, high, step, threshold)
    return _study_out(reports.study(db, store, user, session_id, cohort, grid))


# --------------------------------------------------------------------------- CSV


def _local(ms: int | None, zone: ZoneInfo) -> str:
    if ms is None:
        return ""
    return dt.datetime.fromtimestamp(ms / 1000, tz=zone).strftime("%Y-%m-%d %H:%M:%S")


def _utc(ms: int | None) -> str:
    if ms is None:
        return ""
    moment = dt.datetime.fromtimestamp(ms / 1000, tz=dt.UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{ms % 1000:03d}Z"


def _metadata(
    session: SessionOut, kind: str, version: str, as_of: int, provisional: bool
) -> list[list[Any]]:
    config = session.config
    policy = config.execution
    return [
        ["檔案", kind],
        ["報表版本", version],
        ["回測名稱", session.name],
        ["回測 ID", session.id],
        ["模式", "自動" if session.mode == "AUTO" else "人工"],
        ["狀態", "進行中（暫時數字）" if provisional else "已完成"],
        ["商品", config.symbol],
        ["資料集", config.dataset_id],
        ["資料內容雜湊", config.dataset_content_hash],
        ["商品規格版本", config.instrument_spec_version],
        ["期間（含首尾）", f"{config.start_date} ~ {config.end_date}"],
        ["顯示時區", config.display_time_zone],
        [
            "期間 UTC",
            f"{_utc(config.start_utc_ms)} ~ {_utc(config.end_exclusive_utc_ms)}（不含結束）",
        ],
        ["資料截至 UTC", _utc(as_of)],
        ["策略", f"{config.strategy_id} {config.strategy_version}（{config.strategy_status}）"],
        [
            "時間級別",
            # One entry for a one-timeframe strategy, whose two timeframes are the same.
            " / ".join(
                dict.fromkeys([config.anchor_timeframe.value, config.confirm_timeframe.value])
            ),
        ],
        *(
            [["策略設定", "；".join(f"{k}={v}" for k, v in sorted(config.strategy_params.items()))]]
            if config.strategy_params
            else []
        ),
        ["初始資金", str(config.account.initial_balance)],
        ["每筆風險 %", str(config.account.risk_pct)],
        ["槓桿", str(config.account.leverage)],
        ["停損方式", policy.sl_mode],
        ["固定停損 pips", "" if policy.sl_pips is None else str(policy.sl_pips)],
        ["結構停損緩衝 pips", str(policy.sl_buffer_pips)],
        ["目標 RR", str(policy.tp_rr)],
        ["設定雜湊", session.config_hash],
        ["成本假設", "歷史 Bid/Ask 點差；不含手續費、隔夜利息與滑價"],
    ]


def _csv(
    name: str, metadata: list[list[Any]], header: list[str], rows: list[list[Any]]
) -> Response:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerows(metadata)
    writer.writerow([])
    writer.writerow(header)
    writer.writerows([["" if cell is None else cell for cell in row] for row in rows])
    # The byte-order mark lets Excel on a Traditional Chinese Windows read UTF-8.
    return Response(
        content="\ufeff" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


_SIDE = {"BUY": "買", "SELL": "賣"}
_TRADE_STATE = {"OPEN": "持倉中", "CLOSED": "已完成", "OPEN_AT_BACKTEST_END": "期末未平倉"}
_EXIT = {"SL": "停損", "TP": "停利", "MANUAL": "手動平倉"}


@router.get("/sessions/{session_id}/report/trades.csv")
def get_trades_csv(session_id: str, db: DbDep, store: StoreDep, user: UserDep) -> Response:
    out = _report_out(reports.report(db, store, user, session_id), store)
    zone = ZoneInfo(out.session.config.display_time_zone)
    p, a = out.performance, out.account
    metadata = _metadata(
        out.session, "交易明細", out.report_version, out.as_of_utc_ms, out.provisional
    ) + [
        ["已完成交易", p.closed],
        ["未完成（不計入績效）", p.open_now + p.open_at_end],
        ["已實現損益", p.net_pnl],
        ["報酬率 %", p.return_pct],
        ["勝率 %", p.win_rate_pct or "N/A"],
        ["最大連續停損", p.max_consecutive_sl],
        ["最大連續虧損", p.max_consecutive_losses],
        ["獲利因子", p.profit_factor or "N/A"],
        ["平均 R", p.average_r or "N/A"],
        ["最大淨值回撤", f"{a.max_equity_drawdown}（{a.max_equity_drawdown_pct:.2f}%）"],
        ["最大餘額回撤", f"{a.max_balance_drawdown}（{a.max_balance_drawdown_pct:.2f}%）"],
    ]
    header = [
        "編號", "來源", "方向", "狀態", "手數",
        "進場時間", "進場時間 UTC", "進場價", "停損", "停利", "初始風險",
        "出場時間", "出場時間 UTC", "出場價", "出場原因",
        "損益", "pips", "R", "持倉秒數",
        "MFE pips", "MAE pips", "MFE R", "MAE R",
        "期末價", "期末未實現", "訊號 ID", "Setup ID", "備註",
    ]  # fmt: skip
    rows = [
        [
            t.id,
            "策略" if t.source == "AUTO" else "人工",
            _SIDE[t.side],
            _TRADE_STATE.get(t.state, t.state),
            t.lots,
            _local(t.entry_ts_ms, zone),
            _utc(t.entry_ts_ms),
            t.entry_price,
            t.sl_price,
            t.tp_price,
            t.initial_risk,
            _local(t.exit_ts_ms, zone),
            _utc(t.exit_ts_ms),
            t.exit_price,
            _EXIT.get(t.exit_reason or "", t.exit_reason),
            t.pnl,
            t.pips,
            t.r_multiple,
            None if t.holding_ms is None else t.holding_ms // 1000,
            t.mfe_pips,
            t.mae_pips,
            t.mfe_r,
            t.mae_r,
            t.end_price,
            t.end_unrealized_pnl,
            t.signal_id,
            t.setup_id,
            t.note,
        ]  # fmt: skip
        for t in out.trades
    ]
    return _csv(f"tactovyn-trades-{session_id[:8]}.csv", metadata, header, rows)


_EXCLUDED = {
    "NO_FILL_TICK": "訊號後到期末沒有可成交報價",
    "NO_VALID_SL": "沒有有效的停損",
    "INVALID_INITIAL_RISK": "初始風險無效（成交價已越過停損）",
}


@router.get("/sessions/{session_id}/rr.csv")
def get_rr_csv(
    session_id: str,
    db: DbDep,
    store: StoreDep,
    user: UserDep,
    cohort: CohortParam = "SIGNALS",
    low: RParam = Decimal("0.5"),
    high: RParam = Decimal("10"),
    step: RParam = Decimal("0.5"),
    threshold: ThresholdParam = Decimal("50"),
) -> Response:
    study = reports.study(db, store, user, session_id, cohort, _grid(low, high, step, threshold))
    out = _study_out(study)
    session = session_out(study.session, store)
    zone = ZoneInfo(study.config.display_time_zone)
    targets = [row.target for row in study.targets]
    metadata = _metadata(
        session, "RR 分析", out.analysis_version, out.observed_until_utc_ms, out.provisional
    ) + [
        ["母體", "策略訊號（獨立假想進場）" if cohort == "SIGNALS" else "實際成交"],
        ["RR 級距", f"{out.low}R ~ {out.high}R，每 {out.step}R"],
        ["目標觸及率門檻 %", out.threshold_pct],
        ["樣本總數", out.total],
        ["有效樣本", out.valid],
        ["排除樣本", out.excluded_count],
        ["達門檻的最大 RR", out.largest_target_meeting_threshold or "N/A"],
        ["說明", "觸及率分母為全部有效樣本；歷史樣本統計，不代表未來機率。"],
    ]
    table: list[list[Any]] = [
        [],
        [
            "目標 R",
            "先達目標",
            "先到停損",
            "未完成",
            "觸及率 %",
            "停損率 %",
            "未完成率 %",
            "已完成樣本",
            "已完成樣本平均 R",
        ],  # fmt: skip
    ]
    table += [
        [
            f"{t.target}R",
            t.hit,
            t.stopped,
            t.unresolved,
            t.hit_rate_pct or "N/A",
            t.stop_rate_pct or "N/A",
            t.unresolved_rate_pct or "N/A",
            t.resolved,
            t.mean_alternative_r or "N/A",
        ]  # fmt: skip
        for t in out.targets
    ]
    header = [
        "樣本", "交易編號", "訊號 ID", "方向", "狀態",
        "進場時間", "進場時間 UTC", "進場價", "原始停損", "風險 pips",
        "實際 R", "停損前最大 R", "停損前最大 R 時間 UTC",
        "期末前最大 R", "期末前最大 R 時間 UTC", "首次觸及停損 UTC", "排除原因",
    ] + [f"{_dec(target)}R" for target in targets] + [
        f"{_dec(target)}R 時間 UTC" for target in targets
    ]  # fmt: skip
    rows: list[list[Any]] = []
    for sample, row in zip(out.samples, study.rows, strict=True):
        result = row.result
        outcomes = [
            {"HIT": "達標", "STOPPED": "停損", "UNRESOLVED": "未完成"}[result.outcome(target)]
            for target in targets
        ]
        times = [
            _utc(result.hits[target][0]) if target in result.hits else "" for target in targets
        ]
        rows.append(
            [
                sample.key,
                sample.trade_id,
                sample.signal_id,
                _SIDE[sample.side],
                "已觸及原始停損" if sample.status == "STOPPED" else "未觸及原始停損",
                _local(sample.entry_ts_ms, zone),
                _utc(sample.entry_ts_ms),
                sample.entry_price,
                sample.sl_price,
                sample.risk_pips,
                sample.realized_r,
                sample.max_r_before_stop,
                _utc(sample.max_r_before_stop_ts_ms),
                sample.max_r_until_end,
                _utc(sample.max_r_until_end_ts_ms),
                _utc(sample.stopped_ts_ms),
                "",
                *outcomes,
                *times,
            ]  # fmt: skip
        )
    for item in out.excluded:
        rows.append(
            [
                item.key,
                item.trade_id,
                item.signal_id,
                _SIDE[item.side],
                "排除",
                _local(item.at_utc_ms, zone),
                _utc(item.at_utc_ms),
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                _EXCLUDED.get(item.reason, item.reason),
            ]  # fmt: skip
        )
    return _csv(
        f"tactovyn-rr-{cohort.lower()}-{session_id[:8]}.csv", metadata + table, header, rows
    )
