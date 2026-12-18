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
class RuleSection:
    title: str
    items: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class StrategyParameter:
    name: str
    value: str
    note: str


@dataclass(frozen=True, slots=True)
class StrategyDescriptor:
    id: str
    version: str
    display_name: str
    status: StrategyStatus
    summary: str
    rules_ref: str
    #: The client's own words, kept verbatim so the interpretation can be checked against them.
    original_text: tuple[str, ...] = ()
    rules: tuple[RuleSection, ...] = ()
    parameters: tuple[StrategyParameter, ...] = ()
    #: False until the detection algorithm for this version is implemented and tested.
    engine_ready: bool = False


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
        original_text=(
            "底底高，突破前低，突破前高",
            "頂頂低，突破前高，突破前低",
            "先錨定某時間框架（例如 1H），走出底底高突破前低時，進入 30m 確認是否出現 CHoCH。",
        ),
        rules=(
            RuleSection(
                "共通定義",
                (
                    "Swing 高低點：比前後各 2 根 K 線都高（或都低）才成立，相等不算；"
                    "要等右側第 2 根收線後才確認。",
                    "突破：以收盤價穿越為準，影線單獨穿越不算，剛好碰到也不算。",
                    "只使用當下已經收線的 K 線與已確認的高低點，不讀取之後的行情。",
                    "多空各自獨立，同方向同時間只保留一個等待中的 setup，新的會取代舊的。",
                    "setup 建立後最多等待 10 根主週期收線，第 10 根收線即到期。",
                ),
            ),
            RuleSection(
                "做多候選",
                (
                    "主週期最近兩個已確認低點 L1、L2，L2 高於 L1（底底高），"
                    "且 L2 之後有一個已確認高點 H。",
                    "主週期收盤首次向下穿越 L2，建立做多候選 setup（突破前低）。",
                    "等待期間若收盤向上穿越 H，只記錄為事件，不是進場必要條件（突破前高）。",
                    "setup 建立之後，次週期最近兩個高點與兩個低點都在下降，"
                    "收盤向上穿越最近的較低高點，即為 CHoCH，產生做多訊號。",
                    "訊號附上當時最近已確認的低點，可作為結構停損的參考。",
                ),
            ),
            RuleSection(
                "做空候選（鏡像）",
                (
                    "主週期最近兩個已確認高點 H1、H2，H2 低於 H1（頂頂低），"
                    "且 H2 之後有一個已確認低點 L。",
                    "主週期收盤首次向上穿越 H2，建立做空候選 setup（突破前高）。",
                    "等待期間若收盤向下穿越 L，只記錄為事件，不是進場必要條件（突破前低）。",
                    "setup 建立之後，次週期最近兩個高點與兩個低點都在上升，"
                    "收盤向下穿越最近的較高低點，即為 CHoCH，產生做空訊號。",
                    "訊號附上當時最近已確認的高點，可作為結構停損的參考。",
                ),
            ),
        ),
        parameters=(
            StrategyParameter(
                "主週期／次週期", "1H／30m", "建立回測時可選，次週期必須小於主週期。"
            ),
            StrategyParameter("Swing 左右根數", "2／2", "此版本固定。"),
            StrategyParameter("突破判定", "收盤價穿越", "此版本固定，影線不算。"),
            StrategyParameter("setup 等待上限", "10 根主週期 K 線", "此版本固定。"),
            StrategyParameter(
                "暖機 K 線", "最多 100 根", "起日之前的歷史，只用來累積結構，不產生交易。"
            ),
        ),
        engine_ready=True,
    ),
)


def list_strategies() -> tuple[StrategyDescriptor, ...]:
    return _STRATEGIES


def get_strategy(strategy_id: str, version: str) -> StrategyDescriptor | None:
    for strategy in _STRATEGIES:
        if strategy.id == strategy_id and strategy.version == version:
            return strategy
    return None
