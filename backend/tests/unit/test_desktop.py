"""Desktop launcher: where files live, the single-instance check, and a real start-up."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from app import desktop, paths

BACKEND = Path(__file__).resolve().parents[2]


def test_source_run_keeps_everything_in_the_repository() -> None:
    assert not paths.is_packaged()
    assert paths.bundle_root() == BACKEND
    assert paths.default_data_dir() == BACKEND.parent / "data"
    assert paths.default_frontend_dist() == BACKEND.parent / "frontend" / "dist"


def test_packaged_program_reads_the_bundle_and_writes_to_the_user_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    bundle = tmp_path / "bundle"
    profile = tmp_path / "profile"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(profile))

    assert paths.is_packaged()
    assert paths.bundle_root() == bundle
    assert paths.default_frontend_dist() == bundle / "frontend_dist"
    assert paths.default_data_dir() == profile / "Tactovyn"


def test_packaged_program_without_a_profile_variable_uses_the_home_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    assert paths.default_data_dir() == tmp_path / ".local" / "share" / "Tactovyn"


def test_free_port_can_be_bound() -> None:
    port = desktop.free_port()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((desktop.HOST, port))


def test_nothing_answers_on_a_closed_port() -> None:
    assert not desktop.answers(f"http://{desktop.HOST}:{desktop.free_port()}/healthz", 0.2)


@pytest.mark.parametrize("content", [None, "", "not json", "{}", '{"port": "x"}', "[1]"])
def test_no_running_instance_without_a_usable_marker(tmp_path: Path, content: str | None) -> None:
    if content is not None:
        (tmp_path / desktop.INSTANCE_FILE).write_text(content)
    assert desktop.running_instance(tmp_path) is None


def test_marker_left_by_a_crashed_program_is_not_a_running_instance(tmp_path: Path) -> None:
    marker = {"port": desktop.free_port(), "pid": 1}
    (tmp_path / desktop.INSTANCE_FILE).write_text(json.dumps(marker))
    assert desktop.running_instance(tmp_path) is None


def test_environment_defaults_do_not_replace_what_the_user_set(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("TACTOVYN_DATA_DIR", raising=False)
    monkeypatch.setenv("TACTOVYN_MARKET_DATA_DIR", "D:/ticks")
    data_dir = tmp_path / "new" / "Tactovyn"

    desktop.prepare_environment(data_dir)

    assert data_dir.is_dir()
    assert os.environ["TACTOVYN_DATA_DIR"] == str(data_dir)
    assert os.environ["TACTOVYN_MARKET_DATA_DIR"] == "D:/ticks"


def test_smoke_run_starts_the_program_and_backtests_generated_data(tmp_path: Path) -> None:
    """The real launcher in its own process: seed, serve, run an automatic backtest, read
    its report. A second start finds the first one's data and still passes."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("TACTOVYN_")}
    command = [
        sys.executable,
        "-m",
        "app.desktop",
        "--smoke",
        "--seed",
        "--data-dir",
        str(tmp_path),
    ]

    for _ in range(2):
        done = subprocess.run(command, cwd=BACKEND, env=env, capture_output=True, text=True)
        assert done.returncode == 0, done.stdout + done.stderr
        checks = json.loads((tmp_path / desktop.SMOKE_FILE).read_text(encoding="utf-8"))
        assert checks == {
            "healthz": True,
            "page": True,
            "strategies": True,
            "datasets": True,
            "download": True,
            "bars": True,
            "auto_run": True,
            "report": True,
            "rr": True,
        }
    assert (tmp_path / "logs" / desktop.LOG_FILE).is_file()
    assert not (tmp_path / desktop.INSTANCE_FILE).exists()
