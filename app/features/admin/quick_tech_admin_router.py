from pathlib import Path

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from ...core.quick_tech_database import get_db
from ...core.quick_tech_deps import get_current_admin
from ...data.models.quick_tech_user import User
from ...data.schemas.quick_tech_admin_schemas import (
    AdminCreateEntitlementRequest,
    AdminCreateUserRequest,
    AdminDashboardStats,
    AdminEntitlementListResponse,
    AdminEntitlementOut,
    AdminPricingOut,
    AdminQrRecordListResponse,
    AdminUpdateEntitlementRequest,
    AdminUpdatePricingRequest,
    AdminUpdateUserRequest,
    AdminUserDetail,
    AdminUserListResponse,
    AdminUserSummary,
)
from ...data.schemas.quick_tech_auth_schemas import AuthResponse, LoginRequest, MessageOut
from . import quick_tech_admin_service as svc

router = APIRouter(prefix="/admin", tags=["admin"])
ui_router = APIRouter(tags=["admin-ui"])

_UI_FILE = Path(__file__).with_name("quick_tech_admin_ui.html")


@ui_router.get("/admin", response_class=HTMLResponse, include_in_schema=False)
@ui_router.get("/admin/", response_class=HTMLResponse, include_in_schema=False)
def admin_panel_ui():
    return HTMLResponse(_UI_FILE.read_text(encoding="utf-8"))


@router.post("/login", response_model=AuthResponse)
def admin_login(body: LoginRequest, db: Session = Depends(get_db)):
    return svc.admin_login(db, email=body.email, password=body.password, device=body.device)


@router.get("/stats", response_model=AdminDashboardStats)
def dashboard_stats(
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    return svc.get_dashboard_stats(db)


@router.get("/pricing", response_model=AdminPricingOut)
def get_pricing(
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    return svc.get_pricing(db)


@router.patch("/pricing", response_model=AdminPricingOut)
def update_pricing(
    body: AdminUpdatePricingRequest,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    return svc.update_pricing(db, body)


@router.get("/users", response_model=AdminUserListResponse)
def list_users(
    q: str = Query(default="", max_length=120),
    is_active: str = Query(default="all", pattern="^(all|true|false)$"),
    is_admin: str = Query(default="all", pattern="^(all|true|false)$"),
    premium: str = Query(default="all", pattern="^(all|free|premium|monthly|lifetime|expired)$"),
    locked: str = Query(default="all", pattern="^(all|true|false)$"),
    sort_by: str = Query(default="created_at", pattern="^(created_at|email|name|qr_count|spent)$"),
    sort_dir: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    return svc.list_users(
        db,
        q=q,
        is_active=is_active,
        is_admin=is_admin,
        premium=premium,
        locked=locked,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )


@router.post("/users", response_model=AdminUserSummary, status_code=status.HTTP_201_CREATED)
def create_user(
    body: AdminCreateUserRequest,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    return svc.create_user(db, body)


@router.get("/users/{user_id}", response_model=AdminUserDetail)
def get_user(
    user_id: str,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    return svc.get_user_detail(db, user_id)


@router.patch("/users/{user_id}", response_model=AdminUserSummary)
def update_user(
    user_id: str,
    body: AdminUpdateUserRequest,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    return svc.update_user(db, user_id, body, admin)


@router.delete("/users/{user_id}", response_model=MessageOut)
def delete_user(
    user_id: str,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    svc.delete_user(db, user_id, admin)
    return MessageOut(message="User and all associated data deleted")


@router.post("/users/{user_id}/revoke-sessions", response_model=MessageOut)
def revoke_sessions(
    user_id: str,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    n = svc.revoke_user_sessions(db, user_id)
    return MessageOut(message=f"Revoked {n} active refresh token(s) and invalidated access tokens")


@router.get("/entitlements", response_model=AdminEntitlementListResponse)
def list_entitlements(
    q: str = Query(default="", max_length=120),
    status_filter: str = Query(default="all", alias="status", pattern="^(all|active|expired|revoked)$"),
    platform: str = Query(default="all", pattern="^(all|google|apple|admin)$"),
    kind: str = Query(default="all", pattern="^(all|subscription|lifetime)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    return svc.list_entitlements(
        db,
        q=q,
        status_filter=status_filter,
        platform=platform,
        kind=kind,
        page=page,
        page_size=page_size,
    )


@router.get("/entitlements/{entitlement_id}", response_model=AdminEntitlementOut)
def get_entitlement(
    entitlement_id: str,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    return svc.get_entitlement(db, entitlement_id)


@router.post("/entitlements", response_model=AdminEntitlementOut, status_code=status.HTTP_201_CREATED)
def create_entitlement(
    body: AdminCreateEntitlementRequest,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    return svc.create_entitlement(db, body)


@router.patch("/entitlements/{entitlement_id}", response_model=AdminEntitlementOut)
def update_entitlement(
    entitlement_id: str,
    body: AdminUpdateEntitlementRequest,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    return svc.update_entitlement(db, entitlement_id, body)


@router.delete("/entitlements/{entitlement_id}", response_model=MessageOut)
def delete_entitlement(
    entitlement_id: str,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    svc.delete_entitlement(db, entitlement_id)
    return MessageOut(message="Entitlement deleted")


@router.get("/records", response_model=AdminQrRecordListResponse)
def list_qr_records(
    q: str = Query(default="", max_length=120),
    bucket: str = Query(default="all", pattern="^(all|scanned|generated)$"),
    qr_type: str = Query(default="all", alias="type", max_length=32),
    user_id: str = Query(default="", max_length=64),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    return svc.list_qr_records(
        db,
        q=q,
        bucket=bucket,
        qr_type=qr_type,
        user_id=user_id,
        page=page,
        page_size=page_size,
    )


@router.delete("/records/{user_id}/{record_id}", response_model=MessageOut)
def delete_qr_record(
    user_id: str,
    record_id: str,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    svc.delete_qr_record(db, user_id, record_id)
    return MessageOut(message="QR record deleted")
