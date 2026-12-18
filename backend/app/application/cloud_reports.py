"""Cloud: storage of uploaded backtest packages.

A package is everything the report pages show for one backtest, computed by the desktop
program that ran it. The cloud keeps the latest package of each backtest and shows it;
it holds no market data and never recomputes a result.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application.errors import NotFound
from app.infrastructure.db.models import CloudReport, User, utcnow


def canonical(package: dict[str, Any]) -> bytes:
    return json.dumps(package, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def package_hash(package: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(package)).hexdigest()


def store(
    db: Session,
    owner: User,
    source_session_id: str,
    summary: dict[str, Any],
    package: dict[str, Any],
) -> tuple[CloudReport, bool]:
    """Keep the package as the owner's copy of that backtest. A backtest uploaded again
    (a manual backtest that went on, a corrected note) replaces its earlier copy.
    Returns the record and whether it replaced one."""
    body = canonical(package)
    digest = hashlib.sha256(body).hexdigest()
    row = db.scalar(
        select(CloudReport).where(
            CloudReport.owner_id == owner.id, CloudReport.source_session_id == source_session_id
        )
    )
    replaced = row is not None
    if row is None:
        row = CloudReport(
            id=str(uuid.uuid4()), owner_id=owner.id, source_session_id=source_session_id, uploads=0
        )
        db.add(row)
    row.summary = summary
    row.package = gzip.compress(body, compresslevel=6, mtime=0)
    row.package_hash = digest
    row.uploads = (row.uploads or 0) + 1
    row.uploaded_at = utcnow()
    db.flush()
    return row, replaced


def visible(db: Session, viewer: User) -> list[tuple[CloudReport, str]]:
    """Reports the viewer may see, newest upload first, each with its owner's name.
    An investor sees their own; an administrator sees everyone's."""
    statement = select(CloudReport, User.username).join(User, User.id == CloudReport.owner_id)
    if viewer.role != "ADMIN":
        statement = statement.where(CloudReport.owner_id == viewer.id)
    rows = db.execute(statement.order_by(CloudReport.uploaded_at.desc(), CloudReport.id)).all()
    return [(report, username) for report, username in rows]


def get(db: Session, viewer: User, report_id: str) -> CloudReport:
    """Someone else's report is reported as missing, never as forbidden."""
    row = db.get(CloudReport, report_id)
    if row is None or (viewer.role != "ADMIN" and row.owner_id != viewer.id):
        raise NotFound("找不到這份報表。", code="REPORT_NOT_FOUND")
    return row


def load(row: CloudReport) -> dict[str, Any]:
    package: dict[str, Any] = json.loads(gzip.decompress(row.package))
    return package


def delete(db: Session, viewer: User, report_id: str) -> None:
    db.delete(get(db, viewer, report_id))
