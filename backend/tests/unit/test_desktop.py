"""Desktop launcher: where files live, the single-instance check, and a real start-up."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import types
from pathlib import Path
from typing import Any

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
            "window": True,
        }
    assert (tmp_path / "logs" / desktop.LOG_FILE).is_file()
    assert not (tmp_path / desktop.INSTANCE_FILE).exists()


class _Hook:
    def __init__(self) -> None:
        self.handlers: list[Any] = []

    def __iadd__(self, handler: Any) -> _Hook:
        self.handlers.append(handler)
        return self

    def fire(self) -> None:
        for handler in self.handlers:
            handler()


class _FakeWebview(types.ModuleType):
    """Stands in for the window library: ``start`` runs the helper thread as the real one
    does (not a daemon), then blocks until the window is closed or destroyed."""

    def __init__(self, user_closes: bool, broken: bool = False) -> None:
        super().__init__("webview")
        self.user_closes = user_closes
        self.broken = broken
        self.destroyed = threading.Event()
        self.closed = _Hook()
        self.helper: threading.Thread | None = None

    def create_window(self, *_args: Any, **_kwargs: Any) -> Any:
        if self.broken:
            raise OSError("WebView2 could not be loaded")
        events = types.SimpleNamespace(closed=self.closed)
        return types.SimpleNamespace(events=events, destroy=self.destroyed.set)

    def start(self, func: Any) -> None:
        self.helper = threading.Thread(target=func)
        self.helper.start()
        if not self.user_closes:
            assert self.destroyed.wait(10), "the program never closed its window"
        self.closed.fire()


def test_closing_the_window_leaves_no_thread_that_keeps_the_program_alive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeWebview(user_closes=True)
    monkeypatch.setitem(sys.modules, "webview", fake)
    desktop.open_window("http://127.0.0.1:1", close=threading.Event())
    assert fake.helper is not None
    fake.helper.join(5)
    assert not fake.helper.is_alive()
    assert not fake.destroyed.is_set()


def test_a_restart_request_closes_the_window(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeWebview(user_closes=False)
    monkeypatch.setitem(sys.modules, "webview", fake)
    close = threading.Event()
    threading.Timer(0.2, close.set).start()
    desktop.open_window("http://127.0.0.1:1", close=close)
    assert fake.destroyed.is_set()
    assert fake.helper is not None
    fake.helper.join(5)
    assert not fake.helper.is_alive()


def test_a_window_that_cannot_open_says_why_in_the_log_and_falls_back_to_the_browser(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setitem(sys.modules, "webview", _FakeWebview(user_closes=True, broken=True))
    opened: list[str] = []
    monkeypatch.setitem(sys.modules, "webbrowser", types.SimpleNamespace(open=opened.append))
    monkeypatch.setitem(sys.modules, "tkinter", types.ModuleType("tkinter"))
    with caplog.at_level("ERROR"):
        desktop.open_window("http://127.0.0.1:1", owner=False)
    assert opened == ["http://127.0.0.1:1"]
    assert "WebView2 could not be loaded" in caplog.text


@pytest.mark.skipif(sys.platform == "win32", reason="on Windows the check loads the real window")
def test_the_window_check_applies_to_windows_only() -> None:
    assert desktop.window_problem() is None


def test_only_one_copy_can_hold_a_data_folder(tmp_path: Path) -> None:
    first = desktop.hold_instance_lock(tmp_path)
    assert first is not None
    assert desktop.hold_instance_lock(tmp_path) is None
    # Another data folder is another installation and is not affected.
    other = desktop.hold_instance_lock(tmp_path / "other")
    assert other is not None
    other.close()
    # Released when the holder ends, without any clean-up by the program.
    first.close()
    again = desktop.hold_instance_lock(tmp_path)
    assert again is not None
    again.close()


def test_a_copy_that_was_killed_does_not_block_the_next_start(tmp_path: Path) -> None:
    code = (
        "import sys, time; from pathlib import Path; from app import desktop;"
        "lock = desktop.hold_instance_lock(Path(sys.argv[1]));"
        "print('held', flush=True); time.sleep(60)"
    )
    holder = subprocess.Popen(
        [sys.executable, "-c", code, str(tmp_path)], cwd=BACKEND, stdout=subprocess.PIPE, text=True
    )
    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == "held"
        assert desktop.hold_instance_lock(tmp_path) is None
    finally:
        holder.kill()
        holder.wait(10)
    lock = desktop.hold_instance_lock(tmp_path)
    assert lock is not None
    lock.close()


def test_a_second_launch_asks_the_running_copy_to_show_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    opened: list[str] = []
    monkeypatch.setattr(desktop, "running_instance", lambda _d: "http://127.0.0.1:9")
    monkeypatch.setattr(desktop, "show_running_instance", lambda _d, url: asked.append(url) or True)
    monkeypatch.setattr(desktop, "open_window", lambda url, **_k: opened.append(url))
    assert desktop.defer_to_running_instance(tmp_path) is True
    assert asked == ["http://127.0.0.1:9"]
    assert opened == []  # no second window


def test_a_second_launch_waits_for_a_copy_that_is_still_starting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers = iter([None, None, "http://127.0.0.1:9"])
    monkeypatch.setattr(desktop, "running_instance", lambda _d: next(answers))
    monkeypatch.setattr(desktop, "show_running_instance", lambda _d, _u: True)
    monkeypatch.setattr(desktop.time, "sleep", lambda _s: None)
    assert desktop.defer_to_running_instance(tmp_path, wait_seconds=30) is True
    # Nothing is running and nothing is starting: this launch is the program.
    monkeypatch.setattr(desktop, "running_instance", lambda _d: None)
    assert desktop.defer_to_running_instance(tmp_path) is False


def test_the_window_comes_forward_when_asked_and_keeps_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeWebview(user_closes=False)
    calls: list[str] = []
    real_create = fake.create_window

    def create_window(*args: Any, **kwargs: Any) -> Any:
        window = real_create(*args, **kwargs)
        window.restore = lambda: calls.append("restore")
        window.show = lambda: calls.append("show")
        return window

    fake.create_window = create_window  # type: ignore[method-assign]
    monkeypatch.setitem(sys.modules, "webview", fake)
    close, show = threading.Event(), threading.Event()
    show.set()
    threading.Timer(1.0, close.set).start()
    desktop.open_window("http://127.0.0.1:1", close=close, show=show)
    assert calls == ["restore", "show"]
    assert not show.is_set()  # ready for the next request
