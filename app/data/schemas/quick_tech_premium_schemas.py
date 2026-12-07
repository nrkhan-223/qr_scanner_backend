from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class VerifyPurchaseRequest(BaseModel):
    platform: Literal["google", "apple"]
    product_id: str = Field(max_length=100)
    # google: purchaseToken (PurchaseDetails.verificationData.serverVerificationData)
    # apple : transactionId / originalTransactionId
    token: str = Field(min_length=1, max_length=512)


class PremiumStatus(BaseModel):
    is_premium: bool
    plan: Literal["free", "weekly", "monthly", "lifetime"] | None = None
    expires_at: datetime | None = None  # null for lifetime / free
    platform: Literal["google", "apple", "admin"] | None = None
    max_scans: int | None = None  # null = unlimited (Pro)
    used_scans: int = 0
    remaining_scans: int | None = None  # null = unlimited (Pro)
    is_unlimited_scans: bool = False


class PremiumPlanOut(BaseModel):
    product_id: str
    kind: Literal["free", "subscription", "lifetime"]
    billing_period: Literal["free", "weekly", "monthly", "lifetime"]
    title: str
    price_cents: int
    amount: float
    currency: str
    currency_symbol: str
    formatted_price: str
    max_scans: int | None = None
    is_unlimited_scans: bool = True


class PremiumPlansResponse(BaseModel):
    currency: str
    currency_symbol: str
    free_max_scans: int
    plans: list[PremiumPlanOut]
