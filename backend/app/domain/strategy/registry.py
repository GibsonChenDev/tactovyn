"""Strategy registry.

A backtest pins exactly one ``strategy_id + version``. Released versions are
never edited: a rule change ships as a new version so old sessions stay
reproducible (spec 03 §2). The algorithm for each entry lives in its own package
under ``app.domain.strategy``; this module only describes what exists.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from app.domain.strategy.smc_v1 import v0_1_0 as smc_v1_v0_1_0

StrategyStatus = Literal["PROVISIONAL", "APPROVED"]
#: Spec 03 §3.1: closed bars of each timeframe read before the start, unless a strategy
#: says otherwise.
DEFAULT_WARMUP_BARS = 100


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
class OptionChoice:
    value: str
    label: str


@dataclass(frozen=True, slots=True)
class StrategyOption:
    """Something the user chooses for this strategy when creating a backtest. The choice
    is frozen in the session's configuration as ``strategy_params[name]``."""

    name: str
    label: str
    choices: tuple[OptionChoice, ...]
    default: str
    note: str = ""


class InvalidStrategyParams(ValueError):
    pass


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
    #: 2: an anchor timeframe and a smaller confirmation timeframe. 1: one timeframe only.
    timeframe_count: Literal[1, 2] = 2
    options: tuple[StrategyOption, ...] = ()
    #: Closed bars of each timeframe the strategy reads before the start date.
    warmup_bars: int = DEFAULT_WARMUP_BARS
    #: Trading hours of history read before the start at least, however small the
    #: session's timeframe: for a strategy that also describes larger timeframes than it.
    warmup_hours_at_least: int = 0
    #: True when the rules need one timeframe only and mean the same on every one, so a
    #: chart of another timeframe than the session's can show its own structure.
    any_timeframe: bool = False
    #: False for a version that only describes structure: an automatic backtest of it
    #: places no order.
    gives_signals: bool = True
    #: True when its signals name their own stop and target, so the session's execution
    #: policy (stop mode, RR) does not apply to its orders.
    own_levels: bool = False

    def resolve_params(self, given: Mapping[str, str] | None) -> dict[str, str] | None:
        """The session's options with defaults filled in; None for a strategy without
        options. Raises InvalidStrategyParams for an unknown option or value."""
        given = given or {}
        known = {option.name for option in self.options}
        unknown = sorted(set(given) - known)
        if unknown:
            raise InvalidStrategyParams(f"unknown option: {', '.join(unknown)}")
        resolved: dict[str, str] = {}
        for option in self.options:
            value = given.get(option.name, option.default)
            if value not in {choice.value for choice in option.choices}:
                raise InvalidStrategyParams(f"{option.name} cannot be {value!r}")
            resolved[option.name] = value
        return resolved or None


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
    StrategyDescriptor(
        id=smc_v1_v0_1_0.STRATEGY_ID,
        version=smc_v1_v0_1_0.VERSION,
        display_name="SMC_v1",
        status="PROVISIONAL",
        summary=(
            "在每個時間框架上各自用 ZigZag 找出波段高點與波段低點，"
            "標出 HH、HL、LH、LL（中間的小波段不標），"
            "再標出 BOS（順著趨勢突破 HH 或跌破 LL）、INVALID BOS（影線穿過又跌回來）、"
            "CHoCH（趨勢翻轉），以及 Liq Sweep 與 IDM（逆勢突破一次之後又順勢 BOS）。"
            "CHoCH 之前的反彈高點（或拉回低點）標 NEW TREND，"
            "每個 IDM 出現時框出訂單塊 OB。"
            "找點與突破的規則都改寫自開源程式，適用期貨、虛擬貨幣、貴金屬與外匯。"
            "這一版只描述結構，不產生訊號，也不會下單。"
        ),
        rules_ref="docs/DECISIONS.md X131–X140, X160, X164, X165, X167, X169–X176 (v0.1.0)",
        original_text=(
            "請先參考不同的開源程式碼，不要從頭到尾自己實作。",
            "在不同的框架可以標示 HH 以及 HL 以及 LH 和 LL，且用線連起來。",
            "我的商品包括期貨、虛擬貨幣、貴金屬等等，所以不能侷限單一市場。",
            "接下來有辦法標示 CHoCH 嗎？一樣先找網路上的資源，不用先想著自己實作。",
        ),
        rules=(
            RuleSection(
                "波段高低點（ZigZag）",
                (
                    "用價格走多遠來分，不數 K 線的根數：從一個低點反彈至少 1.5 倍 ATR，"
                    "那個低點才算；從一個高點拉回至少 1.5 倍 ATR，那個高點才算。",
                    "局部高點是影線比前後各一根 K 線都高的地方，下一根收線就知道。低點鏡像。",
                    "高點與低點必須交替。同一側出現更極端的局部高（低）點時，"
                    "最新的那個點會移過去，不會多一個點。",
                    "1.5 倍 ATR 用前一個點那根 K 線當時的 ATR。",
                    "最新的一個點還可能移動，圖上不標示，任何規則都不使用它。"
                    "等下一個反向的點被接受，它才定案；定案之後不會再修改或消失。",
                    "定案時，點會放在那一段真正的最高（最低）影線上。",
                    "ATR 是同一個時間框架最近 14 根 K 線真實波幅的平均，"
                    "所以同一組設定適用任何商品與時間框架。",
                ),
            ),
            RuleSection(
                "HH、HL、LH、LL",
                (
                    "只標外層的波段：上升趨勢是 HH，以及從它拉回的 HL。"
                    "在突破那個 HH 或跌破那個 HL 之前，兩者中間的小波段都不標，"
                    "也不參與任何判斷。下降趨勢鏡像，是 LL 與 LH。",
                    "趨勢翻轉（CHoCH）之後到第一個 BOS 之前，看的是 NEW TREND 那個點："
                    "沒有超過它的反彈（或拉回）都不標。到了 BOS 的那一根，"
                    "才把這段期間最高的反彈標 LH（向上翻轉是最低的拉回標 HL）。"
                    "這段期間的高點和翻轉前最前面的 HH 比，沒有超過就是 LH（鏡像 HL）。",
                    "每個標出的高點和前一個標出的高點比："
                    "比它高是 HH（頂頂高），否則是 LH（頂頂低）。",
                    "每個標出的低點和前一個標出的低點比："
                    "比它低是 LL（底底低），否則是 HL（底底高）。",
                    "逆著趨勢的點不和前一個點比，和最近兩個 BOS 之間最遠的點比："
                    "上升趨勢的回調低點，沒有低於兩個 BOS 之間最低的影線都是 HL，"
                    "低於它才是 LL。下降趨勢鏡像。",
                    "價格相等時沒有超過前一個點，所以算 LH 或 HL。"
                    "第一個高點與第一個低點沒有可以比較的對象，不標示。",
                ),
            ),
            RuleSection(
                "BOS、INVALID BOS、Liq Sweep、IDM 與 CHoCH",
                (
                    "順著趨勢看的價位是這段趨勢走得最遠的點：上升趨勢的 HH，下降趨勢的 LL。",
                    "逆著趨勢看的價位，上升趨勢是最近兩個 BOS 之間最低的影線，"
                    "下降趨勢是最近兩個 BOS 之間最高的影線。INVALID BOS 不算在內。"
                    "只跌破回調中間的低點（或突破反彈中間的高點）不算突破，"
                    "不會有 Liq Sweep、IDM 與 CHoCH。",
                    "K 線的最高價高於那個高點是向上突破，最低價低於那個低點是向下突破。"
                    "影線穿過就算穿過，剛好碰到不算。順著趨勢的還要看收盤，見下面兩條。",
                    "高低點定案前就已經被穿過的，在定案的那一根 K 線標出。",
                    "順著趨勢突破 HH（或跌破 LL）是 BOS；整段行情的第一次突破也是 BOS。"
                    "收盤就在 HH 上面的，那一根馬上標 BOS。",
                    "只有影線穿過 HH、收盤沒有站上去的，先不標，看後面的 K 線先發生哪一個："
                    "收盤站上 HH，或影線超過那根影線的最高點，就是 BOS；"
                    "收跌的 K 線收盤跌回 HH 下面，就是 INVALID BOS。跌破 LL 鏡像。"
                    "兩種都標在穿過的那一根。",
                    "INVALID BOS 不算突破，趨勢沒有往前走，不會有 Liq Sweep、IDM 與 OB。"
                    "之後收盤站上 HH，或影線超過前面失敗的那根影線，才再看一次；"
                    "那根影線定案成新的 HH 之後，就改看新的 HH。"
                    "還沒看出結果趨勢就先翻轉的，也標 INVALID BOS。",
                    "第一次和趨勢相反的突破先不標，趨勢不變；"
                    "這一波走到的高點定案時照常標 HH（低點標 LL）。",
                    "之後又順著原趨勢 BOS，就在 BOS 的那一根 K 線同時標出 Liq Sweep 與 IDM："
                    "Liq Sweep 是被突破的那個價位的水平線，"
                    "兩個 LL 之間最高的那根影線標 IDM H，取代它的 HH。"
                    "上升趨勢鏡像，兩個 HH 之間最低的影線標 IDM L。"
                    "不必等那個高低點定案：價格已經回到另一邊的新極值，它不會再變。",
                    "這種情況下，影線一穿過這一波開始的那個 LL（或 HH），"
                    "那個 LL（或 HH）就在同一根 K 線定案，不等之後的 K 線。",
                    "沒有 BOS，反而穿過那個 HH（或 LL），就是 CHoCH，趨勢跟著翻轉，"
                    "不會有 Liq Sweep 與 IDM。",
                    "這段趨勢已經有 IDM 的，要先走到最後一個 IDM 外面才有可能 CHoCH："
                    "上升趨勢先跌破 IDM L，留下比 IDM L 低的低點，再跌破那個低點才是 CHoCH。"
                    "低點都還在 IDM L 上面的，再怎麼跌破都不標。下降趨勢鏡像，看 IDM H。"
                    "還沒有 IDM 的趨勢，看兩個 BOS 之間最低（最高）的影線。",
                    "向下的 CHoCH 出現時，被跌破的 LL 和跌破它的 K 線之間最高的影線標 NEW TREND，"
                    "這兩根 K 線不算在內；向上的 CHoCH 標最低的影線。它是新趨勢第一個逆向的價位："
                    "先突破它、再跌破 LL，就在 BOS 的那一根標出 Liq Sweep 與 IDM H；"
                    "只突破它不算翻轉回去。",
                    "CHoCH 之後到第一個 BOS 之前，只看最前面的 HH（向上翻轉看最前面的 LL），"
                    "中間不會再有第二個 CHoCH 與 NEW TREND。突破那個 HH 成立 BOS，"
                    "代表上漲沒有結束，並把一開始被跌破的低點標 Liq Sweep，"
                    "中間最低的影線標 IDM L。",
                    "一段趨勢的起點是前一段趨勢走得最遠的影線。"
                    "已經有過 BOS 的趨勢，逆勢的影線穿過起點時，"
                    "整段走勢都被收回去了，不等第二次突破就是 CHoCH："
                    "水平線從起點畫起，NEW TREND 是中間最遠的那根影線。",
                    "出現新的 BOS 就重新計算。",
                    "每個價位只會被突破一次，同方向的下一次突破要等新的波段點。",
                    "同一根 K 線同時穿過高點與低點時，收漲的 K 線先算向上，收跌的先算向下。",
                    "圖上的水平線從被突破的波段點畫到突破它的那根 K 線。",
                ),
            ),
            RuleSection(
                "訂單塊 OB",
                (
                    "每個 IDM 出現的那一根 K 線框出一個 OB。以 IDM H 為例，IDM L 完全相反。",
                    "取走到 IDM H 的最後一浪：從 IDM H 之前最後一個反向的波段低點，到 IDM H。"
                    "那個低點可以是中間沒有標示的小波段；那一浪內真正最低的影線才是起點。",
                    "在這一浪上拉費波納契，IDM H 是 0%，起點是 100%。0% 到 50% 是 OB。",
                    "有 K 線收盤在框內之後，再有 K 線收盤在框外就結束，從上面或下面離開都算。"
                    "只有影線碰到不算進框，只有影線在框外也不算離開。"
                    "收盤直接超過 IDM 那一側的邊時，不管有沒有進過框都結束。",
                    "出現新的 IDM（不論 H 或 L）時，還在的 OB 也結束，換成新的。"
                    "所以價格沒有進來的 OB 不會一直畫下去，每個時間框架同一時間最多一個 OB。",
                    "結束的 OB 留在圖上，畫到結束的那根 K 線，顏色變淡。",
                    "OB 只標出區域，不是訊號，也不會下單。",
                ),
            ),
            RuleSection(
                "不預知未來",
                (
                    "每個波段點記錄兩個時間：高低點出現的那根 K 線，"
                    "以及它定案的那根 K 線收線的時間。定案之前策略不使用它。",
                    "行情急轉時，價格可能在波段點定案之前就已經穿過它；"
                    "這時突破會記在定案的那一根 K 線上。",
                    "只使用已經收線的 K 線。",
                ),
            ),
            RuleSection(
                "多個時間框架",
                (
                    "1m 到 1W 每個時間框架都有自己的結構，各自用同一套規則獨立計算，互不影響。",
                    "圖表切到哪個時間框架，就顯示那個時間框架自己的結構，"
                    "和建立回測時選哪一個無關。",
                    "每個時間框架只在自己的 K 線收線時更新，還在形成中的 K 線不使用。",
                ),
            ),
        ),
        parameters=(
            StrategyParameter("時間框架", "1H", "建立回測時可選，1m 到 1W 都可以。"),
            StrategyParameter(
                "局部高低點", f"左右各 {smc_v1_v0_1_0.DEPTH} 根 K 線", "此版本固定。"
            ),
            StrategyParameter("最小間距", f"{smc_v1_v0_1_0.BACKSTEP} 根 K 線", "此版本固定。"),
            StrategyParameter("反轉幅度", "1.5 倍 ATR", "此版本固定。"),
            StrategyParameter("ATR 長度", "14 根 K 線", "此版本固定，取真實波幅的簡單平均。"),
            StrategyParameter(
                "突破判定",
                "影線；BOS 看收盤",
                "此版本固定。只有影線穿過的 BOS，等後面的 K 線確認。",
            ),
            StrategyParameter(
                "暖機 K 線",
                f"最多 {smc_v1_v0_1_0.WARMUP_BARS} 根",
                "起日之前的歷史，只用來累積波段。",
            ),
        ),
        engine_ready=True,
        timeframe_count=1,
        warmup_bars=smc_v1_v0_1_0.WARMUP_BARS,
        warmup_hours_at_least=smc_v1_v0_1_0.WARMUP_HOURS_AT_LEAST,
        any_timeframe=True,
        gives_signals=False,
    ),
)


def list_strategies() -> tuple[StrategyDescriptor, ...]:
    return _STRATEGIES


def get_strategy(strategy_id: str, version: str) -> StrategyDescriptor | None:
    for strategy in _STRATEGIES:
        if strategy.id == strategy_id and strategy.version == version:
            return strategy
    return None
