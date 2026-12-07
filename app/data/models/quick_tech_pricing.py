from datetime import datetime

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ...core.quick_tech_database import Base
from ...core.quick_tech_security import utcnow


class PricingConfig(Base):
    __tablename__ = "pricing_configs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default="default")
    monthly_price_cents: Mapped[int] = mapped_column(Integer)
    lifetime_price_cents: Mapped[int] = mapped_column(Integer)
    monthly_title: Mapped[str] = mapped_column(String(80), default="Pro Monthly")
    lifetime_title: Mapped[str] = mapped_column(String(80), default="Pro Lifetime")
    currency: Mapped[str] = mapped_column(String(8), default="BDT")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
