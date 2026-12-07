"""Opt-in cloud copy of history. The app stays local-first; this is only used when the user signs in and taps Sync."""
import json
import re

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ...core.quick_tech_config import get_settings
from ...data.models.quick_tech_qr_record import QrRecordRow
from ...data.models.quick_tech_user import User
from ...data.repositories.quick_tech_user_repository import aware
from ...data.schemas.quick_tech_sync_schemas import RecordIn, RecordOut
from ..premium.quick_tech_premium_service import get_status

# WIFI:T:WPA;S:name;P:secret;;   (P: value may contain escaped \; sequences)
_WIFI_PASS = re.compile(r"(?<!\\)P:(?:\\.|[^;\\])*;", re.IGNORECASE)


def strip_wifi_password(content: str) -> tuple[str, bool]:
    if not content.upper().startswith("WIFI:"):
        return content, False
    new = _WIFI_PASS.sub("P:;", content)
    return new, new != content


def upsert_records(db: Session, user: User, bucket: str, records: list[RecordIn]) -> tuple[int, int]:
    if not records:
        return 0, 0
    allow_wifi = get_settings().allow_wifi_password_sync
    upserted = 0
    stripped = 0
    ids = list({r.id for r in records})
    existing = {
        r.id: r
        for r in db.scalars(select(QrRecordRow).where(QrRecordRow.user_id == user.id, QrRecordRow.id.in_(ids)))
    }

    if bucket == "scanned":
        prem = get_status(db, user)
        if not prem.is_unlimited_scans:
            limit = prem.max_scans if prem.max_scans is not None else 0
            new_ids = {r.id for r in records if r.id not in existing}
            if prem.used_scans + len(new_ids) > limit:
                raise HTTPException(
                    status.HTTP_403_FORBIDDEN,
                    f"Free plan allows up to {limit} scanned QR codes. Upgrade to Pro for unlimited scanning.",
                )

    for r in records:
        row = existing.get(r.id)
        if row is not None and row.bucket != bucket:
            # ids are globally unique per user; refuse to silently move between buckets
            continue
        content = r.content
        if r.type == "wifi" and not allow_wifi:
            content, changed = strip_wifi_password(content)
            stripped += int(changed)
        style = json.dumps(r.style) if r.style is not None else None
        if row is None:
            row = QrRecordRow(id=r.id, user_id=user.id)
            db.add(row)
            existing[r.id] = row
        row.bucket = bucket
        row.type = r.type
        row.title = r.title
        row.content = content
        row.created_at = r.createdAt
        row.is_favorite = r.isFavorite
        row.source = r.source
        row.format = r.format
        row.style_json = style
        upserted += 1
    db.commit()
    return upserted, stripped


def list_records(db: Session, user: User, bucket: str) -> list[RecordOut]:
    rows = db.scalars(
        select(QrRecordRow)
        .where(QrRecordRow.user_id == user.id, QrRecordRow.bucket == bucket)
        .order_by(QrRecordRow.created_at.desc())
    )
    return [
        RecordOut(
            id=r.id,
            type=r.type,
            title=r.title,
            content=r.content,
            createdAt=aware(r.created_at),
            isFavorite=r.is_favorite,
            source=r.source,
            format=r.format,
            style=json.loads(r.style_json) if r.style_json else None,
        )
        for r in rows
    ]


def delete_record(db: Session, user: User, bucket: str, record_id: str) -> bool:
    res = db.execute(
        delete(QrRecordRow).where(
            QrRecordRow.user_id == user.id, QrRecordRow.bucket == bucket, QrRecordRow.id == record_id
        )
    )
    db.commit()
    return (res.rowcount or 0) > 0


def clear_bucket(db: Session, user: User, bucket: str) -> int:
    res = db.execute(delete(QrRecordRow).where(QrRecordRow.user_id == user.id, QrRecordRow.bucket == bucket))
    db.commit()
    return res.rowcount or 0
