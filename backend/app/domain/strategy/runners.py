"""Which code runs each registered strategy version.

``registry`` says what exists and how it is described; this module binds each entry to
its algorithm. Released versions stay listed so their sessions keep running.
"""

from __future__ import annotations

from typing import Any

from app.domain.strategy import registry
from app.domain.strategy.mtf_structure_choch import runner as mtf_runner
from app.domain.strategy.mtf_structure_choch import v0_1_0 as mtf_v0_1_0
from app.domain.strategy.runner import RunnerFactory, RunnerSettings, StrategyRunner
from app.domain.strategy.smc_v1 import v0_1_0 as smc_v1_v0_1_0

_FACTORIES: dict[tuple[str, str], RunnerFactory] = {
    (mtf_v0_1_0.STRATEGY_ID, mtf_v0_1_0.VERSION): mtf_runner.MtfStructureChochRunner,
    (smc_v1_v0_1_0.STRATEGY_ID, smc_v1_v0_1_0.VERSION): smc_v1_v0_1_0.SmcV1Structure.create,
}


def is_runnable(strategy_id: str, version: str) -> bool:
    return (strategy_id, version) in _FACTORIES


def build_runner(
    strategy_id: str, version: str, settings: RunnerSettings, state: dict[str, Any] | None
) -> StrategyRunner:
    """A runner for a session, fresh (``state`` None) or continuing from saved state.
    Raises LookupError when the version has no algorithm."""
    factory = _FACTORIES.get((strategy_id, version))
    if factory is None:
        raise LookupError(f"{strategy_id} {version} has no runnable algorithm")
    return factory(settings, state)


def unbound_descriptors() -> list[str]:
    """Registered as ready to run but bound to no algorithm, or the reverse. Empty when
    the two lists agree (checked by a test)."""
    described = {(s.id, s.version) for s in registry.list_strategies() if s.engine_ready}
    return sorted(f"{i}@{v}" for i, v in described ^ set(_FACTORIES))
