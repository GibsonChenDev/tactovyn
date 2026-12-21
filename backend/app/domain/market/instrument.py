"""Instrument specifications.

Values are common public figures (spec 04 §2) and are NOT verified against the
client's MT5 ``symbol_info``. A verified spec must be registered as a new version.

Contract size, pip size and volume limits of BTCUSD, ETHUSD, USTEC, US500 and USOIL are
the ones Exness' help centre lists (read 2026-12). It no longer lists XRPUSD, LTCUSD and
SOLUSD; their contract sizes (1 XRP, 1 LTC, 10 SOL) and smallest orders (20, 0.1 and
0.02 lots) are what Exness published earlier, as two independent copies of that table
give them. Those copies cap LTCUSD and SOLUSD at 20 lots, like BTCUSD and ETHUSD then;
Exness has since raised those two to 200 and 2000, so the old cap is not applied here.
Position size comes from the risk per trade, so the contract size only changes how many
lots that is, not the money at risk. The tick size of every symbol is the number of
decimals in Exness' tick history.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

#: What the instrument is, for grouping in the interface. USTEC, US500 and USOIL are
#: Exness' contracts on the Nasdaq 100, the S&P 500 and WTI crude, which follow futures.
InstrumentCategory = Literal["FOREX", "METAL", "CRYPTO", "FUTURES"]
CATEGORIES: tuple[InstrumentCategory, ...] = ("FOREX", "METAL", "CRYPTO", "FUTURES")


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
    category: InstrumentCategory
    #: Name shown beside the symbol.
    name: str
    #: Stop distance offered when a backtest is created without one.
    default_sl_pips: Decimal

    def price_to_points(self, price: Decimal) -> int:
        """Exact conversion to integer tick units; raises if off the tick grid."""
        points = price / self.tick_size
        if points != points.to_integral_value():
            raise ValueError(f"{price} is not on the {self.symbol} tick grid {self.tick_size}")
        return int(points)

    def points_to_price(self, points: int) -> Decimal:
        return (Decimal(points) * self.tick_size).quantize(self.tick_size)


def _public(
    symbol: str,
    category: InstrumentCategory,
    name: str,
    *,
    contract_size: str,
    pip_size: str,
    tick_size: str,
    default_sl_pips: str,
    volume_min: str = "0.01",
    volume_max: str = "200",
) -> InstrumentSpec:
    tick = Decimal(tick_size)
    return InstrumentSpec(
        symbol=symbol,
        version="public-v1",
        verified=False,
        contract_size=Decimal(contract_size),
        pip_size=Decimal(pip_size),
        tick_size=tick,
        price_digits=-int(tick.as_tuple().exponent),
        volume_min=Decimal(volume_min),
        volume_step=Decimal("0.01"),
        volume_max=Decimal(volume_max),
        quote_currency="USD",
        margin_model="fixed-leverage-usd-quote-v1",
        category=category,
        name=name,
        default_sl_pips=Decimal(default_sl_pips),
    )


# In the order the interface lists them. The default stops are a starting point a few
# times the usual spread wide, not advice.
_PUBLIC_V1: tuple[InstrumentSpec, ...] = (
    _public(
        "EURUSD",
        "FOREX",
        "歐元／美元",
        contract_size="100000",
        pip_size="0.0001",
        tick_size="0.00001",
        default_sl_pips="30",
    ),
    _public(
        "XAUUSD",
        "METAL",
        "黃金",
        contract_size="100",
        pip_size="0.01",
        tick_size="0.001",
        default_sl_pips="500",
    ),
    _public(
        "BTCUSD",
        "CRYPTO",
        "比特幣",
        contract_size="1",
        pip_size="0.1",
        tick_size="0.01",
        default_sl_pips="5000",
    ),
    _public(
        "ETHUSD",
        "CRYPTO",
        "以太幣",
        contract_size="1",
        pip_size="0.1",
        tick_size="0.01",
        default_sl_pips="200",
        volume_min="0.1",
        volume_max="2000",
    ),
    _public(
        "XRPUSD",
        "CRYPTO",
        "瑞波幣",
        contract_size="1",
        pip_size="0.0001",
        tick_size="0.00001",
        default_sl_pips="300",
        volume_min="20",
        volume_max="200000",
    ),
    _public(
        "LTCUSD",
        "CRYPTO",
        "萊特幣",
        contract_size="1",
        pip_size="0.1",
        tick_size="0.01",
        default_sl_pips="30",
        volume_min="0.1",
        volume_max="2000",
    ),
    _public(
        "SOLUSD",
        "CRYPTO",
        "Solana",
        contract_size="10",
        pip_size="0.001",
        tick_size="0.0001",
        default_sl_pips="2000",
        volume_min="0.02",
        volume_max="2000",
    ),
    _public(
        "USTEC",
        "FUTURES",
        "那斯達克 100 指數",
        contract_size="1",
        pip_size="0.1",
        tick_size="0.01",
        default_sl_pips="1000",
        volume_min="0.05",
        volume_max="500",
    ),
    _public(
        "US500",
        "FUTURES",
        "標普 500 指數",
        contract_size="1",
        pip_size="0.1",
        tick_size="0.01",
        default_sl_pips="300",
        volume_min="0.14",
        volume_max="1000",
    ),
    _public(
        "USOIL",
        "FUTURES",
        "西德州原油",
        contract_size="1000",
        pip_size="0.01",
        tick_size="0.001",
        default_sl_pips="50",
        volume_max="100",
    ),
)

_SPECS: dict[tuple[str, str], InstrumentSpec] = {
    (spec.symbol, spec.version): spec for spec in _PUBLIC_V1
}

SUPPORTED_SYMBOLS: tuple[str, ...] = tuple(spec.symbol for spec in _PUBLIC_V1)
DEFAULT_SPEC_VERSION = "public-v1"


def get_instrument(symbol: str, version: str = DEFAULT_SPEC_VERSION) -> InstrumentSpec:
    try:
        return _SPECS[(symbol, version)]
    except KeyError:
        raise KeyError(f"unknown instrument spec {symbol}@{version}") from None


def list_instruments() -> list[InstrumentSpec]:
    return [spec for (_, version), spec in _SPECS.items() if version == DEFAULT_SPEC_VERSION]


def trades_around_the_clock(symbol: str) -> bool:
    """Cryptocurrencies have no weekend and no daily break, so any pause in their quotes
    is a hole in the data. Unknown symbols are treated like the markets that close."""
    spec = _SPECS.get((symbol, DEFAULT_SPEC_VERSION))
    return spec is not None and spec.category == "CRYPTO"
