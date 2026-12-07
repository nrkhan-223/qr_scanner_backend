from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...core.quick_tech_security import utcnow
from ...data.models.quick_tech_entitlement import Entitlement
from ...data.models.quick_tech_user import User
from ...data.repositories.quick_tech_user_repository import aware
from ...data.schemas.quick_tech_premium_schemas import PremiumStatus
from . import quick_tech_store_verifiers as verifiers


def _is_live(e: Entitlement) -> bool:
    if e.status != "active":
        return False
    exp = aware(e.expires_at)
    return exp is None or exp > utcnow()


def get_status(db: Session, user: User) -> PremiumStatus:
    rows = [e for e in db.scalars(select(Entitlement).where(Entitlement.user_id == user.id)) if _is_live(e)]
    if not rows:
        return PremiumStatus(is_premium=False)
    # lifetime wins; otherwise the subscription that expires last
    best = next((e for e in rows if e.kind == "lifetime"), None) or max(
        rows, key=lambda e: aware(e.expires_at) or datetime.max.replace(tzinfo=timezone.utc)
    )
    return PremiumStatus(
        is_premium=True,
        plan="lifetime" if best.kind == "lifetime" else "monthly",
        expires_at=aware(best.expires_at),
        platform=best.platform,
    )


def verify_and_store(db: Session, user: User, platform: str, product_id: str, token: str) -> PremiumStatus:
    vp = verifiers.verify_purchase(platform, product_id, token)
    existing = db.scalar(select(Entitlement).where(Entitlement.purchase_ref == vp.ref))
    if existing and existing.user_id != user.id:
        # A store purchase can only be linked to one account (prevents sharing one purchase).
        raise HTTPException(status.HTTP_409_CONFLICT, "This purchase is already linked to another account")
    if existing is None:
        existing = Entitlement(user_id=user.id, platform=platform, purchase_ref=vp.ref, product_id=product_id, kind=vp.kind, status=vp.state)
        db.add(existing)
    existing.status = vp.state
    existing.expires_at = vp.expires_at
    existing.last_verified_at = utcnow()
    db.commit()
    if vp.state != "active":
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, f"Purchase is {vp.state}")
    return get_status(db, user)


def refresh(db: Session, user: User) -> PremiumStatus:
    """Re-check stored purchases with the store (renewals, refunds, chargebacks). Call on app start / restore."""
    for e in list(db.scalars(select(Entitlement).where(Entitlement.user_id == user.id))):
        if e.kind == "lifetime" and e.status == "revoked":
            continue
        try:
            vp = verifiers.verify_purchase(e.platform, e.product_id, e.purchase_ref)
        except HTTPException as ex:
            if ex.status_code == status.HTTP_402_PAYMENT_REQUIRED:
                e.status = "revoked"  # store no longer knows the purchase
                e.last_verified_at = utcnow()
            continue  # network/config errors: keep last known state
        e.status, e.expires_at, e.last_verified_at = vp.state, vp.expires_at, utcnow()
    db.commit()
    return get_status(db, user)
