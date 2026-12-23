"""Desktop: how the user likes the program to look and behave, kept between launches.

The program's own window forgets its browser storage when it closes, and its address (a
free port) differs every time, so the page cannot keep these itself. The values belong to
the page: they are stored as it sends them, and nothing here affects a backtest.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Mapping
from pathlib import Path

from app.application.errors import Invalid

FILE_NAME = "preferences.json"
MAX_KEYS = 100


class PreferenceStore:
    """One small JSON file. Losing it costs the user's settings, never their backtests, so
    a file that cannot be read counts as empty instead of stopping the program."""

    def __init__(self, data_dir: Path) -> None:
        self._path = data_dir / FILE_NAME
        self._lock = threading.Lock()

    def read(self) -> dict[str, str]:
        try:
            values = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            logging.getLogger(__name__).warning("the preferences cannot be read; using defaults")
            return {}
        if not isinstance(values, dict):
            return {}
        return {k: v for k, v in values.items() if isinstance(v, str)}

    def update(self, changes: Mapping[str, str | None]) -> dict[str, str]:
        """Set the given keys and keep the others; None removes a key."""
        with self._lock:
            values = self.read()
            for key, value in changes.items():
                if value is None:
                    values.pop(key, None)
                else:
                    values[key] = value
            if len(values) > MAX_KEYS:
                raise Invalid("儲存的偏好設定太多。", code="TOO_MANY_PREFERENCES")
            # Written beside the file and swapped in, so closing the program halfway
            # cannot leave half a file.
            self._path.parent.mkdir(parents=True, exist_ok=True)
            draft = self._path.with_suffix(".tmp")
            draft.write_text(json.dumps(values, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(draft, self._path)
            return values
