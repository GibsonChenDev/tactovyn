"""Write ``app/build_info.py`` for a release build.

    python packaging/stamp.py --repo owner/name [--tag v1.2.3]

``--repo`` is the public GitHub repository whose releases the built program will look at
for updates. ``--tag`` is the release tag; without it the version in the file is kept
(a manual build). Run before PyInstaller; the change is not meant to be committed.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

TARGET = Path(__file__).resolve().parent.parent / "app" / "build_info.py"


def stamp(text: str, repo: str, tag: str | None) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise SystemExit(f"--repo must look like owner/name, got {repo!r}")
    if tag is not None:
        # The program only updates to plain X.Y.Z releases, so nothing else may be built as one.
        match = re.fullmatch(r"v(\d+\.\d+\.\d+)", tag)
        if match is None:
            raise SystemExit(f"a release tag must look like v1.2.3, got {tag!r}")
        text, count = re.subn(r'^VERSION = "[^"]*"$', f'VERSION = "{match[1]}"', text, flags=re.M)
        if count != 1:
            raise SystemExit("VERSION line not found")
    text, count = re.subn(r'^UPDATE_REPO = "[^"]*"$', f'UPDATE_REPO = "{repo}"', text, flags=re.M)
    if count != 1:
        raise SystemExit("UPDATE_REPO line not found")
    return text


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    parser.add_argument("--tag", default=None)
    args = parser.parse_args()
    TARGET.write_text(
        stamp(TARGET.read_text(encoding="utf-8"), args.repo, args.tag), encoding="utf-8"
    )
    print(TARGET.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
