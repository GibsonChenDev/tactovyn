"""Where the application's own files and the user's data live.

Run from source, both sit in the repository. Packaged as a desktop program, the
program's files are inside the bundle and the user's data is in their profile, so an
update never touches backtests or downloaded market data.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_SOURCE_BACKEND = Path(__file__).resolve().parents[1]


def is_packaged() -> bool:
    return bool(getattr(sys, "frozen", False))


def bundle_root() -> Path:
    """Directory holding ``alembic/``, ``alembic.ini`` and, when packaged, the web UI."""
    if is_packaged():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return _SOURCE_BACKEND


def default_frontend_dist() -> Path:
    if is_packaged():
        return bundle_root() / "frontend_dist"
    return _SOURCE_BACKEND.parent / "frontend" / "dist"


def default_data_dir() -> Path:
    if not is_packaged():
        return _SOURCE_BACKEND.parent / "data"
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME")
    return (Path(base) if base else Path.home() / ".local" / "share") / "Tactovyn"
