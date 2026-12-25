"""A block of structure is worked out from a stretch of bars before it. That stretch has to
reach back to what the rules still remember, however long nothing has happened since."""

from __future__ import annotations

import random

import pytest

from app.application import structure
from app.domain.backtesting.config import AccountConfig, ExecutionPolicy, SessionConfig
from app.domain.market.timeframe import Timeframe
from app.domain.strategy.events import Bar
from app.domain.strategy.smc_v1.v0_1_0 import SmcV1Structure

TF = Timeframe("5m")
STEP = TF.duration_ms
NUMBER = 1000
EDGE = NUMBER * structure.BLOCK_BARS * STEP
#: Bars of a range between the trend and the block.
QUIET = 6000


def closes() -> list[int]:
    """An up trend of 20 legs, a long range inside its last leg, then lower and lower."""
    path = [10_000]
    for _ in range(20):
        path += [path[-1] + 10 * i for i in range(1, 11)]
        path += [path[-1] - 5 * i for i in range(1, 11)]
    low, rng = path[-1], random.Random(5)
    for i in range(QUIET):
        aim = low + 10 + (30 if i // 12 % 2 else 0)
        path.append(path[-1] + max(-4, min(4, aim - path[-1])) + rng.randint(-1, 1))
    for _ in range(20):
        path += [path[-1] - 10 * i for i in range(1, 11)]
        path += [path[-1] + 5 * i for i in range(1, 11)]
    return path


def bars() -> list[Bar]:
    path = closes()
    first = EDGE - (len(path) - 1 - 20 * 20) * STEP
    return [
        Bar(first + i * STEP, first + (i + 1) * STEP, a, max(a, b) + 1, min(a, b) - 1, b)
        for i, (a, b) in enumerate(zip(path, path[1:], strict=False))
    ]


class Store:
    """The two ways ``structure`` reads bars."""

    def __init__(self) -> None:
        self.bars = bars()

    def read_bars(self, _: str, __: Timeframe, *, closed_by_utc_ms: int, limit: int) -> list[Bar]:
        return [b for b in self.bars if b.close_utc_ms <= closed_by_utc_ms][-limit:]

    def read_bars_closed_between(
        self, _: str, __: Timeframe, *, after_utc_ms: int, closed_by_utc_ms: int
    ) -> list[Bar]:
        return [b for b in self.bars if after_utc_ms < b.close_utc_ms <= closed_by_utc_ms]


def config() -> SessionConfig:
    return SessionConfig(
        mode="AUTO",
        symbol="XAUUSD",
        dataset_id="d",
        dataset_content_hash="x",
        instrument_spec_version="1",
        bar_calendar="c",
        start_date="2024-01-01",
        end_date="2024-12-31",
        display_time_zone="Asia/Taipei",
        start_utc_ms=0,
        end_exclusive_utc_ms=EDGE * 2,
        strategy_id="smc_v1",
        strategy_version="0.1.0",
        strategy_status="PROVISIONAL",
        anchor_timeframe="30m",
        confirm_timeframe="30m",
        account=AccountConfig(),
        execution=ExecutionPolicy(sl_pips="10"),
    )


def in_the_block() -> list[str]:
    until = EDGE + structure.BLOCK_BARS * STEP
    events, _ = structure._Blocks().at(Store(), config(), TF, NUMBER, until)  # type: ignore[arg-type]
    return [e.event_id for e in events]


def from_the_start() -> list[str]:
    runner = SmcV1Structure(timeframe=TF.value, start_utc_ms=0)
    found = [e for bar in bars() for e in runner.on_bar(TF.value, bar)]
    return [e.event_id for e in found if e.detected_at_utc_ms > EDGE]


def test_a_block_remembers_a_trend_from_long_before_it() -> None:
    expected = from_the_start()
    assert expected
    assert in_the_block() == expected


def test_a_short_lead_would_not(monkeypatch: pytest.MonkeyPatch) -> None:
    """The bars above are a case where it matters."""
    monkeypatch.setattr(structure, "LEAD_BARS", QUIET // 2)
    assert in_the_block() != from_the_start()
