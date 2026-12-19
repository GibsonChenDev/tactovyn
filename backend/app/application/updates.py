"""Desktop self-update.

The program looks at the latest release of its GitHub repository when it starts. A newer
one is downloaded in the background, checked against the SHA-256 published with it and
unpacked next to the user's data. The next start (or "restart now") hands over to the
unpacked copy, which replaces the installed program files and starts the result.

Only the program's own two entries are ever replaced: the executable and ``_internal``.
Nothing else in the folder the user unpacked the program into is touched, and the user's
data folder is not part of the program at all. If the replacement fails the previous
files are put back and that version is not tried again automatically.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import IO, Any, Literal

log = logging.getLogger(__name__)

INTERNAL = "_internal"  # PyInstaller's folder of program files, next to the executable
BUNDLE_FOLDER = "Tactovyn"  # top-level folder inside the release zip
MAX_DOWNLOAD_BYTES = 2 * 1024**3
CHUNK = 1024 * 1024
#: How long the incoming copy waits for the outgoing one to release its files.
HANDOVER_TIMEOUT_SECONDS = 60.0

State = Literal[
    "OFF",  # this copy does not update itself (run from source, or no repository set)
    "IDLE",  # nothing checked yet
    "CHECKING",
    "CURRENT",  # the installed version is the latest
    "DOWNLOADING",
    "READY",  # downloaded and verified; applied at the next start
    "MANUAL",  # a newer version exists but cannot be installed automatically
    "FAILED",  # the check or the download failed; tried again at the next start
]

Fetch = Callable[[str], IO[bytes]]


def http_fetch(url: str) -> IO[bytes]:
    request = urllib.request.Request(
        url, headers={"User-Agent": "Tactovyn-Desktop", "Accept": "application/vnd.github+json"}
    )
    response: IO[bytes] = urllib.request.urlopen(request, timeout=60)
    return response


def parse_version(text: str) -> tuple[int, ...] | None:
    """``v1.2.3`` or ``1.2.3`` as numbers; anything else (pre-releases included) is None."""
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text.strip())
    return tuple(int(part) for part in match.groups()) if match else None


def is_newer(candidate: str, current: str) -> bool:
    new, old = parse_version(candidate), parse_version(current)
    return new is not None and old is not None and new > old


def platform_name() -> str:
    return "windows" if sys.platform == "win32" else "linux"


def asset_name(platform: str) -> str:
    return f"Tactovyn-{platform}-x64.zip"


@dataclass(frozen=True)
class Release:
    version: str
    zip_url: str
    sha256_url: str
    page_url: str


def release_from_api(payload: Any, platform: str) -> Release | None:
    """The parts of GitHub's "latest release" answer the updater needs, or None when the
    release has no build for this platform."""
    if not isinstance(payload, dict):
        return None
    version = parse_version(str(payload.get("tag_name", "")))
    assets = {
        str(asset.get("name")): str(asset.get("browser_download_url", ""))
        for asset in payload.get("assets", [])
        if isinstance(asset, dict)
    }
    name = asset_name(platform)
    if version is None or not assets.get(name) or not assets.get(name + ".sha256"):
        return None
    return Release(
        version=".".join(str(part) for part in version),
        zip_url=assets[name],
        sha256_url=assets[name + ".sha256"],
        page_url=str(payload.get("html_url", "")),
    )


@dataclass(frozen=True)
class Staged:
    """A verified, unpacked newer version waiting to be applied."""

    version: str
    app_dir: Path
    executable: Path


@dataclass
class Status:
    state: State
    current: str
    latest: str | None = None
    #: Downloaded share, 0 to 1; None when the size is not known.
    progress: float | None = None
    message: str | None = None
    page_url: str | None = None
    #: The version this start was updated to, if the last start applied an update.
    just_updated: bool = False


class UpdateError(Exception):
    pass


def _updates_dir(data_dir: Path) -> Path:
    return data_dir / "updates"


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def staged_update(data_dir: Path, current: str, executable_name: str) -> Staged | None:
    """The update to apply at this start, if a complete newer one is waiting."""
    ready = _read_json(_updates_dir(data_dir) / "ready.json")
    if ready is None:
        return None
    version = str(ready.get("version", ""))
    app_dir = _updates_dir(data_dir) / version / BUNDLE_FOLDER
    executable = app_dir / executable_name
    if not is_newer(version, current) or not executable.is_file():
        return None
    if not (app_dir / INTERNAL).is_dir():
        return None
    return Staged(version, app_dir, executable)


def settle_previous_attempt(data_dir: Path, current: str) -> tuple[bool, str | None]:
    """Called at a normal start. Looks at what the last hand-over left behind, removes
    unpacked copies that are no longer needed, and returns (this start runs a version that
    was just installed, the version whose installation failed and must not be retried)."""
    folder = _updates_dir(data_dir)
    applying = _read_json(folder / "applying.json")
    just_updated = False
    if applying is not None:
        attempted = str(applying.get("version", ""))
        with contextlib.suppress(OSError):
            (folder / "applying.json").unlink()
        if attempted == current:
            just_updated = True
        else:
            (folder / "failed.json").write_text(json.dumps({"version": attempted}))
            log.error("update to %s was not applied; staying on %s", attempted, current)
    waiting = _read_json(folder / "ready.json")
    keep = str(waiting.get("version")) if waiting else None
    if folder.is_dir():
        for entry in folder.iterdir():
            if entry.is_dir() and entry.name != keep:
                shutil.rmtree(entry, ignore_errors=True)
            elif entry.suffix == ".part":
                with contextlib.suppress(OSError):
                    entry.unlink()
    failed = _read_json(folder / "failed.json")
    return just_updated, (str(failed.get("version")) if failed else None)


def _safe_members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    members = archive.infolist()
    for member in members:
        parts = Path(member.filename).parts
        if member.filename.startswith(("/", "\\")) or ".." in parts or ":" in member.filename:
            raise UpdateError(f"unsafe path in the update archive: {member.filename}")
        if not parts or parts[0] != BUNDLE_FOLDER:
            raise UpdateError("the update archive is not a Tactovyn build")
    return members


class Updater:
    """Checks for, downloads and stages updates. One per running desktop program."""

    def __init__(
        self,
        *,
        data_dir: Path,
        current: str,
        source_url: str,
        install_dir: Path | None,
        executable_name: str,
        fetch: Fetch = http_fetch,
        platform: str | None = None,
    ) -> None:
        self.data_dir = data_dir
        self.current = current
        self.source_url = source_url
        self.install_dir = install_dir
        self.executable_name = executable_name
        self.fetch = fetch
        self.platform = platform or platform_name()
        #: Set when the user asks to restart now; the launcher closes the window on it.
        self.restart_requested = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        enabled = bool(source_url) and install_dir is not None
        self._status = Status(state="IDLE" if enabled else "OFF", current=current)
        self._skip: str | None = None
        if enabled:
            self._status.just_updated, self._skip = settle_previous_attempt(data_dir, current)
            waiting = staged_update(data_dir, current, executable_name)
            if waiting is not None:
                self._status.state, self._status.latest = "READY", waiting.version

    # ------------------------------------------------------------------ status

    def status(self) -> Status:
        with self._lock:
            return Status(**asdict(self._status))

    def _set(self, state: State, **changes: Any) -> None:
        with self._lock:
            self._status.state = state
            self._status.progress = None
            self._status.message = None
            for key, value in changes.items():
                setattr(self._status, key, value)

    @property
    def enabled(self) -> bool:
        return self.status().state != "OFF"

    # ------------------------------------------------------------------- check

    def start(self) -> bool:
        """Check in the background. False when off, or when a check is already running."""
        if not self.enabled or (self._thread is not None and self._thread.is_alive()):
            return False
        self._thread = threading.Thread(target=self.check, name="tactovyn-update", daemon=True)
        self._thread.start()
        return True

    def wait(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def check(self) -> None:
        """Find the latest release and, when it is newer, download and stage it."""
        if not self.enabled:
            return
        before = self.status()
        self._set("CHECKING")
        try:
            with self.fetch(self.source_url) as response:
                release = release_from_api(json.loads(response.read()), self.platform)
        except urllib.error.HTTPError as error:
            if error.code == 404:  # the repository has no release yet
                self._set("CURRENT")
                return
            self._fail(before, f"無法檢查更新（{error.code}）。")
            return
        except (OSError, ValueError) as error:
            log.warning("update check failed: %s", error)
            self._fail(before, "無法連線檢查更新，下次啟動時會再試。")
            return
        if release is None or not is_newer(release.version, self.current):
            self._set("CURRENT")
            return
        known = {"latest": release.version, "page_url": release.page_url}
        if staged_update(self.data_dir, self.current, self.executable_name) is not None and (
            before.latest == release.version
        ):
            self._set("READY", **known)
            return
        if release.version == self._skip:
            self._set("MANUAL", message="這個版本先前自動安裝失敗，請從下載頁手動更新。", **known)
            return
        if self.install_dir is None or not os.access(self.install_dir, os.W_OK):
            self._set(
                "MANUAL",
                message="程式所在的資料夾無法寫入，請從下載頁手動更新，或把程式移到自己的資料夾。",
                **known,
            )
            return
        try:
            self._download_and_stage(release)
        except (OSError, ValueError, UpdateError, zipfile.BadZipFile) as error:
            log.warning("update download failed: %s", error)
            shutil.rmtree(_updates_dir(self.data_dir) / release.version, ignore_errors=True)
            self._set("FAILED", message="下載更新失敗，下次啟動時會再試。", **known)
            return
        self._set("READY", **known)

    def _fail(self, before: Status, message: str) -> None:
        if before.state == "READY":  # a staged update stays usable without the network
            self._set("READY", latest=before.latest, page_url=before.page_url)
        else:
            self._set("FAILED", message=message)

    def _download_and_stage(self, release: Release) -> None:
        folder = _updates_dir(self.data_dir)
        folder.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            (folder / "ready.json").unlink()
        with self.fetch(release.sha256_url) as response:
            text = response.read(4096).decode("ascii", "replace")
        # ``<hash>  <file name>`` or the hash alone; a byte-order mark in front is harmless.
        found = re.search(r"(?<![0-9a-fA-F])[0-9a-fA-F]{64}(?![0-9a-fA-F])", text)
        if found is None:
            raise UpdateError("the published checksum is not a SHA-256")
        expected = found[0].lower()

        part = folder / f"{release.version}.zip.part"
        digest = hashlib.sha256()
        received = 0
        self._set("DOWNLOADING", latest=release.version, page_url=release.page_url, progress=0.0)
        with self.fetch(release.zip_url) as response, part.open("wb") as out:
            length = getattr(response, "headers", {}).get("Content-Length")
            total = int(length) if length and str(length).isdigit() else None
            while chunk := response.read(CHUNK):
                received += len(chunk)
                if received > MAX_DOWNLOAD_BYTES:
                    raise UpdateError("the update is larger than any Tactovyn build")
                digest.update(chunk)
                out.write(chunk)
                with self._lock:
                    self._status.progress = min(received / total, 1.0) if total else None
        if digest.hexdigest() != expected:
            part.unlink()
            raise UpdateError("the download does not match its published checksum")

        target = folder / release.version
        shutil.rmtree(target, ignore_errors=True)
        with zipfile.ZipFile(part) as archive:
            archive.extractall(target, members=_safe_members(archive))
        part.unlink()
        executable = target / BUNDLE_FOLDER / self.executable_name
        if not executable.is_file() or not (target / BUNDLE_FOLDER / INTERNAL).is_dir():
            raise UpdateError("the update archive does not contain the program")
        executable.chmod(0o755)
        (folder / "ready.json").write_text(json.dumps({"version": release.version}))


# ------------------------------------------------------------------- hand-over


def independent_environment() -> dict[str, str]:
    """Environment for starting another copy of the program. A packaged program marks its
    environment for its own child processes; a different copy must not inherit that."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    for name in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        original = env.pop(f"{name}_ORIG", None)
        env.pop(name, None)
        if original:
            env[name] = original
    return env


def spawn(command: list[str]) -> None:
    """Start a program that keeps running after this one exits."""
    options: dict[str, Any] = {"env": independent_environment(), "close_fds": True}
    if sys.platform == "win32":
        options["creationflags"] = 0x00000008 | 0x00000200  # detached, new process group
    else:
        options["start_new_session"] = True
    subprocess.Popen(  # noqa: S603 - our own executable
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **options,
    )


def hand_over(staged: Staged, install_dir: Path, data_dir: Path) -> None:
    """Ask the staged copy to install itself over ``install_dir``. The caller exits right
    after, which releases the files being replaced."""
    folder = _updates_dir(data_dir)
    (folder / "applying.json").write_text(json.dumps({"version": staged.version}))
    with contextlib.suppress(OSError):
        (folder / "ready.json").unlink()
    spawn(
        [
            str(staged.executable),
            "--apply-update",
            str(install_dir),
            "--data-dir",
            str(data_dir),
        ]
    )


def install(source_dir: Path, target_dir: Path, executable_name: str, timeout: float) -> None:
    """Replace the program in ``target_dir`` with the one in ``source_dir``: its executable
    and its ``_internal`` folder, nothing else. Waits for the files to be released. If
    anything fails the previous program is put back and the error is raised."""
    old_internal, new_internal = target_dir / INTERNAL, source_dir / INTERNAL
    old_executable, new_executable = target_dir / executable_name, source_dir / executable_name
    if not old_internal.is_dir() or not old_executable.is_file():
        raise UpdateError(f"{target_dir} does not hold an installed Tactovyn")
    if not new_internal.is_dir() or not new_executable.is_file():
        raise UpdateError(f"{source_dir} does not hold a complete Tactovyn")

    backup = target_dir / (INTERNAL + ".previous")
    shutil.rmtree(backup, ignore_errors=True)
    deadline = time.monotonic() + timeout
    while True:  # the outgoing program holds its files open until it has exited
        try:
            old_internal.rename(backup)
            break
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.5)

    executable_backup = target_dir / (executable_name + ".previous")
    try:
        shutil.copytree(new_internal, old_internal)
        shutil.copy2(old_executable, executable_backup)
        staging = target_dir / (executable_name + ".new")
        shutil.copy2(new_executable, staging)
        os.replace(staging, old_executable)
    except BaseException:
        shutil.rmtree(old_internal, ignore_errors=True)
        backup.rename(old_internal)
        if executable_backup.is_file():
            os.replace(executable_backup, old_executable)
        raise
    shutil.rmtree(backup, ignore_errors=True)
    with contextlib.suppress(OSError):
        executable_backup.unlink()
