"""API schemas. Prices are decimal strings; times are UTC epoch milliseconds."""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel

from app.domain.market.instrument import InstrumentSpec
from app.infrastructure.marketdata.exness import archive_spans
from app.infrastructure.marketdata.manifest import DatasetManifest, Gap
from app.infrastructure.marketdata.monthly import month_text
from app.infrastructure.marketdata.reader import BarRow


class MonthSpanOut(BaseModel):
    first: str
    last: str


class InstrumentOut(BaseModel):
    symbol: str
    spec_version: str
    verified: bool
    contract_size: str
    pip_size: str
    tick_size: str
    price_digits: int
    volume_min: str
    volume_step: str
    volume_max: str
    quote_currency: str
    #: FOREX, METAL, CRYPTO or FUTURES.
    category: str
    name: str
    default_sl_pips: str
    #: Months Exness has for the symbol, as inclusive YYYY-MM spans up to last month.
    #: Empty where market data cannot be downloaded.
    data_spans: list[MonthSpanOut]

    @classmethod
    def from_spec(cls, spec: InstrumentSpec, today: dt.date) -> InstrumentOut:
        return cls(
            category=spec.category,
            name=spec.name,
            default_sl_pips=format(spec.default_sl_pips, "f"),
            data_spans=[
                MonthSpanOut(first=month_text(first), last=month_text(last))
                for first, last in archive_spans(spec.symbol, (today.year, today.month))
            ],
            symbol=spec.symbol,
            spec_version=spec.version,
            verified=spec.verified,
            contract_size=str(spec.contract_size),
            pip_size=str(spec.pip_size),
            tick_size=str(spec.tick_size),
            price_digits=spec.price_digits,
            volume_min=str(spec.volume_min),
            volume_step=str(spec.volume_step),
            volume_max=str(spec.volume_max),
            quote_currency=spec.quote_currency,
        )


class DatasetOut(BaseModel):
    id: str
    label: str
    symbol: str
    provider: str
    quote_group: str
    synthetic: bool
    permission_status: str
    first_tick_utc_ms: int
    last_tick_utc_ms: int
    bar_calendar: str
    tick_count: int
    unexpected_gap_count: int
    gaps: list[Gap]
    content_hash: str
    notes: list[str]

    @classmethod
    def from_manifest(cls, manifest: DatasetManifest) -> DatasetOut:
        return cls(
            id=manifest.id,
            label=manifest.label,
            symbol=manifest.symbol,
            provider=manifest.provider,
            quote_group=manifest.quote_group,
            synthetic=manifest.synthetic,
            permission_status=manifest.permission_status,
            first_tick_utc_ms=manifest.coverage.first_tick_utc_ms,
            last_tick_utc_ms=manifest.coverage.last_tick_utc_ms,
            bar_calendar=manifest.bar_calendar,
            tick_count=manifest.quality.tick_count,
            unexpected_gap_count=manifest.quality.unexpected_gap_count,
            gaps=manifest.gaps,
            content_hash=manifest.content_hash(),
            notes=manifest.notes,
        )


class BarOut(BaseModel):
    open_utc_ms: int
    close_utc_ms: int
    open: str
    high: str
    low: str
    close: str
    tick_count: int
    status: str

    @classmethod
    def from_row(cls, row: BarRow, spec: InstrumentSpec) -> BarOut:
        return cls(
            open_utc_ms=row.open_utc_ms,
            close_utc_ms=row.close_utc_ms,
            open=str(spec.points_to_price(row.open)),
            high=str(spec.points_to_price(row.high)),
            low=str(spec.points_to_price(row.low)),
            close=str(spec.points_to_price(row.close)),
            tick_count=row.tick_count,
            status=row.status,
        )


class BarsPage(BaseModel):
    dataset_id: str
    timeframe: str
    bars: list[BarOut]
    #: More bars follow in the direction asked for: newer ones after ``after``, else older.
    has_more: bool
    #: The bar still forming at the replay position, when there is one.
    partial: BarOut | None = None
    #: Replay position this page was read at; lets a client line it up with step results.
    cursor_utc_ms: int | None = None
