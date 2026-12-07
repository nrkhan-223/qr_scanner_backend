from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ...core.quick_tech_database import Base
from ...core.quick_tech_security import utcnow


class QrRecordRow(Base):
    """Cloud copy of the app's local `records` SQLite table (see LocalStore in lib/data/local)."""

    __tablename__ = "qr_records"
    __table_args__ = (Index("idx_qr_records_user_bucket", "user_id", "bucket", "created_at"),)

    # Client-generated UUID (unique per user, so composite PK).
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    bucket: Mapped[str] = mapped_column(String(16))  # scanned | generated
    type: Mapped[str] = mapped_column(String(24))
    title: Mapped[str] = mapped_column(String(300), default="")
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    is_favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(16), default="camera")
    format: Mapped[str | None] = mapped_column(String(32), nullable=True)
    style_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    user = relationship("User", back_populates="records")
