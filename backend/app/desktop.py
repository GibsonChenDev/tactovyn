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

from app.paths import default_data_dir

APP_NAME = "Tactovyn"
HOST = "127.0.0.1"
INSTANCE_FILE = "instance.json"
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


def notify(message: str) -> None:
    """Tell the user something when there is no window yet (and maybe no console)."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, 0x40)  # type: ignore[attr-defined]
    else:
        print(message, file=sys.stderr)


def open_window(url: str, owner: bool = True) -> None:
    """Show the application. Returns when the user closes it. ``owner`` is false for a
    second launch, which only shows the copy that is already running."""
    with contextlib.suppress(Exception):
        import webview

        webview.create_window(APP_NAME, url, width=1440, height=900, min_size=(1024, 700))
        webview.start()
        return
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
    root.mainloop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tactovyn-desktop")
    parser.add_argument("--smoke", action="store_true", help="start, check and exit (no window)")
    parser.add_argument("--seed", action="store_true", help="with --smoke: seed generated data")
    parser.add_argument("--data-dir", type=Path, default=None)
    args = parser.parse_args(argv)

    data_dir: Path = args.data_dir or Path(os.environ.get("TACTOVYN_DATA_DIR", default_data_dir()))
    if not args.smoke and (existing := running_instance(data_dir)) is not None:
        open_window(existing, owner=False)
        return 0
    prepare_environment(data_dir)
    log_to_file(data_dir)
    if args.smoke:
        return run_smoke(data_dir, seed=args.seed)

    server: Server | None = None
    marker = data_dir / INSTANCE_FILE
    try:
        server = Server(free_port())
        server.start()
        info: dict[str, Any] = {"port": server.port, "pid": os.getpid()}
        marker.write_text(json.dumps(info))
        open_window(server.url)
        return 0
    except Exception as exc:
        logging.getLogger(__name__).exception("start-up failed")
        notify(f"{APP_NAME} 無法啟動：{exc}")
        return 1
    finally:
        if server is not None:
            server.stop()
        with contextlib.suppress(OSError):
            marker.unlink()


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
