"""Backtest session configuration: validated once, then frozen for the life of the session.

Nothing here does I/O. Decimal values are carried as strings in JSON so no
precision is lost between the API, the database and the engine.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from decimal import Decimal
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, model_validator

from app.domain.market.timeframe import Timeframe
from app.domain.strategy.registry import get_strategy

DecimalStr = Annotated[Decimal, PlainSerializer(lambda v: format(v, "f"), return_type=str)]

SessionMode = Literal["MANUAL", "AUTO"]
StopLossMode = Literal["FIXED_PIPS", "STRUCTURE"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AccountConfig(_Frozen):
    """Spec 04 §2 defaults. The risk basis is always the realised balance (D05)."""

    initial_balance: DecimalStr = Field(default=Decimal("10000"), gt=0, le=Decimal("1000000000"))
    risk_pct: DecimalStr = Field(default=Decimal("3"), gt=0, le=100)
    leverage: int = Field(default=100, ge=1, le=2000)


class ExecutionPolicy(_Frozen):
    """How a strategy signal becomes an order (spec 03 §4).

    AUTO sessions trade with it. MANUAL sessions keep it only as the research
    policy for the per-signal RR study; it never touches the manual account.
    """

    sl_mode: StopLossMode = "FIXED_PIPS"
    sl_pips: DecimalStr | None = Field(default=None, gt=0, le=100000)
    sl_buffer_pips: DecimalStr = Field(default=Decimal("0"), ge=0, le=100000)
    tp_rr: DecimalStr = Field(default=Decimal("2"), gt=0, le=100)

    @model_validator(mode="after")
    def _fixed_needs_pips(self) -> ExecutionPolicy:
        if self.sl_mode == "FIXED_PIPS" and self.sl_pips is None:
            raise ValueError("sl_pips is required when sl_mode is FIXED_PIPS")
        return self


class SessionRequest(_Frozen):
    """What the user chooses when creating a backtest.

    Without ``dataset_id`` the backtest reads Exness months, which are downloaded first
    when they are not on this computer yet. With it, it reads that imported dataset.
    """

    mode: SessionMode
    symbol: str
    dataset_id: str | None = Field(default=None, min_length=1, max_length=120)
    start_date: dt.date
    end_date: dt.date  # inclusive, in display_time_zone
    display_time_zone: str = "Asia/Taipei"
    strategy_id: str
    strategy_version: str
    #: The strategy's timeframe. A one-timeframe strategy uses only this one.
    anchor_timeframe: Timeframe = Timeframe.H1
    #: Read by two-timeframe strategies only; ignored for the others.
    confirm_timeframe: Timeframe = Timeframe.M30
    #: Choices for the strategy's own options (``StrategyDescriptor.options``). Left-out
    #: options take their defaults.
    strategy_params: dict[str, str] | None = None
    account: AccountConfig = AccountConfig()
    execution: ExecutionPolicy | None = None
    name: str | None = Field(default=None, max_length=80)

    @model_validator(mode="after")
    def _check(self) -> SessionRequest:
        if self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        strategy = get_strategy(self.strategy_id, self.strategy_version)
        one_timeframe = strategy is not None and strategy.timeframe_count == 1
        if not one_timeframe and self.confirm_timeframe.rank >= self.anchor_timeframe.rank:
            raise ValueError("confirm_timeframe must be smaller than anchor_timeframe")
        try:
            ZoneInfo(self.display_time_zone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown time zone: {self.display_time_zone}") from exc
        return self


class DatasetPart(_Frozen):
    """One month a session reads, and the fingerprint of its data when the session began."""

    dataset_id: str
    content_hash: str


#: Fields added after sessions were first stored. Left out of the hash while unset, so the
#: hash of an older session's configuration does not change.
_LATER_FIELDS = ("dataset_parts", "strategy_params")


class SessionConfig(_Frozen):
    """The immutable snapshot stored with a session. Changing anything needs a new session.

    A session on Exness months may be created before all of its months are on this
    computer. Until then ``dataset_content_hash`` is None and nothing may read its data;
    when the last month arrives the fingerprints are recorded, once (see ``sessions``).
    """

    mode: SessionMode
    symbol: str
    dataset_id: str
    dataset_content_hash: str | None
    instrument_spec_version: str
    bar_calendar: str
    start_date: dt.date
    end_date: dt.date
    display_time_zone: str
    start_utc_ms: int
    end_exclusive_utc_ms: int
    strategy_id: str
    strategy_version: str
    strategy_status: str
    #: The strategy's timeframe; for a one-timeframe strategy both are the same.
    anchor_timeframe: Timeframe
    confirm_timeframe: Timeframe
    account: AccountConfig
    execution: ExecutionPolicy
    #: For a session on monthly datasets: each month and its fingerprint, oldest first.
    dataset_parts: list[DatasetPart] | None = None
    #: The strategy's options as chosen, defaults filled in. None when it has none.
    strategy_params: dict[str, str] | None = None

    @property
    def data_ready(self) -> bool:
        return self.dataset_content_hash is not None

    def config_hash(self) -> str:
        data = self.model_dump(mode="json")
        for key in _LATER_FIELDS:
            if data.get(key) is None:
                data.pop(key, None)
        canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()


def local_midnight_utc_ms(date: dt.date, time_zone: str) -> int:
    """UTC instant of 00:00 on ``date`` in ``time_zone``."""
    local = dt.datetime(date.year, date.month, date.day, tzinfo=ZoneInfo(time_zone))
    return int(local.timestamp() * 1000)


def date_range_utc_ms(start: dt.date, end_inclusive: dt.date, time_zone: str) -> tuple[int, int]:
    """Inclusive local dates → half-open UTC ``[start, end_exclusive)`` (spec 02 §4)."""
    return (
        local_midnight_utc_ms(start, time_zone),
        local_midnight_utc_ms(end_inclusive + dt.timedelta(days=1), time_zone),
    )


def local_date_of(utc_ms: int, time_zone: str) -> dt.date:
    return dt.datetime.fromtimestamp(utc_ms / 1000, tz=ZoneInfo(time_zone)).date()
