import json
import math
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...core.quick_tech_config import get_settings
from ...core.quick_tech_security import hash_password, hash_refresh_token, utcnow
from ...data.models.quick_tech_entitlement import Entitlement
from ...data.models.quick_tech_pricing import PricingConfig
from ...data.models.quick_tech_qr_record import QrRecordRow
from ...data.models.quick_tech_refresh_token import RefreshToken
from ...data.models.quick_tech_user import User
from ...data.repositories.quick_tech_user_repository import aware, get_by_email
from ...data.schemas.quick_tech_auth_schemas import AuthResponse
from ..auth import quick_tech_auth_service as auth_svc
from ..premium.quick_tech_premium_service import (
    EffectivePricing,
    get_effective_pricing,
    resolve_plan_period,
)
from ...data.schemas.quick_tech_admin_schemas import (
    AdminCreateEntitlementRequest,
    AdminCreateUserRequest,
    AdminDashboardStats,
    AdminEntitlementListResponse,
    AdminEntitlementOut,
    AdminPricingOut,
    AdminQrRecordListResponse,
    AdminQrRecordOut,
    AdminSessionOut,
    AdminUpdateEntitlementRequest,
    AdminUpdatePricingRequest,
    AdminUpdateUserRequest,
    AdminUserDetail,
    AdminUserListResponse,
    AdminUserSummary,
    DailyMetricPoint,
    PlatformRevenueBreakdown,
    ProductRevenueBreakdown,
    QrTypeCount,
)


def _is_live(e: Entitlement, now: datetime | None = None) -> bool:
    if e.status != "active":
        return False
    now = now or utcnow()
    exp = aware(e.expires_at)
    return exp is None or exp > now


def _effective_amount_cents(e: Entitlement, s: EffectivePricing) -> int:
    if e.amount_cents is not None:
        return int(e.amount_cents)
    if e.product_id in s.product_prices_cents:
        return s.product_prices_cents[e.product_id]
    if e.kind == "lifetime":
        return s.lifetime_price_cents
    if resolve_plan_period(e, s.weekly_product_id) == "weekly":
        return s.weekly_price_cents
    return s.monthly_price_cents


def _to_entitlement_out(e: Entitlement, user: User, s: EffectivePricing, now: datetime | None = None) -> AdminEntitlementOut:
    return AdminEntitlementOut(
        id=e.id,
        user_id=e.user_id,
        user_email=user.email,
        user_name=user.name,
        platform=e.platform,
        product_id=e.product_id,
        kind=e.kind,
        purchase_ref=e.purchase_ref,
        status=e.status,
        is_live=_is_live(e, now),
        amount_cents=_effective_amount_cents(e, s),
        currency=e.currency or s.currency,
        expires_at=aware(e.expires_at),
        created_at=aware(e.created_at) or utcnow(),
        last_verified_at=aware(e.last_verified_at) or utcnow(),
    )


def _best_live_entitlement(ents: list[Entitlement], now: datetime) -> Entitlement | None:
    live = [e for e in ents if _is_live(e, now)]
    if not live:
        return None
    return next((e for e in live if e.kind == "lifetime"), None) or max(
        live, key=lambda e: aware(e.expires_at) or datetime.max.replace(tzinfo=timezone.utc)
    )


def _build_user_summary(
    user: User,
    ents: list[Entitlement],
    qr_count: int,
    active_sessions: int,
    s: EffectivePricing,
    now: datetime,
) -> AdminUserSummary:
    best = _best_live_entitlement(ents, now)
    locked_until = aware(user.locked_until)
    spent = sum(_effective_amount_cents(e, s) for e in ents if e.status != "revoked")
    return AdminUserSummary(
        id=user.id,
        email=user.email,
        name=user.name,
        is_active=user.is_active,
        is_admin=user.is_admin,
        failed_logins=user.failed_logins,
        locked_until=locked_until,
        is_locked=bool(locked_until and locked_until > now),
        created_at=aware(user.created_at) or now,
        qr_count=qr_count,
        active_sessions=active_sessions,
        is_premium=best is not None,
        premium_plan=resolve_plan_period(best, s.weekly_product_id) if best else None,
        premium_platform=best.platform if best else None,
        premium_expires_at=aware(best.expires_at) if best else None,
        total_spent_cents=spent,
    )


def ensure_bootstrap_admin(db: Session) -> None:
    """Create or promote the configured bootstrap admin user if ADMIN_EMAIL & ADMIN_PASSWORD are set."""
    s = get_settings()
    email = s.admin_email.strip().lower()
    password = s.admin_password
    if not email or not password:
        return
    existing = get_by_email(db, email)
    if existing is None:
        admin = User(
            email=email,
            name="Admin",
            password_hash=hash_password(password),
            is_active=True,
            is_admin=True,
        )
        db.add(admin)
        db.commit()
    elif not existing.is_admin:
        existing.is_admin = True
        existing.is_active = True
        db.commit()


def admin_login(db: Session, *, email: str, password: str, device: str) -> AuthResponse:
    res = auth_svc.login(db, email=email, password=password, device=device or "Admin Panel")
    if not res.user.is_admin:
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.token_hash == hash_refresh_token(res.refresh_token))
            .values(revoked_at=utcnow())
        )
        db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin privileges required")
    return res


def get_dashboard_stats(db: Session) -> AdminDashboardStats:
    s = get_effective_pricing(db)
    now = utcnow()
    cutoff_7d = now - timedelta(days=7)
    cutoff_30d = now - timedelta(days=30)

    users = list(db.scalars(select(User)))
    user_map = {u.id: u for u in users}

    total_users = len(users)
    active_users = sum(1 for u in users if u.is_active)
    inactive_users = total_users - active_users
    locked_users = sum(1 for u in users if u.locked_until and aware(u.locked_until) > now)
    admin_users = sum(1 for u in users if u.is_admin)
    new_users_7d = sum(1 for u in users if (aware(u.created_at) or now) >= cutoff_7d)
    new_users_30d = sum(1 for u in users if (aware(u.created_at) or now) >= cutoff_30d)

    entitlements = list(db.scalars(select(Entitlement).order_by(Entitlement.created_at.desc())))

    live_user_ids: set[str] = set()
    active_subscriptions = 0
    active_weekly = 0
    active_monthly = 0
    active_lifetime = 0
    expired_entitlements = 0
    revoked_entitlements = 0

    total_revenue_cents = 0
    gross_revenue_cents = 0
    revoked_revenue_cents = 0
    weekly_revenue_cents = 0
    monthly_revenue_cents = 0
    lifetime_revenue_cents = 0
    estimated_mrr_cents = 0
    recent_revenue_30d_cents = 0

    platform_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"count": 0, "active_count": 0, "revenue_cents": 0})
    product_stats: dict[tuple[str, str], dict[str, int]] = defaultdict(
        lambda: {"count": 0, "active_count": 0, "revenue_cents": 0}
    )

    # 14-day daily trend
    days_window = 14
    today_date = now.date()
    day_keys = [(today_date - timedelta(days=i)).isoformat() for i in range(days_window - 1, -1, -1)]
    day_rev: dict[str, int] = {k: 0 for k in day_keys}
    day_users: dict[str, int] = {k: 0 for k in day_keys}
    day_ents: dict[str, int] = {k: 0 for k in day_keys}

    for u in users:
        created = aware(u.created_at)
        if created:
            dk = created.astimezone(timezone.utc).date().isoformat()
            if dk in day_users:
                day_users[dk] += 1

    for e in entitlements:
        price = _effective_amount_cents(e, s)
        live = _is_live(e, now)
        period = resolve_plan_period(e, s.weekly_product_id)
        gross_revenue_cents += price

        if e.status == "revoked":
            revoked_entitlements += 1
            revoked_revenue_cents += price
        else:
            total_revenue_cents += price
            if period == "weekly":
                weekly_revenue_cents += price
            elif period == "monthly":
                monthly_revenue_cents += price
            else:
                lifetime_revenue_cents += price
            created = aware(e.created_at)
            if created and created >= cutoff_30d:
                recent_revenue_30d_cents += price
            if created:
                dk = created.astimezone(timezone.utc).date().isoformat()
                if dk in day_rev:
                    day_rev[dk] += price
                    day_ents[dk] += 1

        if live:
            live_user_ids.add(e.user_id)
            if e.kind == "subscription":
                active_subscriptions += 1
                if period == "weekly":
                    active_weekly += 1
                    estimated_mrr_cents += price * 4
                else:
                    active_monthly += 1
                    estimated_mrr_cents += price
            else:
                active_lifetime += 1
        elif e.status != "revoked":
            expired_entitlements += 1

        p_bucket = platform_stats[e.platform]
        p_bucket["count"] += 1
        if live:
            p_bucket["active_count"] += 1
        if e.status != "revoked":
            p_bucket["revenue_cents"] += price

        pr_bucket = product_stats[(e.product_id, e.kind)]
        pr_bucket["count"] += 1
        if live:
            pr_bucket["active_count"] += 1
        if e.status != "revoked":
            pr_bucket["revenue_cents"] += price

    # QR stats
    total_qr_records = db.scalar(select(func.count()).select_from(QrRecordRow)) or 0
    scanned_records = db.scalar(
        select(func.count()).select_from(QrRecordRow).where(QrRecordRow.bucket == "scanned")
    ) or 0
    generated_records = db.scalar(
        select(func.count()).select_from(QrRecordRow).where(QrRecordRow.bucket == "generated")
    ) or 0
    favorite_records = db.scalar(
        select(func.count()).select_from(QrRecordRow).where(QrRecordRow.is_favorite.is_(True))
    ) or 0
    active_sessions = db.scalar(
        select(func.count())
        .select_from(RefreshToken)
        .where(RefreshToken.revoked_at.is_(None), RefreshToken.expires_at > now)
    ) or 0

    qr_type_rows = db.execute(
        select(QrRecordRow.type, func.count()).group_by(QrRecordRow.type).order_by(func.count().desc())
    ).all()
    qr_by_type = [QrTypeCount(type=t, count=c) for t, c in qr_type_rows]

    recent_entitlements = [
        _to_entitlement_out(e, user_map[e.user_id], s, now)
        for e in entitlements[:10]
        if e.user_id in user_map
    ]

    return AdminDashboardStats(
        currency=s.currency,
        total_users=total_users,
        active_users=active_users,
        inactive_users=inactive_users,
        locked_users=locked_users,
        admin_users=admin_users,
        new_users_7d=new_users_7d,
        new_users_30d=new_users_30d,
        total_entitlements=len(entitlements),
        active_premium_users=len(live_user_ids),
        active_subscriptions=active_subscriptions,
        active_weekly=active_weekly,
        active_monthly=active_monthly,
        active_lifetime=active_lifetime,
        expired_entitlements=expired_entitlements,
        revoked_entitlements=revoked_entitlements,
        total_revenue_cents=total_revenue_cents,
        gross_revenue_cents=gross_revenue_cents,
        revoked_revenue_cents=revoked_revenue_cents,
        weekly_revenue_cents=weekly_revenue_cents,
        monthly_revenue_cents=monthly_revenue_cents,
        lifetime_revenue_cents=lifetime_revenue_cents,
        estimated_mrr_cents=estimated_mrr_cents,
        recent_revenue_30d_cents=recent_revenue_30d_cents,
        revenue_by_platform=[
            PlatformRevenueBreakdown(
                platform=plat,
                count=vals["count"],
                active_count=vals["active_count"],
                revenue_cents=vals["revenue_cents"],
            )
            for plat, vals in sorted(platform_stats.items())
        ],
        revenue_by_product=[
            ProductRevenueBreakdown(
                product_id=pid,
                kind=kind,
                count=vals["count"],
                active_count=vals["active_count"],
                revenue_cents=vals["revenue_cents"],
            )
            for (pid, kind), vals in sorted(product_stats.items())
        ],
        daily_series=[
            DailyMetricPoint(
                date=dk,
                revenue_cents=day_rev[dk],
                new_users=day_users[dk],
                new_entitlements=day_ents[dk],
            )
            for dk in day_keys
        ],
        total_qr_records=total_qr_records,
        scanned_records=scanned_records,
        generated_records=generated_records,
        favorite_records=favorite_records,
        active_sessions=active_sessions,
        qr_by_type=qr_by_type,
        free_product_id=s.free_product_id,
        weekly_product_id=s.weekly_product_id,
        monthly_product_id=s.monthly_product_id,
        lifetime_product_id=s.lifetime_product_id,
        weekly_price_cents=s.weekly_price_cents,
        monthly_price_cents=s.monthly_price_cents,
        lifetime_price_cents=s.lifetime_price_cents,
        free_title=s.free_title,
        weekly_title=s.weekly_title,
        monthly_title=s.monthly_title,
        lifetime_title=s.lifetime_title,
        free_max_scans=s.free_max_scans,
        recent_entitlements=recent_entitlements,
    )


def _user_aggregates(db: Session, user_ids: list[str], now: datetime):
    if not user_ids:
        return {}, {}, {}
    ents_by_user: dict[str, list[Entitlement]] = defaultdict(list)
    for e in db.scalars(select(Entitlement).where(Entitlement.user_id.in_(user_ids))):
        ents_by_user[e.user_id].append(e)

    qr_counts: dict[str, int] = dict(
        db.execute(
            select(QrRecordRow.user_id, func.count())
            .where(QrRecordRow.user_id.in_(user_ids))
            .group_by(QrRecordRow.user_id)
        ).all()
    )
    session_counts: dict[str, int] = dict(
        db.execute(
            select(RefreshToken.user_id, func.count())
            .where(
                RefreshToken.user_id.in_(user_ids),
                RefreshToken.revoked_at.is_(None),
                RefreshToken.expires_at > now,
            )
            .group_by(RefreshToken.user_id)
        ).all()
    )
    return ents_by_user, qr_counts, session_counts


def _build_single_user_summary(db: Session, user: User, s: EffectivePricing | None = None) -> AdminUserSummary:
    s = s or get_effective_pricing(db)
    now = utcnow()
    ents_by_user, qr_counts, session_counts = _user_aggregates(db, [user.id], now)
    return _build_user_summary(
        user,
        ents_by_user.get(user.id, []),
        qr_counts.get(user.id, 0),
        session_counts.get(user.id, 0),
        s,
        now,
    )


def list_users(
    db: Session,
    *,
    q: str = "",
    is_active: str = "all",
    premium: str = "all",
    locked: str = "all",
    sort_by: str = "created_at",
    sort_dir: str = "desc",
    page: int = 1,
    page_size: int = 20,
) -> AdminUserListResponse:
    s = get_effective_pricing(db)
    now = utcnow()
    stmt = select(User).where(User.is_admin.is_(False))
    q_clean = q.strip().lower()
    if q_clean:
        pattern = f"%{q_clean}%"
        stmt = stmt.where(
            func.lower(User.email).like(pattern)
            | func.lower(User.name).like(pattern)
            | func.lower(User.id).like(pattern)
        )
    if is_active == "true":
        stmt = stmt.where(User.is_active.is_(True))
    elif is_active == "false":
        stmt = stmt.where(User.is_active.is_(False))

    users = list(db.scalars(stmt))
    ents_by_user, qr_counts, session_counts = _user_aggregates(db, [u.id for u in users], now)

    summaries = [
        _build_user_summary(
            u,
            ents_by_user.get(u.id, []),
            qr_counts.get(u.id, 0),
            session_counts.get(u.id, 0),
            s,
            now,
        )
        for u in users
    ]

    if locked == "true":
        summaries = [x for x in summaries if x.is_locked]
    elif locked == "false":
        summaries = [x for x in summaries if not x.is_locked]

    if premium == "premium":
        summaries = [x for x in summaries if x.is_premium]
    elif premium == "free":
        summaries = [x for x in summaries if not x.is_premium]
    elif premium == "weekly":
        summaries = [x for x in summaries if x.premium_plan == "weekly"]
    elif premium == "monthly":
        summaries = [x for x in summaries if x.premium_plan == "monthly"]
    elif premium == "lifetime":
        summaries = [x for x in summaries if x.premium_plan == "lifetime"]
    elif premium == "expired":
        summaries = [
            x
            for x in summaries
            if not x.is_premium and len(ents_by_user.get(x.id, [])) > 0
        ]

    reverse = sort_dir.lower() != "asc"
    key_map = {
        "created_at": lambda x: x.created_at,
        "email": lambda x: x.email.lower(),
        "name": lambda x: x.name.lower(),
        "qr_count": lambda x: x.qr_count,
        "spent": lambda x: x.total_spent_cents,
    }
    key_fn = key_map.get(sort_by, key_map["created_at"])
    summaries.sort(key=key_fn, reverse=reverse)

    total = len(summaries)
    total_pages = max(1, math.ceil(total / page_size))
    page = min(max(1, page), total_pages)
    start = (page - 1) * page_size
    page_items = summaries[start : start + page_size]

    return AdminUserListResponse(
        items=page_items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def get_user_detail(db: Session, user_id: str) -> AdminUserDetail:
    s = get_effective_pricing(db)
    now = utcnow()
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")

    ents = list(
        db.scalars(
            select(Entitlement)
            .where(Entitlement.user_id == user.id)
            .order_by(Entitlement.created_at.desc())
        )
    )
    sessions = list(
        db.scalars(
            select(RefreshToken)
            .where(RefreshToken.user_id == user.id)
            .order_by(RefreshToken.created_at.desc())
            .limit(30)
        )
    )
    records = list(
        db.scalars(
            select(QrRecordRow)
            .where(QrRecordRow.user_id == user.id)
            .order_by(QrRecordRow.created_at.desc())
            .limit(25)
        )
    )

    scanned_count = db.scalar(
        select(func.count())
        .select_from(QrRecordRow)
        .where(QrRecordRow.user_id == user.id, QrRecordRow.bucket == "scanned")
    ) or 0
    generated_count = db.scalar(
        select(func.count())
        .select_from(QrRecordRow)
        .where(QrRecordRow.user_id == user.id, QrRecordRow.bucket == "generated")
    ) or 0
    favorite_count = db.scalar(
        select(func.count())
        .select_from(QrRecordRow)
        .where(QrRecordRow.user_id == user.id, QrRecordRow.is_favorite.is_(True))
    ) or 0
    active_sessions = db.scalar(
        select(func.count())
        .select_from(RefreshToken)
        .where(
            RefreshToken.user_id == user.id,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > now,
        )
    ) or 0

    try:
        settings_dict = json.loads(user.settings_json or "{}")
        if not isinstance(settings_dict, dict):
            settings_dict = {}
    except json.JSONDecodeError:
        settings_dict = {}

    summary = _build_user_summary(
        user,
        ents,
        scanned_count + generated_count,
        active_sessions,
        s,
        now,
    )

    return AdminUserDetail(
        user=summary,
        token_version=user.token_version,
        settings=settings_dict,
        entitlements=[_to_entitlement_out(e, user, s, now) for e in ents],
        sessions=[
            AdminSessionOut(
                id=t.id,
                family_id=t.family_id,
                device=t.device,
                created_at=aware(t.created_at) or now,
                expires_at=aware(t.expires_at) or now,
                revoked_at=aware(t.revoked_at),
                is_active=t.revoked_at is None and (aware(t.expires_at) or now) > now,
            )
            for t in sessions
        ],
        scanned_count=scanned_count,
        generated_count=generated_count,
        favorite_count=favorite_count,
        recent_records=[
            AdminQrRecordOut(
                id=r.id,
                user_id=r.user_id,
                user_email=user.email,
                bucket=r.bucket,
                type=r.type,
                title=r.title,
                content=r.content,
                created_at=aware(r.created_at) or now,
                is_favorite=r.is_favorite,
                source=r.source,
                format=r.format,
            )
            for r in records
        ],
    )


def create_user(db: Session, body: AdminCreateUserRequest) -> AdminUserSummary:
    if body.is_admin:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot create admin users from user management")
    if get_by_email(db, body.email):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    user = User(
        email=body.email,
        name=body.name.strip(),
        password_hash=hash_password(body.password),
        is_active=body.is_active,
        is_admin=False,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    db.refresh(user)
    return _build_single_user_summary(db, user)


def update_user(db: Session, user_id: str, body: AdminUpdateUserRequest, current_admin: User) -> AdminUserSummary:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")

    if user.id == current_admin.id:
        if body.is_admin is False:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot remove your own admin role")
        if body.is_active is False:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot deactivate your own account")

    if not user.is_admin and body.is_admin is True:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot grant admin privileges to a normal user")

    if body.email is not None and body.email != user.email:
        existing = get_by_email(db, body.email)
        if existing and existing.id != user.id:
            raise HTTPException(status.HTTP_409_CONFLICT, "Another account already uses this email")
        user.email = body.email

    if body.name is not None:
        user.name = body.name.strip()

    revoke_sessions = body.force_logout_all

    if body.is_active is not None:
        user.is_active = body.is_active
        if not body.is_active:
            revoke_sessions = True

    if body.is_admin is not None:
        user.is_admin = body.is_admin

    if body.unlock:
        user.failed_logins = 0
        user.locked_until = None

    if body.new_password:
        user.password_hash = hash_password(body.new_password)
        revoke_sessions = True

    if revoke_sessions:
        user.token_version += 1
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )

    db.commit()
    db.refresh(user)
    return _build_single_user_summary(db, user)


def delete_user(db: Session, user_id: str, current_admin: User) -> None:
    if user_id == current_admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot delete your own currently signed-in admin account")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    db.delete(user)
    db.commit()


def revoke_user_sessions(db: Session, user_id: str) -> int:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    user.token_version += 1
    res = db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    db.commit()
    return res.rowcount or 0


def list_entitlements(
    db: Session,
    *,
    q: str = "",
    status_filter: str = "all",
    platform: str = "all",
    kind: str = "all",
    page: int = 1,
    page_size: int = 20,
) -> AdminEntitlementListResponse:
    s = get_effective_pricing(db)
    now = utcnow()
    rows = db.execute(
        select(Entitlement, User).join(User, Entitlement.user_id == User.id).order_by(Entitlement.created_at.desc())
    ).all()

    q_clean = q.strip().lower()
    items: list[AdminEntitlementOut] = []
    for ent, user in rows:
        if status_filter != "all" and ent.status != status_filter:
            continue
        if platform != "all" and ent.platform != platform:
            continue
        if kind != "all" and ent.kind != kind:
            continue
        if q_clean:
            haystack = f"{user.email} {user.name} {ent.product_id} {ent.purchase_ref} {ent.user_id}".lower()
            if q_clean not in haystack:
                continue
        items.append(_to_entitlement_out(ent, user, s, now))

    filtered_revenue_cents = sum(x.amount_cents for x in items if x.status != "revoked")
    total = len(items)
    total_pages = max(1, math.ceil(total / page_size))
    page = min(max(1, page), total_pages)
    start = (page - 1) * page_size

    return AdminEntitlementListResponse(
        items=items[start : start + page_size],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        filtered_revenue_cents=filtered_revenue_cents,
    )


def get_entitlement(db: Session, entitlement_id: str) -> AdminEntitlementOut:
    s = get_effective_pricing(db)
    ent = db.get(Entitlement, entitlement_id)
    if ent is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entitlement not found")
    user = db.get(User, ent.user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Owner user not found")
    return _to_entitlement_out(ent, user, s)


def create_entitlement(db: Session, body: AdminCreateEntitlementRequest) -> AdminEntitlementOut:
    s = get_effective_pricing(db)
    user = db.get(User, body.user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")

    purchase_ref = (body.purchase_ref or "").strip() or f"admin-{uuid.uuid4()}"
    existing = db.scalar(select(Entitlement).where(Entitlement.purchase_ref == purchase_ref))
    if existing is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "An entitlement with this purchase_ref already exists")

    expires_at = body.expires_at
    if body.kind == "subscription" and expires_at is None and body.status == "active":
        days = 7 if (body.product_id.strip() == s.weekly_product_id or "weekly" in body.product_id.lower()) else 30
        expires_at = utcnow() + timedelta(days=days)
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    default_sub_price = (
        s.weekly_price_cents
        if (body.product_id.strip() == s.weekly_product_id or "weekly" in body.product_id.lower())
        else s.monthly_price_cents
    )
    amount_cents = (
        body.amount_cents
        if body.amount_cents is not None
        else s.product_prices_cents.get(
            body.product_id,
            s.lifetime_price_cents if body.kind == "lifetime" else default_sub_price,
        )
    )

    ent = Entitlement(
        user_id=user.id,
        platform=body.platform,
        product_id=body.product_id.strip(),
        kind=body.kind,
        purchase_ref=purchase_ref,
        status=body.status,
        amount_cents=amount_cents,
        currency=body.currency.strip().upper() or s.currency,
        expires_at=expires_at,
    )
    db.add(ent)
    db.commit()
    db.refresh(ent)
    return _to_entitlement_out(ent, user, s)


def update_entitlement(db: Session, entitlement_id: str, body: AdminUpdateEntitlementRequest) -> AdminEntitlementOut:
    s = get_effective_pricing(db)
    ent = db.get(Entitlement, entitlement_id)
    if ent is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entitlement not found")
    user = db.get(User, ent.user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Owner user not found")

    if body.platform is not None:
        ent.platform = body.platform
    if body.product_id is not None:
        ent.product_id = body.product_id.strip()
    if body.kind is not None:
        ent.kind = body.kind
    if body.status is not None:
        ent.status = body.status
    if body.clear_expires_at:
        ent.expires_at = None
    elif body.expires_at is not None:
        exp = body.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        ent.expires_at = exp
    if body.amount_cents is not None:
        ent.amount_cents = body.amount_cents
    if body.currency is not None:
        ent.currency = body.currency.strip().upper() or s.currency

    ent.last_verified_at = utcnow()
    db.commit()
    db.refresh(ent)
    return _to_entitlement_out(ent, user, s)


def get_pricing(db: Session) -> AdminPricingOut:
    p = get_effective_pricing(db)
    return AdminPricingOut(
        free_product_id=p.free_product_id,
        weekly_product_id=p.weekly_product_id,
        monthly_product_id=p.monthly_product_id,
        lifetime_product_id=p.lifetime_product_id,
        weekly_price_cents=p.weekly_price_cents,
        monthly_price_cents=p.monthly_price_cents,
        lifetime_price_cents=p.lifetime_price_cents,
        free_title=p.free_title,
        weekly_title=p.weekly_title,
        monthly_title=p.monthly_title,
        lifetime_title=p.lifetime_title,
        free_max_scans=p.free_max_scans,
        currency=p.currency,
        updated_at=p.updated_at,
    )


def update_pricing(db: Session, body: AdminUpdatePricingRequest) -> AdminPricingOut:
    p = get_effective_pricing(db)
    row = db.get(PricingConfig, "default")
    if row is None:
        row = PricingConfig(
            id="default",
            weekly_price_cents=p.weekly_price_cents,
            monthly_price_cents=p.monthly_price_cents,
            lifetime_price_cents=p.lifetime_price_cents,
            free_title=p.free_title,
            weekly_title=p.weekly_title,
            monthly_title=p.monthly_title,
            lifetime_title=p.lifetime_title,
            free_max_scans=p.free_max_scans,
            currency=p.currency,
        )
        db.add(row)
    if body.weekly_price_cents is not None:
        row.weekly_price_cents = body.weekly_price_cents
    if body.monthly_price_cents is not None:
        row.monthly_price_cents = body.monthly_price_cents
    if body.lifetime_price_cents is not None:
        row.lifetime_price_cents = body.lifetime_price_cents
    if body.free_title is not None:
        row.free_title = body.free_title.strip()
    if body.weekly_title is not None:
        row.weekly_title = body.weekly_title.strip()
    if body.monthly_title is not None:
        row.monthly_title = body.monthly_title.strip()
    if body.lifetime_title is not None:
        row.lifetime_title = body.lifetime_title.strip()
    if body.free_max_scans is not None:
        row.free_max_scans = body.free_max_scans
    if body.currency is not None:
        row.currency = body.currency.strip().upper()
    row.updated_at = utcnow()
    db.commit()
    db.refresh(row)
    return get_pricing(db)


def delete_entitlement(db: Session, entitlement_id: str) -> None:
    ent = db.get(Entitlement, entitlement_id)
    if ent is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entitlement not found")
    db.delete(ent)
    db.commit()


def list_qr_records(
    db: Session,
    *,
    q: str = "",
    bucket: str = "all",
    qr_type: str = "all",
    user_id: str = "",
    page: int = 1,
    page_size: int = 25,
) -> AdminQrRecordListResponse:
    now = utcnow()
    stmt = select(QrRecordRow, User.email).join(User, QrRecordRow.user_id == User.id)
    if bucket in ("scanned", "generated"):
        stmt = stmt.where(QrRecordRow.bucket == bucket)
    if qr_type != "all":
        stmt = stmt.where(QrRecordRow.type == qr_type)
    if user_id.strip():
        stmt = stmt.where(QrRecordRow.user_id == user_id.strip())
    q_clean = q.strip().lower()
    if q_clean:
        pattern = f"%{q_clean}%"
        stmt = stmt.where(
            func.lower(QrRecordRow.title).like(pattern)
            | func.lower(QrRecordRow.content).like(pattern)
            | func.lower(User.email).like(pattern)
        )

    stmt = stmt.order_by(QrRecordRow.created_at.desc())
    rows = db.execute(stmt).all()
    total = len(rows)
    total_pages = max(1, math.ceil(total / page_size))
    page = min(max(1, page), total_pages)
    start = (page - 1) * page_size
    page_rows = rows[start : start + page_size]

    return AdminQrRecordListResponse(
        items=[
            AdminQrRecordOut(
                id=r.id,
                user_id=r.user_id,
                user_email=email,
                bucket=r.bucket,
                type=r.type,
                title=r.title,
                content=r.content,
                created_at=aware(r.created_at) or now,
                is_favorite=r.is_favorite,
                source=r.source,
                format=r.format,
            )
            for r, email in page_rows
        ],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def delete_qr_record(db: Session, user_id: str, record_id: str) -> None:
    res = db.execute(
        delete(QrRecordRow).where(QrRecordRow.user_id == user_id, QrRecordRow.id == record_id)
    )
    db.commit()
    if (res.rowcount or 0) == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "QR record not found")
