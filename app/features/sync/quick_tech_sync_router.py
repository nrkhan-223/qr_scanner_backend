import json

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ...core.quick_tech_database import get_db
from ...core.quick_tech_deps import get_current_user
from ...core.quick_tech_security import utcnow
from ...data.models.quick_tech_user import User
from ...data.schemas.quick_tech_auth_schemas import MessageOut
from ...data.schemas.quick_tech_sync_schemas import (
    Bucket,
    PullResponse,
    PushRequest,
    PushResponse,
    SettingsPayload,
)
from . import quick_tech_sync_service as svc

router = APIRouter(prefix="/sync", tags=["sync"])

# Only these preference keys may be stored (AppSettings minus isPro, which must come from store validation).
_ALLOWED_SETTINGS = {"darkMode", "lang", "vibrate", "beep", "analyticsEnabled"}


@router.post("/records", response_model=PushResponse)
def push_records(body: PushRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    n, stripped = svc.upsert_records(db, user, body.bucket, body.records)
    return PushResponse(upserted=n, wifi_passwords_stripped=stripped)


@router.get("/records", response_model=PullResponse)
def pull_records(bucket: Bucket = Query(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return PullResponse(bucket=bucket, records=svc.list_records(db, user, bucket), server_time=utcnow())


@router.delete("/records/{record_id}", response_model=MessageOut)
def delete_record(record_id: str, bucket: Bucket = Query(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not svc.delete_record(db, user, bucket, record_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Record not found")
    return MessageOut(message="Deleted")


@router.delete("/records", response_model=MessageOut)
def clear_records(bucket: Bucket = Query(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    n = svc.clear_bucket(db, user, bucket)
    return MessageOut(message=f"Deleted {n} records")


@router.get("/settings", response_model=SettingsPayload)
def get_settings_(user: User = Depends(get_current_user)):
    try:
        raw = json.loads(user.settings_json or "{}")
    except json.JSONDecodeError:
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    clean = {k: v for k, v in raw.items() if k in _ALLOWED_SETTINGS}
    return SettingsPayload(settings=clean)


@router.put("/settings", response_model=SettingsPayload)
def put_settings(body: SettingsPayload, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    clean = {k: v for k, v in body.settings.items() if k in _ALLOWED_SETTINGS}
    user.settings_json = json.dumps(clean)
    db.commit()
    return SettingsPayload(settings=clean)
