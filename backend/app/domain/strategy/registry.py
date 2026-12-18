"""Strategy registry.

A backtest pins exactly one ``strategy_id + version``. Released versions are
never edited: a rule change ships as a new version so old sessions stay
reproducible (spec 03 §2). The algorithm for each entry lives in its own package
under ``app.domain.strategy``; this module only describes what exists.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

StrategyStatus = Literal["PROVISIONAL", "APPROVED"]


@dataclass(frozen=True, slots=True)
class StrategyDescriptor:
    id: str
    version: str
    display_name: str
    status: StrategyStatus
    summary: str
    rules_ref: str


_STRATEGIES: tuple[StrategyDescriptor, ...] = (
    StrategyDescriptor(
        id="mtf_structure_choch",
        version="0.1.0",
        display_name="MTF Structure CHoCH",
        status="PROVISIONAL",
        summary=(
            "主週期出現「底底高後跌破前低」或「頂頂低後突破前高」，再等次週期 CHoCH 確認。"
            "這是依客戶簡述訂出的暫定候選規則，尚未經客戶校準。"
        ),
        rules_ref="spec 03 §3 (v0.1.0)",
    ),
)


def list_strategies() -> tuple[StrategyDescriptor, ...]:
    return _STRATEGIES


def get_strategy(strategy_id: str, version: str) -> StrategyDescriptor | None:
    for strategy in _STRATEGIES:
        if strategy.id == strategy_id and strategy.version == version:
            return strategy
    return None
