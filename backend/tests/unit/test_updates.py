"""Desktop self-update: what counts as newer, what is downloaded and trusted, and that
replacing the program touches only the program and can always be undone."""

from __future__ import annotations

import hashlib
import io
import json
import urllib.error
import zipfile
from pathlib import Path
from typing import IO

import pytest

from app.application import updates
from app.application.updates import Updater

EXE = "Tactovyn"
API = "https://updates.test/latest"


def bundle(version: str, extra: dict[str, bytes] | None = None) -> bytes:
    """A release zip shaped like the real one."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr(f"Tactovyn/{EXE}", f"program {version}")
        archive.writestr("Tactovyn/_internal/lib.bin", f"library {version}")
        for name, content in (extra or {}).items():
            archive.writestr(name, content)
    return out.getvalue()


class Site:
    """Stands in for GitHub: the latest-release answer and its two files."""

    def __init__(self, version: str | None, archive: bytes = b"", checksum: str | None = None):
        self.version = version
        self.archive = archive
        self.checksum = checksum if checksum is not None else hashlib.sha256(archive).hexdigest()
        self.requests: list[str] = []
        self.down = False

    def __call__(self, url: str) -> IO[bytes]:
        self.requests.append(url)
        if self.down:
            raise urllib.error.URLError("offline")
        if url == API:
            if self.version is None:
                raise urllib.error.HTTPError(url, 404, "Not Found", None, None)  # type: ignore[arg-type]
            body = {
                "tag_name": f"v{self.version}",
                "html_url": "https://updates.test/page",
                "assets": [
                    {
                        "name": "Tactovyn-linux-x64.zip",
                        "browser_download_url": "https://updates.test/zip",
                    },
                    {
                        "name": "Tactovyn-linux-x64.zip.sha256",
                        "browser_download_url": "https://updates.test/sha",
                    },
                ],
            }
            return io.BytesIO(json.dumps(body).encode())
        if url.endswith("/sha"):
            return io.BytesIO(f"{self.checksum}  Tactovyn-linux-x64.zip\n".encode())
        return io.BytesIO(self.archive)


def installed(folder: Path, version: str = "1.0.0") -> Path:
    (folder / "_internal").mkdir(parents=True)
    (folder / "_internal" / "lib.bin").write_text(f"library {version}")
    (folder / EXE).write_text(f"program {version}")
    return folder


def updater(tmp_path: Path, site: Site, current: str = "1.0.0", **changes: object) -> Updater:
    options: dict[str, object] = {
        "data_dir": tmp_path / "data",
        "current": current,
        "source_url": API,
        "install_dir": installed(tmp_path / "app")
        if not (tmp_path / "app").exists()
        else tmp_path / "app",
        "executable_name": EXE,
        "fetch": site,
        "platform": "linux",
    }
    options.update(changes)
    return Updater(**options)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("candidate", "current", "newer"),
    [
        ("v1.0.1", "1.0.0", True),
        ("1.10.0", "1.9.9", True),  # numbers, not text
        ("2.0.0", "1.99.99", True),
        ("1.0.0", "1.0.0", False),
        ("0.9.0", "1.0.0", False),
        ("1.1.0-beta", "1.0.0", False),  # pre-releases are never installed
        ("latest", "1.0.0", False),
        ("1.1", "1.0.0", False),
    ],
)
def test_only_a_strictly_higher_release_number_is_newer(
    candidate: str, current: str, newer: bool
) -> None:
    assert updates.is_newer(candidate, current) is newer


def test_a_release_without_this_platforms_build_or_checksum_is_ignored() -> None:
    asset = {"name": "Tactovyn-windows-x64.zip", "browser_download_url": "https://x/zip"}
    sha = {"name": "Tactovyn-windows-x64.zip.sha256", "browser_download_url": "https://x/sha"}
    full = {"tag_name": "v1.2.0", "html_url": "https://x/page", "assets": [asset, sha]}
    release = updates.release_from_api(full, "windows")
    assert release == updates.Release("1.2.0", "https://x/zip", "https://x/sha", "https://x/page")
    assert updates.release_from_api(full, "linux") is None
    assert updates.release_from_api({**full, "assets": [asset]}, "windows") is None
    assert updates.release_from_api({**full, "tag_name": "nightly"}, "windows") is None
    assert updates.release_from_api([], "windows") is None


def test_a_copy_run_from_source_or_without_a_repository_never_updates(tmp_path: Path) -> None:
    site = Site("9.0.0", bundle("9.0.0"))
    for off in (updater(tmp_path, site, install_dir=None), updater(tmp_path, site, source_url="")):
        assert off.status().state == "OFF"
        assert off.start() is False
        off.check()
    assert site.requests == []


def test_a_newer_release_is_downloaded_verified_and_staged(tmp_path: Path) -> None:
    site = Site("1.1.0", bundle("1.1.0"))
    update = updater(tmp_path, site)
    assert update.status().state == "IDLE"
    assert update.start() is True
    update.wait(10)

    status = update.status()
    assert (status.state, status.current, status.latest) == ("READY", "1.0.0", "1.1.0")
    assert status.page_url == "https://updates.test/page"
    staged = updates.staged_update(tmp_path / "data", "1.0.0", EXE)
    assert staged is not None and staged.version == "1.1.0"
    assert staged.executable.read_text() == "program 1.1.0"
    assert (staged.app_dir / "_internal" / "lib.bin").read_text() == "library 1.1.0"
    # Staging changes nothing in the installed program.
    assert (tmp_path / "app" / EXE).read_text() == "program 1.0.0"
    assert not list((tmp_path / "data" / "updates").glob("*.part"))

    # Checking again does not download again.
    before = len(site.requests)
    update.check()
    assert update.status().state == "READY"
    assert site.requests[before:] == [API]


@pytest.mark.parametrize("latest", ["1.0.0", "0.9.0", None])
def test_nothing_is_downloaded_when_the_installed_version_is_the_latest(
    tmp_path: Path, latest: str | None
) -> None:
    site = Site(latest, bundle("x"))
    update = updater(tmp_path, site)
    update.check()
    assert update.status().state == "CURRENT"
    assert site.requests == [API]
    assert updates.staged_update(tmp_path / "data", "1.0.0", EXE) is None


def test_a_download_that_does_not_match_its_checksum_is_thrown_away(tmp_path: Path) -> None:
    site = Site("1.1.0", bundle("1.1.0"), checksum="0" * 64)
    update = updater(tmp_path, site)
    update.check()
    assert update.status().state == "FAILED"
    assert update.status().latest == "1.1.0"
    assert updates.staged_update(tmp_path / "data", "1.0.0", EXE) is None
    assert [p.name for p in (tmp_path / "data" / "updates").iterdir()] == []

    site.checksum = "not a checksum"
    update.check()
    assert update.status().state == "FAILED"


@pytest.mark.parametrize(
    "extra",
    [
        {"../outside.txt": b"x"},
        {"Tactovyn/../../outside.txt": b"x"},
        {"/absolute.txt": b"x"},
        {"Other/file.txt": b"x"},
    ],
)
def test_an_archive_that_would_write_outside_its_folder_is_refused(
    tmp_path: Path, extra: dict[str, bytes]
) -> None:
    update = updater(tmp_path, Site("1.1.0", bundle("1.1.0", extra)))
    update.check()
    assert update.status().state == "FAILED"
    assert not (tmp_path / "outside.txt").exists()
    assert not (tmp_path / "data" / "outside.txt").exists()
    assert updates.staged_update(tmp_path / "data", "1.0.0", EXE) is None


def test_an_archive_without_the_program_is_refused(tmp_path: Path) -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("Tactovyn/readme.txt", "nothing here")
    update = updater(tmp_path, Site("1.1.0", out.getvalue()))
    update.check()
    assert update.status().state == "FAILED"
    assert updates.staged_update(tmp_path / "data", "1.0.0", EXE) is None


def test_being_offline_is_reported_and_keeps_an_update_that_is_already_staged(
    tmp_path: Path,
) -> None:
    site = Site("1.1.0", bundle("1.1.0"))
    site.down = True
    update = updater(tmp_path, site)
    update.check()
    assert update.status().state == "FAILED"
    assert "下次啟動" in (update.status().message or "")

    site.down = False
    update.check()
    assert update.status().state == "READY"
    site.down = True
    update.check()
    assert update.status().state == "READY"
    # A later start, still offline, finds it too.
    again = updater(tmp_path, site)
    assert (again.status().state, again.status().latest) == ("READY", "1.1.0")


def test_a_program_folder_that_cannot_be_written_asks_for_a_manual_update(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = Site("1.1.0", bundle("1.1.0"))
    update = updater(tmp_path, site)
    monkeypatch.setattr(updates.os, "access", lambda *_: False)
    update.check()
    status = update.status()
    assert (status.state, status.latest, status.page_url) == (
        "MANUAL",
        "1.1.0",
        "https://updates.test/page",
    )
    assert site.requests == [API]  # nothing downloaded


def test_installing_replaces_only_the_program_and_keeps_everything_else(tmp_path: Path) -> None:
    target = installed(tmp_path / "app")
    (target / "my notes.txt").write_text("mine")
    (target / "_internal" / "removed-in-next.bin").write_text("old only")
    source = installed(tmp_path / "next", "1.1.0")
    (source / "_internal" / "added.bin").write_text("new only")

    updates.install(source, target, EXE, timeout=1)

    assert (target / EXE).read_text() == "program 1.1.0"
    assert sorted(p.name for p in (target / "_internal").iterdir()) == ["added.bin", "lib.bin"]
    assert (target / "_internal" / "lib.bin").read_text() == "library 1.1.0"
    assert sorted(p.name for p in target.iterdir()) == [EXE, "_internal", "my notes.txt"]
    assert (target / "my notes.txt").read_text() == "mine"
    assert (source / EXE).read_text() == "program 1.1.0"  # the source is copied, not moved


def test_a_failed_installation_puts_the_previous_program_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = installed(tmp_path / "app")
    source = installed(tmp_path / "next", "1.1.0")
    real_replace = updates.os.replace

    def fail_on_the_executable(src: object, dst: object) -> None:
        if str(src).endswith(".new"):
            raise OSError("disk full")
        real_replace(src, dst)  # type: ignore[arg-type]

    monkeypatch.setattr(updates.os, "replace", fail_on_the_executable)
    with pytest.raises(OSError, match="disk full"):
        updates.install(source, target, EXE, timeout=1)
    assert (target / EXE).read_text() == "program 1.0.0"
    assert (target / "_internal" / "lib.bin").read_text() == "library 1.0.0"
    assert not (target / "_internal.previous").exists()


def test_installing_refuses_a_folder_that_is_not_a_tactovyn(tmp_path: Path) -> None:
    source = installed(tmp_path / "next", "1.1.0")
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    (desktop / "family photo.jpg").write_text("precious")
    with pytest.raises(updates.UpdateError):
        updates.install(source, desktop, EXE, timeout=1)
    incomplete = tmp_path / "incomplete"
    (incomplete / "_internal").mkdir(parents=True)
    with pytest.raises(updates.UpdateError):
        updates.install(incomplete, installed(tmp_path / "app"), EXE, timeout=1)
    assert [p.name for p in desktop.iterdir()] == ["family photo.jpg"]


def test_installing_waits_for_the_running_program_to_release_its_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = installed(tmp_path / "app")
    source = installed(tmp_path / "next", "1.1.0")
    real_rename, attempts = Path.rename, {"n": 0}

    def locked_twice(self: Path, new: Path) -> Path:
        attempts["n"] += 1
        if attempts["n"] <= 2:
            raise PermissionError("in use")
        return real_rename(self, new)

    monkeypatch.setattr(Path, "rename", locked_twice)
    monkeypatch.setattr(updates.time, "sleep", lambda _s: None)
    updates.install(source, target, EXE, timeout=30)
    assert (target / EXE).read_text() == "program 1.1.0"

    attempts["n"] = -10_000  # never released
    monkeypatch.setattr(
        Path, "rename", lambda self, new: (_ for _ in ()).throw(PermissionError("in use"))
    )
    with pytest.raises(PermissionError):
        updates.install(source, target, EXE, timeout=0)
    assert (target / EXE).read_text() == "program 1.1.0"


def test_the_start_after_an_update_reports_it_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = Site("1.1.0", bundle("1.1.0"))
    update = updater(tmp_path, site)
    update.check()
    staged = updates.staged_update(tmp_path / "data", "1.0.0", EXE)
    assert staged is not None
    started: list[list[str]] = []
    monkeypatch.setattr(updates, "spawn", started.append)
    updates.hand_over(staged, tmp_path / "app", tmp_path / "data")
    assert started == [
        [
            str(staged.executable),
            "--apply-update",
            str(tmp_path / "app"),
            "--data-dir",
            str(tmp_path / "data"),
        ]
    ]
    # Handed over once: a crash now must not start the same hand-over in a loop.
    assert updates.staged_update(tmp_path / "data", "1.0.0", EXE) is None

    after = updater(tmp_path, site, current="1.1.0")
    assert after.status().just_updated is True
    assert after.status().state == "IDLE"
    assert [p.name for p in (tmp_path / "data" / "updates").iterdir()] == []
    assert updater(tmp_path, site, current="1.1.0").status().just_updated is False


def test_a_version_that_failed_to_install_is_not_tried_again_automatically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = Site("1.1.0", bundle("1.1.0"))
    first = updater(tmp_path, site)
    first.check()
    staged = updates.staged_update(tmp_path / "data", "1.0.0", EXE)
    assert staged is not None
    monkeypatch.setattr(updates, "spawn", lambda _command: None)
    updates.hand_over(staged, tmp_path / "app", tmp_path / "data")

    # The next start is still 1.0.0: the installation did not happen.
    still_old = updater(tmp_path, site)
    assert still_old.status().just_updated is False
    downloads = len(site.requests)
    still_old.check()
    status = still_old.status()
    assert (status.state, status.latest) == ("MANUAL", "1.1.0")
    assert "手動" in (status.message or "")
    assert site.requests[downloads:] == [API]

    # A later release is tried normally.
    site.version, site.archive = "1.2.0", bundle("1.2.0")
    site.checksum = hashlib.sha256(site.archive).hexdigest()
    still_old.check()
    assert (still_old.status().state, still_old.status().latest) == ("READY", "1.2.0")


def test_a_child_program_does_not_inherit_the_packaged_programs_private_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("_PYI_ARCHIVE_FILE", "/old/Tactovyn")
    monkeypatch.setenv("_MEIPASS2", "/old/_internal")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/old/_internal")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/lib/mine")
    monkeypatch.setenv("TACTOVYN_DATA_DIR", "/data")
    env = updates.independent_environment()
    assert not [name for name in env if name.startswith(("_PYI", "_MEI"))]
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert env["LD_LIBRARY_PATH"] == "/usr/lib/mine"
    assert env["TACTOVYN_DATA_DIR"] == "/data"
