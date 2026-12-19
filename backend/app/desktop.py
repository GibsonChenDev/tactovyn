"""Desktop program: the same API and web UI, served to a window on this computer only.

Start-up: pick a free local port, run the API in a background thread, wait until it
answers, then open the window. Closing the window stops the program. Nothing listens on
the network: the server binds to 127.0.0.1.

``--smoke`` starts everything except the window, checks that the API and the page
answer, and exits; the build uses it to prove a bundle works before publishing it.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import logging.handlers
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from app.application import updates
from app.build_info import VERSION
from app.paths import default_data_dir, is_packaged

APP_NAME = "Tactovyn"
HOST = "127.0.0.1"
INSTANCE_FILE = "instance.json"
LOCK_FILE = "instance.lock"
SMOKE_FILE = "smoke.json"
LOG_FILE = "tactovyn.log"
START_TIMEOUT_SECONDS = 60.0
#: Generated data for --smoke --seed: seeded from the first date, backtested on the rest.
SMOKE_DATES = ("2025-03-06", "2025-03-07", "2025-03-10")


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((HOST, 0))
        return int(probe.getsockname()[1])


def answers(url: str, timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return bool(response.status == 200)
    except (urllib.error.URLError, OSError, ValueError):
        return False


def running_instance(data_dir: Path) -> str | None:
    """The address of a copy of the program that is already running, if any."""
    try:
        port = int(json.loads((data_dir / INSTANCE_FILE).read_text())["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    url = f"http://{HOST}:{port}"
    return url if answers(f"{url}/healthz") else None


def hold_instance_lock(data_dir: Path) -> Any | None:
    """Claim to be the one running copy for this data folder. Returns a handle to keep
    for the life of the process (the system releases it when the process ends, however
    it ends), or None when another copy already holds it."""
    data_dir.mkdir(parents=True, exist_ok=True)
    handle = (data_dir / LOCK_FILE).open("a+b")
    try:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def show_running_instance(data_dir: Path, url: str) -> bool:
    """Ask the copy that is already running to bring its window forward."""
    if sys.platform == "win32":
        # Windows lets a program take the foreground only if the one that has it (this
        # process, which the user just started) allows it.
        with contextlib.suppress(Exception):
            import ctypes

            pid = int(json.loads((data_dir / INSTANCE_FILE).read_text())["pid"])
            ctypes.windll.user32.AllowSetForegroundWindow(pid)
    try:
        request = urllib.request.Request(f"{url}/api/v1/app/show", data=b"", method="POST")
        with urllib.request.urlopen(request, timeout=5) as response:
            return bool(response.status == 204)
    except (urllib.error.URLError, OSError, ValueError):
        return False


def defer_to_running_instance(data_dir: Path, wait_seconds: float = 0.0) -> bool:
    """True when another copy is running and has been asked to show itself, so this
    launch has nothing left to do. ``wait_seconds`` covers a copy that is still starting."""
    deadline = time.monotonic() + wait_seconds
    while True:
        existing = running_instance(data_dir)
        if existing is not None:
            if not show_running_instance(data_dir, existing):
                # A copy from before this request existed: show it the old way.
                open_window(existing, owner=False)
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.25)


def prepare_environment(data_dir: Path) -> None:
    """Settings of the desktop program. Values the user set themselves are kept."""
    data_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("TACTOVYN_DATA_DIR", str(data_dir))
    os.environ.setdefault("TACTOVYN_MARKET_DATA_DIR", str(data_dir / "market"))


def log_to_file(data_dir: Path) -> None:
    """A windowed program has no console, so problems are written where support can read
    them: ``logs/tactovyn.log`` in the data folder, at most 3 files of 1 MB."""
    folder = data_dir / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        folder / LOG_FILE, maxBytes=1_000_000, backupCount=2, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)


class Server:
    """The API on a local port, in a thread of this process."""

    def __init__(self, port: int) -> None:
        import uvicorn

        # Importing the module builds the application once, from the environment set above.
        from app.main import app

        self.app = app
        self.port = port
        self.url = f"http://{HOST}:{port}"
        config = uvicorn.Config(app, host=HOST, port=port, log_config=None, workers=1)
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, name="tactovyn-api", daemon=True)

    def start(self, timeout: float = START_TIMEOUT_SECONDS) -> None:
        self._thread.start()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if answers(f"{self.url}/healthz", 0.5):
                return
            if not self._thread.is_alive():
                break
            time.sleep(0.1)
        raise RuntimeError("the local service did not start")

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(10)


def _call(url: str, body: dict[str, Any] | None = None) -> Any:
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if body is not None else {}
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read())


def smoke(server: Server, exercise: bool) -> dict[str, bool]:
    """The bundle works if the API answers and the page is served. With ``exercise``
    (generated data has been seeded) it also runs a short automatic backtest and reads
    its report, which goes through the importer's output, the bar and tick readers, the
    strategy, the engine and the analytics inside the bundle."""
    api = f"{server.url}/api/v1"
    checks = {
        "healthz": answers(f"{server.url}/healthz"),
        "page": answers(f"{server.url}/"),
        "strategies": answers(f"{api}/strategies"),
        "datasets": answers(f"{api}/datasets"),
        "download": answers(f"{api}/data/download"),
    }
    if exercise:
        try:
            dataset = next(d for d in _call(f"{api}/datasets") if d["symbol"] == "EURUSD")
            session = _call(
                f"{api}/sessions",
                {
                    "command_id": f"desktop-smoke-{uuid.uuid4().hex}",
                    "request": {
                        "mode": "AUTO",
                        "symbol": "EURUSD",
                        "dataset_id": dataset["id"],
                        "start_date": SMOKE_DATES[1],
                        "end_date": SMOKE_DATES[2],
                        "strategy_id": "mtf_structure_choch",
                        "strategy_version": "0.1.0",
                        "anchor_timeframe": "15m",
                        "confirm_timeframe": "5m",
                        "execution": {"sl_mode": "FIXED_PIPS", "sl_pips": "8", "tp_rr": "2"},
                    },
                },
            )
            sid = session["id"]
            bars = _call(f"{api}/sessions/{sid}/bars?timeframe=15m")
            _call(f"{api}/sessions/{sid}/run", {})
            deadline = time.monotonic() + 120
            state = "QUEUED"
            while state in ("QUEUED", "RUNNING") and time.monotonic() < deadline:
                time.sleep(0.3)
                state = _call(f"{api}/sessions/{sid}/job")["session"]["state"]
            report = _call(f"{api}/sessions/{sid}/report") if state == "COMPLETED" else {}
            study = _call(f"{api}/sessions/{sid}/rr") if state == "COMPLETED" else {}
            checks["bars"] = bool(bars["bars"])
            checks["auto_run"] = state == "COMPLETED"
            checks["report"] = "performance" in report
            checks["rr"] = len(study.get("targets", [])) == 20
        except Exception as exc:
            checks[f"exercise ({type(exc).__name__}: {exc})"] = False
    return checks


def window_problem() -> str | None:
    """Why this bundle could not show its own window on Windows, or None. Loads what the
    window needs (the .NET bridge and the WebView2 bindings) without opening anything, so
    a build that would silently fall back to the browser is caught before it is published."""
    if sys.platform != "win32":
        return None
    try:
        import clr  # type: ignore[import-not-found]  # noqa: F401
        import webview  # noqa: F401
        from webview.platforms import winforms

        logging.getLogger(__name__).info("window renderer: %s", winforms.renderer)
    except Exception as exc:
        logging.getLogger(__name__).exception("the embedded window cannot be loaded")
        return f"{type(exc).__name__}: {exc}"
    return None


def notify(message: str) -> None:
    """Tell the user something when there is no window yet (and maybe no console)."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, 0x40)  # type: ignore[attr-defined]
    else:
        print(message, file=sys.stderr)


def _never() -> threading.Event:
    return threading.Event()


def bring_forward(window: Any) -> None:
    """Un-minimize the window and put it in front. Never raises: failing to come
    forward must not disturb the running program."""
    with contextlib.suppress(Exception):
        window.restore()
        window.show()
        # Briefly "always on top" is what reliably raises a window on Windows.
        window.on_top = True
        window.on_top = False


def open_window(
    url: str,
    owner: bool = True,
    close: threading.Event | None = None,
    show: threading.Event | None = None,
) -> None:
    """Show the application. Returns when the user closes it. ``close`` closes it from
    the program; ``show`` (set again each time) brings it in front of other windows.
    ``owner`` is false when this process only shows a copy that is already running."""
    close = close or _never()
    show = show or _never()
    if os.environ.get("TACTOVYN_HEADLESS") == "1":
        # No window: serve until asked to stop. For automated checks of the packaged program.
        close.wait()
        return
    try:
        import webview

        window = webview.create_window(APP_NAME, url, width=1440, height=900, min_size=(1024, 700))
        if window is None:
            raise RuntimeError("the window could not be created")
        closed = threading.Event()
        window.events.closed += closed.set

        def close_on_request() -> None:
            # Ends with the window. A thread left waiting here would keep the program
            # alive, invisible, after its window is closed.
            while not closed.is_set():
                if close.wait(0.25):
                    window.destroy()
                    return
                if show.is_set():
                    show.clear()
                    bring_forward(window)

        webview.start(close_on_request)
        return
    except Exception:
        # The reason must reach the log: without it, "why did it open in my browser?"
        # cannot be answered from the user's computer.
        logging.getLogger(__name__).exception("the embedded window failed; using the browser")
    # No embedded window on this computer (for example the WebView2 runtime is missing):
    # use the default browser, and keep a small window whose closing ends the program.
    import tkinter
    import webbrowser

    webbrowser.open(url)
    if not owner:
        return
    root = tkinter.Tk()
    root.title(APP_NAME)
    root.geometry("420x150")
    text = f"{APP_NAME} 已在瀏覽器開啟：\n{url}\n\n關閉這個視窗就會結束程式。"
    tkinter.Label(root, text=text, justify="left", padx=16, pady=16).pack(anchor="w")

    def poll() -> None:
        if close.is_set():
            root.destroy()
            return
        if show.is_set():
            show.clear()
            webbrowser.open(url)
            root.lift()
        root.after(500, poll)

    poll()
    root.mainloop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tactovyn-desktop")
    parser.add_argument("--smoke", action="store_true", help="start, check and exit (no window)")
    parser.add_argument("--seed", action="store_true", help="with --smoke: seed generated data")
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--apply-update", type=Path, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    data_dir: Path = args.data_dir or Path(os.environ.get("TACTOVYN_DATA_DIR", default_data_dir()))
    if args.apply_update is not None:
        return apply_update(args.apply_update, data_dir, keep_data_dir=args.data_dir is not None)
    if not args.smoke and defer_to_running_instance(data_dir):
        return 0
    prepare_environment(data_dir)
    log_to_file(data_dir)
    if args.smoke:
        return run_smoke(data_dir, seed=args.seed)
    # One running copy per data folder: two would share the database and keep the
    # program files in use, which blocks updates. Kept until the process ends.
    lock = hold_instance_lock(data_dir)
    if lock is None:
        # Started twice in quick succession: the other copy is still starting.
        if not defer_to_running_instance(data_dir, wait_seconds=START_TIMEOUT_SECONDS):
            notify(f"{APP_NAME} 已經在執行中。")
        return 0
    if is_packaged() and start_staged_update(data_dir):
        return 0

    server: Server | None = None
    restart = False
    marker = data_dir / INSTANCE_FILE
    try:
        server = Server(free_port())
        server.start()
        info: dict[str, Any] = {"port": server.port, "pid": os.getpid()}
        marker.write_text(json.dumps(info))
        updater: updates.Updater = server.app.state.updater
        open_window(
            server.url, close=updater.restart_requested, show=server.app.state.show_requested
        )
        restart = updater.restart_requested.is_set()
    except Exception as exc:
        logging.getLogger(__name__).exception("start-up failed")
        notify(f"{APP_NAME} 無法啟動：{exc}")
        return 1
    finally:
        if server is not None:
            server.stop()
        with contextlib.suppress(OSError):
            marker.unlink()
    # "Restart now": the service has stopped, so the program files are free to be replaced.
    if restart and is_packaged():
        start_staged_update(data_dir)
    return 0


def start_staged_update(data_dir: Path) -> bool:
    """Hand over to a downloaded newer version, if one is waiting. True means this
    process must exit now so that its files can be replaced."""
    executable = Path(sys.executable)
    staged = updates.staged_update(data_dir, VERSION, executable.name)
    if staged is None:
        return False
    try:
        updates.hand_over(staged, executable.parent, data_dir)
    except OSError:
        logging.getLogger(__name__).exception("could not start the update to %s", staged.version)
        return False
    return True


def apply_update(target_dir: Path, data_dir: Path, keep_data_dir: bool) -> int:
    """Run by the downloaded copy: install this copy over ``target_dir`` and start the
    result. Whatever happens, the user ends up with a running program."""
    data_dir.mkdir(parents=True, exist_ok=True)
    log_to_file(data_dir)
    log = logging.getLogger(__name__)
    executable = Path(sys.executable)
    code = 0
    try:
        updates.install(
            executable.parent, target_dir, executable.name, updates.HANDOVER_TIMEOUT_SECONDS
        )
        log.info("updated %s to %s", target_dir, VERSION)
    except Exception:
        log.exception("update to %s failed; the previous version was kept", VERSION)
        code = 1
    extra = ["--data-dir", str(data_dir)] if keep_data_dir else []
    updates.spawn([str(target_dir / executable.name), *extra])
    return code


def run_smoke(data_dir: Path, seed: bool) -> int:
    """Never opens a window or a dialog. The result is printed and, because a windowed
    Windows program has no output, also written to ``smoke.json`` in the data folder."""
    checks: dict[str, bool] = {}
    server: Server | None = None
    try:
        if seed:
            from app.cli import main as cli_main

            first, _, last = SMOKE_DATES
            if cli_main(["data", "seed-synthetic", "--start", first, "--end", last]) != 0:
                raise RuntimeError("seeding generated data failed")
        server = Server(free_port())
        server.start()
        checks = smoke(server, exercise=seed)
        problem = window_problem()
        checks["window" if problem is None else f"window ({problem})"] = problem is None
    except Exception as exc:
        logging.getLogger(__name__).exception("smoke check failed")
        checks[f"start ({type(exc).__name__}: {exc})"] = False
    finally:
        if server is not None:
            server.stop()
    text = json.dumps(checks, ensure_ascii=False)
    (data_dir / SMOKE_FILE).write_text(text, encoding="utf-8")
    print(text)
    return 0 if checks and all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
