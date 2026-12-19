"""The release build's version stamp, and the promise that an update never changes what a
past backtest was computed with."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from app import build_info
from app.application import updates

BACKEND = Path(__file__).resolve().parents[2]


def _stamp_module():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("stamp", BACKEND / "packaging" / "stamp.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SOURCE = (BACKEND / "app" / "build_info.py").read_text(encoding="utf-8")


def test_the_source_tree_is_a_development_copy_that_never_updates() -> None:
    assert build_info.UPDATE_REPO == ""
    assert updates.parse_version(build_info.VERSION) is not None


def test_a_release_build_carries_its_tag_and_its_update_source() -> None:
    stamped = _stamp_module().stamp(SOURCE, "acme/tactovyn-releases", "v2.10.3")
    scope: dict[str, str] = {}
    exec(stamped, scope)
    assert (scope["VERSION"], scope["UPDATE_REPO"]) == ("2.10.3", "acme/tactovyn-releases")


def test_a_manual_build_keeps_the_version_in_the_file() -> None:
    stamped = _stamp_module().stamp(SOURCE, "acme/tactovyn", None)
    scope: dict[str, str] = {}
    exec(stamped, scope)
    assert (scope["VERSION"], scope["UPDATE_REPO"]) == (build_info.VERSION, "acme/tactovyn")


@pytest.mark.parametrize("tag", ["1.2.3", "v1.2", "v1.2.3-beta", "release"])
def test_a_tag_the_program_would_not_update_to_cannot_be_built_as_a_release(tag: str) -> None:
    with pytest.raises(SystemExit):
        _stamp_module().stamp(SOURCE, "acme/tactovyn", tag)


@pytest.mark.parametrize("repo", ["", "tactovyn", "https://github.com/acme/tactovyn", "a/b/c"])
def test_the_update_source_must_be_a_repository_name(repo: str) -> None:
    with pytest.raises(SystemExit):
        _stamp_module().stamp(SOURCE, repo, "v1.0.0")


#: Every strategy version that has shipped in a released program. Append when a new
#: version ships; never remove or change a line. A backtest stores the version it ran
#: with, so a program update may add versions but must keep every one that records name.
SHIPPED_STRATEGY_VERSIONS = (("mtf_structure_choch", "0.1.0"),)


@pytest.mark.parametrize(("strategy_id", "version"), SHIPPED_STRATEGY_VERSIONS)
def test_every_shipped_strategy_version_is_still_in_the_program(
    strategy_id: str, version: str
) -> None:
    from app.domain.strategy.registry import get_strategy

    found = get_strategy(strategy_id, version)
    assert found is not None, "past backtests name this version; it must stay available"
    assert found.engine_ready
