"""Every registered strategy runs through the same interface."""

from __future__ import annotations

import pytest

from app.domain.strategy import registry, runners
from app.domain.strategy.events import StrategyEvent
from app.domain.strategy.mtf_structure_choch.v0_1_0 import MtfStructureChoch
from app.domain.strategy.registry import (
    InvalidStrategyParams,
    OptionChoice,
    StrategyDescriptor,
    StrategyOption,
)
from app.domain.strategy.runner import RunnerSettings
from tests.unit.test_strategy_v0_1_0 import (
    CHOCH,
    FALLING,
    H1,
    LONG_ANCHOR,
    M30,
    flat,
    to_bars,
)

FAR = 10**15


def settings(anchor: str, confirm: str, **params: str) -> RunnerSettings:
    return RunnerSettings(anchor, confirm, -1, FAR, params)


def test_every_runnable_strategy_is_bound_to_an_algorithm_and_the_reverse() -> None:
    assert runners.unbound_descriptors() == []
    for strategy in registry.list_strategies():
        assert runners.is_runnable(strategy.id, strategy.version) == strategy.engine_ready


def test_each_strategy_reads_the_timeframes_its_description_says() -> None:
    for strategy in registry.list_strategies():
        params = strategy.resolve_params(None) or {}
        runner = runners.build_runner(
            strategy.id, strategy.version, settings("1H", "30m", **params), None
        )
        # The timeframes the user chooses come first; a one-timeframe strategy may read
        # smaller ones of its own choosing after it.
        if strategy.timeframe_count == 2:
            assert runner.feeds == ("1H", "30m")
        assert runner.feeds[0] == "1H"
        # A fresh strategy has seen nothing, and its state can be saved and restored.
        assert runner.warming_up()
        assert runner.waiting_setups() == [] and runner.pending_swings() == []
        again = runners.build_runner(
            strategy.id, strategy.version, settings("1H", "30m", **params), runner.state_json()
        )
        assert again.state_json() == runner.state_json()


def test_an_unknown_version_cannot_be_built() -> None:
    with pytest.raises(LookupError):
        runners.build_runner("smc_v1", "9.9.9", settings("1H", "30m"), None)


def test_the_released_mtf_rules_are_unchanged_behind_the_common_interface() -> None:
    anchor = to_bars(LONG_ANCHOR, H1)
    confirm = to_bars(flat(200, 14) + FALLING + CHOCH, M30)
    feed = [(bar.close_utc_ms, 0, bar) for bar in anchor]
    feed += [(bar.close_utc_ms, 1, bar) for bar in confirm]
    feed.sort(key=lambda item: item[:2])

    direct = MtfStructureChoch(
        anchor_timeframe="1H", confirm_timeframe="30m", start_utc_ms=-1, end_exclusive_utc_ms=FAR
    )
    runner = runners.build_runner("mtf_structure_choch", "0.1.0", settings("1H", "30m"), None)
    assert runner.feeds == ("1H", "30m")
    expected: list[StrategyEvent] = []
    reported: list[StrategyEvent] = []
    for _, role, bar in feed:
        expected += direct.on_anchor_bar(bar) if role == 0 else direct.on_confirm_bar(bar)
        reported += runner.on_bar("1H" if role == 0 else "30m", bar)
    assert reported == expected
    assert "SIGNAL_READY" in {e.type for e in reported}
    assert runner.state_json() == direct.state.to_json()
    with pytest.raises(ValueError):
        runner.on_bar("5m", anchor[0])


def test_options_take_defaults_and_refuse_what_is_not_offered() -> None:
    with_options = StrategyDescriptor(
        id="example",
        version="0.0.1",
        display_name="Example",
        status="PROVISIONAL",
        summary="",
        rules_ref="",
        options=(
            StrategyOption(
                name="size",
                label="Size",
                choices=(OptionChoice("1", "small"), OptionChoice("2", "medium")),
                default="2",
            ),
        ),
    )
    mtf = registry.get_strategy("mtf_structure_choch", "0.1.0")
    assert mtf is not None
    assert with_options.resolve_params(None) == {"size": "2"}
    assert with_options.resolve_params({"size": "1"}) == {"size": "1"}
    with pytest.raises(InvalidStrategyParams):
        with_options.resolve_params({"size": "3"})
    with pytest.raises(InvalidStrategyParams):
        with_options.resolve_params({"something_else": "1"})
    # A strategy without options stores none, so its sessions' fingerprints stay as they were.
    assert mtf.resolve_params(None) is None
    with pytest.raises(InvalidStrategyParams):
        mtf.resolve_params({"size": "2"})
