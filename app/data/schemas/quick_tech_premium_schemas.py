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
    plan: Literal["monthly", "lifetime"] | None = None
    expires_at: datetime | None = None  # null for lifetime
    platform: Literal["google", "apple", "admin"] | None = None


class PremiumPlanOut(BaseModel):
    product_id: str
    kind: Literal["subscription", "lifetime"]
    billing_period: Literal["monthly", "lifetime"]
    title: str
    price_cents: int
    amount: float
    currency: str
    currency_symbol: str
    formatted_price: str


class PremiumPlansResponse(BaseModel):
    currency: str
    currency_symbol: str
    plans: list[PremiumPlanOut]
