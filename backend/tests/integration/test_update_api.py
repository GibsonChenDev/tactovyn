"""The update endpoints of the desktop program, and that the cloud service has none."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import IO

from fastapi.testclient import TestClient

from app.application.updates import Updater

from .support import make_client, make_cloud_client
from .test_auto_api import auto_session, queue, worker

API = "https://updates.test/latest"


def _archive() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("Tactovyn/Tactovyn", "program")
        archive.writestr("Tactovyn/_internal/lib.bin", "library")
    return out.getvalue()


def _fetch(url: str) -> IO[bytes]:
    archive = _archive()
    if url == API:
        assets = [
            {"name": "Tactovyn-linux-x64.zip", "browser_download_url": "https://updates.test/zip"},
            {
                "name": "Tactovyn-linux-x64.zip.sha256",
                "browser_download_url": "https://updates.test/sha",
            },
        ]
        release = {"tag_name": "v99.0.0", "html_url": "https://updates.test/page", "assets": assets}
        return io.BytesIO(json.dumps(release).encode())
    if url.endswith("/sha"):
        return io.BytesIO(hashlib.sha256(archive).hexdigest().encode())
    return io.BytesIO(archive)


def test_a_copy_run_from_source_reports_its_version_and_never_updates(tmp_path: Path) -> None:
    with make_client(tmp_path / "market", tmp_path / "data") as client:
        status = client.get("/api/v1/update").json()
        assert status["state"] == "OFF"
        assert status["current"] == client.get("/api/v1/app").json()["version"]
        assert client.post("/api/v1/update/check").json()["state"] == "OFF"
        refused = client.post("/api/v1/update/restart")
        assert refused.status_code == 409
        assert refused.json()["code"] == "NO_UPDATE_READY"


def test_restart_is_accepted_only_once_a_download_is_ready(tmp_path: Path) -> None:
    program = tmp_path / "app"
    (program / "_internal").mkdir(parents=True)
    (program / "Tactovyn").write_text("old")
    with make_client(tmp_path / "market", tmp_path / "data") as client:
        updater = Updater(
            data_dir=tmp_path / "data",
            current="1.0.0",
            source_url=API,
            install_dir=program,
            executable_name="Tactovyn",
            fetch=_fetch,
            platform="linux",
        )
        client.app.state.updater = updater  # type: ignore[attr-defined]
        assert client.post("/api/v1/update/restart").status_code == 409
        assert not updater.restart_requested.is_set()

        client.post("/api/v1/update/check")
        updater.wait(10)
        status = client.get("/api/v1/update").json()
        assert (status["state"], status["latest"]) == ("READY", "99.0.0")

        assert client.post("/api/v1/update/restart").status_code == 200
        assert updater.restart_requested.is_set()
        assert (program / "Tactovyn").read_text() == "old"  # nothing is replaced while running


def test_restart_waits_for_a_running_backtest(api: TestClient, tmp_path: Path) -> None:
    program = tmp_path / "app"
    (program / "_internal").mkdir(parents=True)
    (program / "Tactovyn").write_text("old")
    updater = Updater(
        data_dir=tmp_path,
        current="1.0.0",
        source_url=API,
        install_dir=program,
        executable_name="Tactovyn",
        fetch=_fetch,
        platform="linux",
    )
    api.app.state.updater = updater  # type: ignore[attr-defined]
    updater.check()
    assert updater.status().state == "READY"

    queue(api, auto_session(api))
    refused = api.post("/api/v1/update/restart")
    assert (refused.status_code, refused.json()["code"]) == (409, "BACKTEST_RUNNING")
    assert not updater.restart_requested.is_set()

    assert worker(api).run_next()

    # The same for a market data download, whether one never ran, is running or has ended.
    download = SimpleNamespace(job=SimpleNamespace(state="RUNNING"))
    api.app.state.download_manager = download  # type: ignore[attr-defined]
    refused = api.post("/api/v1/update/restart")
    assert (refused.status_code, refused.json()["code"]) == (409, "DOWNLOAD_RUNNING")
    assert not updater.restart_requested.is_set()
    download.job = None
    assert api.post("/api/v1/update/restart").status_code == 200
    assert updater.restart_requested.is_set()
    updater.restart_requested.clear()
    download.job = SimpleNamespace(state="COMPLETED")
    assert api.post("/api/v1/update/restart").status_code == 200


def test_the_cloud_service_has_no_update_endpoints(tmp_path: Path) -> None:
    with make_cloud_client(tmp_path / "data") as client:
        assert client.get("/api/v1/update").status_code == 404


def test_a_second_launch_can_ask_the_desktop_program_to_show_its_window(tmp_path: Path) -> None:
    with make_client(tmp_path / "market", tmp_path / "data") as client:
        requested = client.app.state.show_requested  # type: ignore[attr-defined]
        assert not requested.is_set()
        assert client.post("/api/v1/app/show").status_code == 204
        assert requested.is_set()
    with make_cloud_client(tmp_path / "cloud") as cloud:
        assert (
            cloud.post("/api/v1/app/show", headers={"X-Tactovyn-Request": "1"}).status_code == 404
        )
