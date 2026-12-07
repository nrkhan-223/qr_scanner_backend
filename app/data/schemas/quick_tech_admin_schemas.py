from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

from .quick_tech_auth_schemas import _check_password_strength

PlatformType = Literal["google", "apple", "admin"]
EntitlementKind = Literal["subscription", "lifetime"]
EntitlementStatus = Literal["active", "expired", "revoked"]


class PlatformRevenueBreakdown(BaseModel):
    platform: str
    count: int
    active_count: int
    revenue_cents: int


class ProductRevenueBreakdown(BaseModel):
    product_id: str
    kind: str
    count: int
    active_count: int
    revenue_cents: int


class DailyMetricPoint(BaseModel):
    date: str  # YYYY-MM-DD
    revenue_cents: int
    new_users: int
    new_entitlements: int


class QrTypeCount(BaseModel):
    type: str
    count: int


class AdminEntitlementOut(BaseModel):
    id: str
    user_id: str
    user_email: str
    user_name: str
    platform: str
    product_id: str
    kind: str
    purchase_ref: str
    status: str
    is_live: bool
    amount_cents: int
    currency: str
    expires_at: datetime | None = None
    created_at: datetime
    last_verified_at: datetime


class AdminDashboardStats(BaseModel):
    currency: str
    # Users
    total_users: int
    active_users: int
    inactive_users: int
    locked_users: int
    admin_users: int
    new_users_7d: int
    new_users_30d: int
    # Entitlements & Subscriptions
    total_entitlements: int
    active_premium_users: int
    active_subscriptions: int
    active_weekly: int = 0
    active_monthly: int = 0
    active_lifetime: int
    expired_entitlements: int
    revoked_entitlements: int
    # Revenue (net = active + expired; excludes revoked)
    total_revenue_cents: int
    gross_revenue_cents: int
    revoked_revenue_cents: int
    weekly_revenue_cents: int = 0
    monthly_revenue_cents: int
    lifetime_revenue_cents: int
    estimated_mrr_cents: int
    recent_revenue_30d_cents: int
    revenue_by_platform: list[PlatformRevenueBreakdown]
    revenue_by_product: list[ProductRevenueBreakdown]
    daily_series: list[DailyMetricPoint]
    # QR records & sessions
    total_qr_records: int
    scanned_records: int
    generated_records: int
    favorite_records: int
    active_sessions: int
    qr_by_type: list[QrTypeCount]
    # Config prices (cents) & limits
    free_product_id: str
    weekly_product_id: str
    monthly_product_id: str
    lifetime_product_id: str
    weekly_price_cents: int
    monthly_price_cents: int
    lifetime_price_cents: int
    free_title: str
    weekly_title: str
    monthly_title: str
    lifetime_title: str
    free_max_scans: int
    # Recent entitlements
    recent_entitlements: list[AdminEntitlementOut]


class AdminUserSummary(BaseModel):
    id: str
    email: EmailStr
    name: str
    is_active: bool
    is_admin: bool
    failed_logins: int
    locked_until: datetime | None = None
    is_locked: bool
    created_at: datetime
    qr_count: int
    active_sessions: int
    is_premium: bool
    premium_plan: Literal["weekly", "monthly", "lifetime"] | None = None
    premium_platform: str | None = None
    premium_expires_at: datetime | None = None
    total_spent_cents: int


class AdminUserListResponse(BaseModel):
    items: list[AdminUserSummary]
    total: int
    page: int
    page_size: int
    total_pages: int


class AdminPricingOut(BaseModel):
    free_product_id: str
    weekly_product_id: str
    monthly_product_id: str
    lifetime_product_id: str
    weekly_price_cents: int
    monthly_price_cents: int
    lifetime_price_cents: int
    free_title: str
    weekly_title: str
    monthly_title: str
    lifetime_title: str
    free_max_scans: int
    currency: str
    updated_at: datetime | None = None


class AdminUpdatePricingRequest(BaseModel):
    weekly_price_cents: int | None = Field(default=None, ge=0)
    monthly_price_cents: int | None = Field(default=None, ge=0)
    lifetime_price_cents: int | None = Field(default=None, ge=0)
    free_title: str | None = Field(default=None, min_length=1, max_length=80)
    weekly_title: str | None = Field(default=None, min_length=1, max_length=80)
    monthly_title: str | None = Field(default=None, min_length=1, max_length=80)
    lifetime_title: str | None = Field(default=None, min_length=1, max_length=80)
    free_max_scans: int | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=8)


class AdminSessionOut(BaseModel):
    id: str
    family_id: str
    device: str
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None
    is_active: bool


class AdminQrRecordOut(BaseModel):
    id: str
    user_id: str
    user_email: str
    bucket: str
    type: str
    title: str
    content: str
    created_at: datetime
    is_favorite: bool
    source: str
    format: str | None = None


class AdminUserDetail(BaseModel):
    user: AdminUserSummary
    token_version: int
    settings: dict[str, Any]
    entitlements: list[AdminEntitlementOut]
    sessions: list[AdminSessionOut]
    scanned_count: int
    generated_count: int
    favorite_count: int
    recent_records: list[AdminQrRecordOut]


class AdminCreateUserRequest(BaseModel):
    email: EmailStr
    password: str
    name: str = Field(default="", max_length=120)
    is_active: bool = True
    is_admin: bool = False

    _pw = field_validator("password")(_check_password_strength)

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower().strip()


class AdminUpdateUserRequest(BaseModel):
    email: EmailStr | None = None
    name: str | None = Field(default=None, max_length=120)
    is_active: bool | None = None
    is_admin: bool | None = None
    unlock: bool = False
    force_logout_all: bool = False
    new_password: str | None = None

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str | None) -> str | None:
        return v.lower().strip() if v is not None else None

    @field_validator("new_password")
    @classmethod
    def _pw(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        return _check_password_strength(v)


class AdminEntitlementListResponse(BaseModel):
    items: list[AdminEntitlementOut]
    total: int
    page: int
    page_size: int
    total_pages: int
    filtered_revenue_cents: int


class AdminCreateEntitlementRequest(BaseModel):
    user_id: str
    platform: PlatformType = "admin"
    product_id: str = Field(default="quick_qr_pro_lifetime", max_length=100)
    kind: EntitlementKind = "lifetime"
    status: EntitlementStatus = "active"
    purchase_ref: str | None = Field(default=None, max_length=512)
    expires_at: datetime | None = None
    amount_cents: int | None = Field(default=None, ge=0)
    currency: str = Field(default="BDT", max_length=8)


class AdminUpdateEntitlementRequest(BaseModel):
    platform: PlatformType | None = None
    product_id: str | None = Field(default=None, max_length=100)
    kind: EntitlementKind | None = None
    status: EntitlementStatus | None = None
    expires_at: datetime | None = None
    clear_expires_at: bool = False
    amount_cents: int | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=8)


class AdminQrRecordListResponse(BaseModel):
    items: list[AdminQrRecordOut]
    total: int
    page: int
    page_size: int
    total_pages: int
