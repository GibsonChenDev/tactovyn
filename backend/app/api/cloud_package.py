"""The package a desktop program uploads to the cloud report service.

It is the output of the same endpoints the desktop report pages read, so the cloud can
serve those pages without market data. ``build`` runs on the desktop; ``Package`` is
validated again by the cloud, which trusts nothing about its shape.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.routes import auto as auto_routes
from app.api.routes import market as market_routes
from app.api.routes import reports as report_routes
from app.api.routes import strategy as strategy_routes
from app.api.routes import trading as trading_routes
from app.api.schemas import DatasetOut
from app.application.errors import Invalid
from app.build_info import VERSION
from app.infrastructure.db.models import User
from app.infrastructure.marketdata.reader import MarketDataStore

PACKAGE_VERSION = 1
APP_VERSION = VERSION


class Studies(BaseModel):
    SIGNALS: report_routes.StudyOut
    TRADES: report_routes.StudyOut


class CsvFiles(BaseModel):
    trades: str
    rr_signals: str
    rr_trades: str


class Package(BaseModel):
    package_version: Literal[1]
    app_version: str
    report: report_routes.ReportOut
    rr: Studies
    strategy: strategy_routes.StrategyOut
    intents: list[auto_routes.IntentOut]
    trading: trading_routes.TradingResponse
    strategies: list[market_routes.StrategyOut]
    dataset: DatasetOut | None
    csv: CsvFiles

    def check(self) -> None:
        """What the shape alone cannot say: the parts describe one finished backtest."""
        session = self.report.session
        ids = {session.id, self.rr.SIGNALS.session_id, self.rr.TRADES.session_id}
        ids.add(self.trading.session.id)
        if len(ids) != 1:
            raise Invalid("上傳內容不一致：各部分不是同一個回測。", code="PACKAGE_INCONSISTENT")
        if self.rr.SIGNALS.cohort != "SIGNALS" or self.rr.TRADES.cohort != "TRADES":
            raise Invalid("上傳內容不一致：RR 分析的母體不符。", code="PACKAGE_INCONSISTENT")
        if session.mode == "AUTO" and session.state != "COMPLETED":
            raise Invalid("自動回測完成後才能上傳。", code="REPORT_NOT_READY")

    def summary(self) -> dict[str, Any]:
        """What the cloud list shows for this backtest."""
        session, config = self.report.session, self.report.session.config
        p, account = self.report.performance, self.report.account
        return {
            "name": session.name,
            "mode": session.mode,
            "symbol": session.symbol,
            "start_date": str(config.start_date),
            "end_date": str(config.end_date),
            "strategy_id": config.strategy_id,
            "strategy_version": config.strategy_version,
            "strategy_status": config.strategy_status,
            "anchor_timeframe": config.anchor_timeframe,
            "confirm_timeframe": config.confirm_timeframe,
            "provisional": self.report.provisional,
            "as_of_utc_ms": self.report.as_of_utc_ms,
            "currency": account.currency,
            "net_pnl": p.net_pnl,
            "return_pct": p.return_pct,
            "closed": p.closed,
            "win_rate_pct": p.win_rate_pct,
            "max_equity_drawdown_pct": account.max_equity_drawdown_pct,
            "dataset_label": self.dataset.label if self.dataset else session.dataset_id,
            "synthetic": bool(self.dataset and self.dataset.synthetic),
            "config_hash": session.config_hash,
            "dataset_hash": self.dataset.content_hash if self.dataset else None,
            "app_version": self.app_version,
        }


def build(db: Session, store: MarketDataStore, user: User, session_id: str) -> Package:
    """Desktop: collect one backtest's report as the report pages would read it now."""
    report = report_routes.get_report(session_id, db, store, user)
    manifest = store.get_dataset(report.session.dataset_id)
    package = Package(
        package_version=PACKAGE_VERSION,
        app_version=APP_VERSION,
        report=report,
        rr=Studies(
            SIGNALS=report_routes.get_rr(session_id, db, store, user, cohort="SIGNALS"),
            TRADES=report_routes.get_rr(session_id, db, store, user, cohort="TRADES"),
        ),
        strategy=_session_timeframes(strategy_routes.get_strategy(session_id, db, store, user)),
        intents=auto_routes.get_intents(session_id, db, user),
        trading=trading_routes.get_trading(session_id, db, store, user),
        strategies=market_routes.strategies(),
        dataset=DatasetOut.from_manifest(manifest) if manifest else None,
        csv=CsvFiles(
            trades=_text(report_routes.get_trades_csv(session_id, db, store, user)),
            rr_signals=_text(
                report_routes.get_rr_csv(session_id, db, store, user, cohort="SIGNALS")
            ),
            rr_trades=_text(report_routes.get_rr_csv(session_id, db, store, user, cohort="TRADES")),
        ),
    )
    package.check()
    return package


def _session_timeframes(strategy: strategy_routes.StrategyOut) -> strategy_routes.StrategyOut:
    """Only what the strategy found on the timeframes the session was created with. A
    strategy may also work out others for the charts; the report pages have no chart, and
    a year of 5m structure alone is over the size the cloud accepts."""
    own = {strategy.anchor_timeframe, strategy.confirm_timeframe}
    return strategy.model_copy(
        update={
            "timeframes": [name for name in strategy.timeframes if name in own],
            "events": [event for event in strategy.events if event.timeframe in own],
            "pending_swings": [p for p in strategy.pending_swings if p.timeframe in own],
        }
    )


def _text(response: Any) -> str:
    body: bytes = response.body
    return body.decode("utf-8")
