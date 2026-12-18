"""Instrument specifications.

Values are common public figures (spec 04 §2) and are NOT verified against the
client's MT5 ``symbol_info``. A verified spec must be registered as a new version.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class InstrumentSpec:
    symbol: str
    version: str
    verified: bool
    contract_size: Decimal
    pip_size: Decimal
    tick_size: Decimal
    price_digits: int
    volume_min: Decimal
    volume_step: Decimal
    volume_max: Decimal
    quote_currency: str
    margin_model: str

    def price_to_points(self, price: Decimal) -> int:
        """Exact conversion to integer tick units; raises if off the tick grid."""
        points = price / self.tick_size
        if points != points.to_integral_value():
            raise ValueError(f"{price} is not on the {self.symbol} tick grid {self.tick_size}")
        return int(points)

    def points_to_price(self, points: int) -> Decimal:
        return (Decimal(points) * self.tick_size).quantize(self.tick_size)


_SPECS: dict[tuple[str, str], InstrumentSpec] = {
    ("EURUSD", "public-v1"): InstrumentSpec(
        symbol="EURUSD",
        version="public-v1",
        verified=False,
        contract_size=Decimal("100000"),
        pip_size=Decimal("0.0001"),
        tick_size=Decimal("0.00001"),
        price_digits=5,
        volume_min=Decimal("0.01"),
        volume_step=Decimal("0.01"),
        volume_max=Decimal("200"),
        quote_currency="USD",
        margin_model="fixed-leverage-usd-quote-v1",
    ),
    ("XAUUSD", "public-v1"): InstrumentSpec(
        symbol="XAUUSD",
        version="public-v1",
        verified=False,
        contract_size=Decimal("100"),
        pip_size=Decimal("0.01"),
        tick_size=Decimal("0.001"),
        price_digits=3,
        volume_min=Decimal("0.01"),
        volume_step=Decimal("0.01"),
        volume_max=Decimal("200"),
        quote_currency="USD",
        margin_model="fixed-leverage-usd-quote-v1",
    ),
}

SUPPORTED_SYMBOLS: tuple[str, ...] = ("EURUSD", "XAUUSD")
DEFAULT_SPEC_VERSION = "public-v1"


def get_instrument(symbol: str, version: str = DEFAULT_SPEC_VERSION) -> InstrumentSpec:
    try:
        return _SPECS[(symbol, version)]
    except KeyError:
        raise KeyError(f"unknown instrument spec {symbol}@{version}") from None


def list_instruments() -> list[InstrumentSpec]:
    return [spec for (_, version), spec in _SPECS.items() if version == DEFAULT_SPEC_VERSION]
