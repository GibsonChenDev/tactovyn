"""Dataset manifest: the immutable description of one imported market dataset."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

MANIFEST_FILENAME = "manifest.json"

PermissionStatus = Literal[
    "SYNTHETIC_NO_LICENSE_REQUIRED",  # generated data, not market data
    "UNVERIFIED",  # real data whose usage rights are not confirmed: never deploy
    "LICENSED",  # usage rights confirmed and recorded
]
GapKind = Literal["weekend", "daily_break", "unexpected"]


class FileEntry(BaseModel):
    path: str  # relative to the dataset directory
    sha256: str
    rows: int
    bytes: int


class SourceFile(BaseModel):
    name: str
    sha256: str
    rows: int


class Gap(BaseModel):
    start_utc_ms: int  # last tick before the gap
    end_utc_ms: int  # first tick after the gap
    minutes: float
    kind: GapKind


class Coverage(BaseModel):
    first_tick_utc_ms: int
    last_tick_utc_ms: int


class Quality(BaseModel):
    tick_count: int
    same_timestamp_ticks: int
    exact_repeat_rows: int  # reported only; nothing is removed
    reordered_rows: int
    # Rows whose source price carried binary-float noise and was snapped to the tick grid.
    float_noise_rows: int = 0
    spread_points_median: float
    spread_points_p95: float
    spread_points_max: int
    unexpected_gap_count: int
    gap_threshold_minutes: float


class DatasetManifest(BaseModel):
    id: str
    label: str
    provider: str
    quote_group: str
    symbol: str
    synthetic: bool
    permission_status: PermissionStatus
    coverage: Coverage
    source_timezone: str
    bar_calendar: str
    price_basis: str
    instrument_spec_version: str
    importer_version: str
    source_files: list[SourceFile]
    files: list[FileEntry]
    gaps: list[Gap]
    quality: Quality
    notes: list[str] = []

    def content_hash(self) -> str:
        """Hash of every data file hash: changes iff the stored data changes."""
        digest = hashlib.sha256()
        for entry in sorted(self.files, key=lambda f: f.path):
            digest.update(entry.path.encode())
            digest.update(entry.sha256.encode())
        return digest.hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_manifest(dataset_dir: Path) -> DatasetManifest:
    return DatasetManifest.model_validate_json((dataset_dir / MANIFEST_FILENAME).read_text())


def verify_files(dataset_dir: Path, manifest: DatasetManifest) -> list[str]:
    """Return a list of problems; empty when every file matches its recorded hash."""
    problems: list[str] = []
    for entry in manifest.files:
        path = dataset_dir / entry.path
        if not path.is_file():
            problems.append(f"missing file: {entry.path}")
        elif sha256_file(path) != entry.sha256:
            problems.append(f"hash mismatch: {entry.path}")
    return problems
