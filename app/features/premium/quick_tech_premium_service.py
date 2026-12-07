from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...core.quick_tech_config import get_settings
from ...core.quick_tech_security import utcnow
from ...data.models.quick_tech_entitlement import Entitlement
from ...data.models.quick_tech_pricing import PricingConfig
from ...data.models.quick_tech_user import User
from ...data.repositories.quick_tech_user_repository import aware
from ...data.schemas.quick_tech_premium_schemas import (
    PremiumPlanOut,
    PremiumPlansResponse,
    PremiumStatus,
)
from . import quick_tech_store_verifiers as verifiers

_CURRENCY_SYMBOLS = {
    "BDT": "৳",
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "INR": "₹",
}


@dataclass
class EffectivePricing:
    monthly_product_id: str
    lifetime_product_id: str
    monthly_price_cents: int
    lifetime_price_cents: int
    monthly_title: str
    lifetime_title: str
    currency: str
    updated_at: datetime | None = None

    @property
    def product_prices_cents(self) -> dict[str, int]:
        return {
            self.monthly_product_id: self.monthly_price_cents,
            self.lifetime_product_id: self.lifetime_price_cents,
        }


def get_effective_pricing(db: Session) -> EffectivePricing:
    s = get_settings()
    row = db.get(PricingConfig, "default")
    if row is None:
        return EffectivePricing(
            monthly_product_id=s.monthly_product_id,
            lifetime_product_id=s.lifetime_product_id,
            monthly_price_cents=s.monthly_price_cents,
            lifetime_price_cents=s.lifetime_price_cents,
            monthly_title="Pro Monthly",
            lifetime_title="Pro Lifetime",
            currency=(s.default_currency or "BDT").strip().upper(),
            updated_at=None,
        )
    return EffectivePricing(
        monthly_product_id=s.monthly_product_id,
        lifetime_product_id=s.lifetime_product_id,
        monthly_price_cents=row.monthly_price_cents,
        lifetime_price_cents=row.lifetime_price_cents,
        monthly_title=row.monthly_title,
        lifetime_title=row.lifetime_title,
        currency=(row.currency or s.default_currency or "BDT").strip().upper(),
        updated_at=aware(row.updated_at),
    )


def _format_price(price_cents: int, currency: str) -> tuple[str, str]:
    code = currency.strip().upper() or "BDT"
    symbol = _CURRENCY_SYMBOLS.get(code, f"{code} ")
    amount = price_cents / 100
    return symbol, f"{symbol}{amount:,.2f}"


def get_plans(db: Session) -> PremiumPlansResponse:
    p = get_effective_pricing(db)
    m_sym, m_fmt = _format_price(p.monthly_price_cents, p.currency)
    _, l_fmt = _format_price(p.lifetime_price_cents, p.currency)
    plans = [
        PremiumPlanOut(
            product_id=p.monthly_product_id,
            kind="subscription",
            billing_period="monthly",
            title=p.monthly_title,
            price_cents=p.monthly_price_cents,
            amount=round(p.monthly_price_cents / 100, 2),
            currency=p.currency,
            currency_symbol=m_sym,
            formatted_price=m_fmt,
        ),
        PremiumPlanOut(
            product_id=p.lifetime_product_id,
            kind="lifetime",
            billing_period="lifetime",
            title=p.lifetime_title,
            price_cents=p.lifetime_price_cents,
            amount=round(p.lifetime_price_cents / 100, 2),
            currency=p.currency,
            currency_symbol=m_sym,
            formatted_price=l_fmt,
        ),
    ]
    return PremiumPlansResponse(currency=p.currency, currency_symbol=m_sym, plans=plans)


def _is_live(e: Entitlement) -> bool:
    if e.status != "active":
        return False
    exp = aware(e.expires_at)
    return exp is None or exp > utcnow()


def get_status(db: Session, user: User) -> PremiumStatus:
    rows = [e for e in db.scalars(select(Entitlement).where(Entitlement.user_id == user.id)) if _is_live(e)]
    if not rows:
        return PremiumStatus(is_premium=False)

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
        raise HTTPException(status.HTTP_409_CONFLICT, "This purchase is already linked to another account")
    pricing = get_effective_pricing(db)
    default_price = pricing.product_prices_cents.get(product_id)
    if existing is None:
        existing = Entitlement(
            user_id=user.id,
            platform=platform,
            purchase_ref=vp.ref,
            product_id=product_id,
            kind=vp.kind,
            status=vp.state,
            amount_cents=default_price,
            currency=pricing.currency,
        )
        db.add(existing)
    elif existing.amount_cents is None and default_price is not None:
        existing.amount_cents = default_price
    existing.status = vp.state
    existing.expires_at = vp.expires_at
    existing.last_verified_at = utcnow()
    db.commit()
    if vp.state != "active":
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, f"Purchase is {vp.state}")
    return get_status(db, user)


def refresh(db: Session, user: User) -> PremiumStatus:
    for e in list(db.scalars(select(Entitlement).where(Entitlement.user_id == user.id))):
        if e.platform == "admin":
            continue
        if e.kind == "lifetime" and e.status == "revoked":
            continue
        try:
            vp = verifiers.verify_purchase(e.platform, e.product_id, e.purchase_ref)
        except HTTPException as ex:
            if ex.status_code == status.HTTP_402_PAYMENT_REQUIRED:
                e.status = "revoked"
                e.last_verified_at = utcnow()
            continue
        e.status, e.expires_at, e.last_verified_at = vp.state, vp.expires_at, utcnow()
    db.commit()
    return get_status(db, user)
