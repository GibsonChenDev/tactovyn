"""Monthly datasets and the series a backtest reads from them.

Exness publishes one file per symbol and UTC calendar month, so that is also the unit of
storage: each month is downloaded, checked and imported once into its own immutable
dataset (``exness-eurusd-202610``), and every backtest that needs that month shares it.

A backtest spanning several months reads a *series* (``exness-eurusd@202608-202611``):
nothing is copied, the months are read side by side. The series is built so that it is
indistinguishable from importing the same months as one dataset:

* ticks keep their order; ``seq`` is numbered on from the previous month;
* 1m to 1D bars never cross a UTC month, so they are the months' own bars;
* a weekly bar that spans two months is joined from its two halves (first open, last
  close, highest high, lowest low, summed ticks);
* a quote gap across a month boundary is found and classified exactly as the importer
  would, and the bars it overlaps are marked INCOMPLETE.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

import numpy as np

from app.domain.market.timeframe import MS_DAY
from app.infrastructure.marketdata.manifest import (
    Coverage,
    DatasetManifest,
    FileEntry,
    Gap,
    Quality,
)

Month = tuple[int, int]

#: ``<source>-<symbol>`` followed by ``@YYYYMM-YYYYMM``.
_SERIES = re.compile(r"^(?P<prefix>[a-z0-9]+-[a-z0-9]+)@(?P<first>\d{6})-(?P<last>\d{6})$")


def month_text(month: Month) -> str:
    return f"{month[0]}-{month[1]:02d}"


def parse_month_text(text: str) -> Month:
    year, month = text.split("-")
    return int(year), int(month)


def next_month(month: Month) -> Month:
    year, mon = month
    return (year + 1, 1) if mon == 12 else (year, mon + 1)


def add_months(month: Month, count: int) -> Month:
    index = month[0] * 12 + (month[1] - 1) + count
    return index // 12, index % 12 + 1


def month_range(first: Month, last: Month) -> list[Month]:
    """Inclusive list of (year, month) from ``first`` to ``last``."""
    if first > last:
        raise ValueError("first month must not be after last month")
    months = [first]
    while months[-1] < last:
        months.append(next_month(months[-1]))
    return months


def month_of_utc_ms(utc_ms: int) -> Month:
    moment = dt.datetime.fromtimestamp(utc_ms / 1000, tz=dt.UTC)
    return moment.year, moment.month


def month_start_utc_ms(month: Month) -> int:
    return int(dt.datetime(month[0], month[1], 1, tzinfo=dt.UTC).timestamp() * 1000)


def month_dataset_id(prefix: str, month: Month) -> str:
    return f"{prefix}-{month[0]}{month[1]:02d}"


def series_id(prefix: str, first: Month, last: Month) -> str:
    return f"{prefix}@{first[0]}{first[1]:02d}-{last[0]}{last[1]:02d}"


@dataclass(frozen=True, slots=True)
class SeriesRef:
    prefix: str
    first: Month
    last: Month

    @property
    def months(self) -> list[Month]:
        return month_range(self.first, self.last)

    @property
    def part_ids(self) -> list[str]:
        return [month_dataset_id(self.prefix, month) for month in self.months]


def parse_series_id(dataset_id: str) -> SeriesRef | None:
    match = _SERIES.match(dataset_id)
    if match is None:
        return None
    first = (int(match["first"][:4]), int(match["first"][4:]))
    last = (int(match["last"][:4]), int(match["last"][4:]))
    if not (1 <= first[1] <= 12 and 1 <= last[1] <= 12) or first > last:
        return None
    return SeriesRef(match["prefix"], first, last)


def boundary_gaps(parts: list[DatasetManifest], threshold_minutes: float) -> list[Gap]:
    """Gaps between the last tick of one month and the first tick of the next: the only
    gaps a month-by-month import cannot see. Classified by the importer's own rule."""
    from app.domain.market.instrument import trades_around_the_clock
    from app.infrastructure.marketdata.importer import find_gaps  # avoid an import cycle

    gaps: list[Gap] = []
    for before, after in zip(parts, parts[1:], strict=False):
        pair = np.array(
            [before.coverage.last_tick_utc_ms, after.coverage.first_tick_utc_ms], dtype=np.int64
        )
        gaps.extend(
            find_gaps(pair, threshold_minutes, always_open=trades_around_the_clock(before.symbol))
        )
    return gaps


def compose_manifest(series: str, ref: SeriesRef, parts: list[DatasetManifest]) -> DatasetManifest:
    """The manifest of a series, for everything that describes or checks a dataset.

    ``files`` lists every month's files under the month's id, so ``content_hash()`` covers
    all of them and changes if any month changes.
    """
    first, last = parts[0], parts[-1]
    for part in parts[1:]:
        for field in ("symbol", "provider", "instrument_spec_version", "bar_calendar"):
            if getattr(part, field) != getattr(first, field):
                raise ValueError(f"months of {series} differ in {field}")
        if part.synthetic != first.synthetic:
            raise ValueError(f"months of {series} mix real and synthetic data")
    threshold = max(p.quality.gap_threshold_minutes for p in parts)
    seams = boundary_gaps(parts, threshold)
    gaps = sorted([g for p in parts for g in p.gaps] + seams, key=lambda g: g.start_utc_ms)
    quality = Quality(
        tick_count=sum(p.quality.tick_count for p in parts),
        same_timestamp_ticks=sum(p.quality.same_timestamp_ticks for p in parts),
        exact_repeat_rows=sum(p.quality.exact_repeat_rows for p in parts),
        reordered_rows=sum(p.quality.reordered_rows for p in parts),
        float_noise_rows=sum(p.quality.float_noise_rows for p in parts),
        # A median cannot be combined exactly; this is the tick-weighted mean of the months'.
        spread_points_median=round(
            sum(p.quality.spread_points_median * p.quality.tick_count for p in parts)
            / max(1, sum(p.quality.tick_count for p in parts)),
            3,
        ),
        spread_points_p95=max(p.quality.spread_points_p95 for p in parts),
        spread_points_max=max(p.quality.spread_points_max for p in parts),
        unexpected_gap_count=sum(1 for g in gaps if g.kind == "unexpected"),
        gap_threshold_minutes=threshold,
    )
    label_base = first.label.rsplit(" ", 1)[0]
    label = (
        first.label
        if len(parts) == 1
        else f"{label_base} {month_text(ref.first)} – {month_text(ref.last)}"
    )
    return DatasetManifest(
        id=series,
        label=label,
        provider=first.provider,
        quote_group=first.quote_group,
        symbol=first.symbol,
        synthetic=first.synthetic,
        permission_status=first.permission_status,
        coverage=Coverage(
            first_tick_utc_ms=first.coverage.first_tick_utc_ms,
            last_tick_utc_ms=last.coverage.last_tick_utc_ms,
        ),
        source_timezone=first.source_timezone,
        bar_calendar=first.bar_calendar,
        price_basis=first.price_basis,
        instrument_spec_version=first.instrument_spec_version,
        importer_version=",".join(sorted({p.importer_version for p in parts})),
        source_files=[s for p in parts for s in p.source_files],
        files=[
            FileEntry(path=f"{p.id}/{f.path}", sha256=f.sha256, rows=f.rows, bytes=f.bytes)
            for p in parts
            for f in p.files
        ],
        gaps=gaps,
        quality=quality,
        notes=[f"Read from {len(parts)} monthly datasets: {', '.join(p.id for p in parts)}."],
    )


#: A weekly bar can start up to a week before its month and end a week after it.
SPAN_SLACK_MS = 8 * MS_DAY
