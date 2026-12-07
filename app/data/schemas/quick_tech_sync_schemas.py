"""Wire format = the JSON produced by QrRecord.toJson() / QrStyle.toJson() in the Flutter app."""
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

Bucket = Literal["scanned", "generated"]
QrTypeName = Literal[
    "url", "wifi", "contact", "text", "barcode", "whatsapp", "phone", "email", "sms", "location", "calendar"
]


class RecordIn(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    type: QrTypeName = "text"
    title: str = Field(default="", max_length=300)
    content: str = Field(max_length=8000)
    createdAt: datetime
    isFavorite: bool = False
    source: Literal["camera", "gallery", "generated"] = "camera"
    format: str | None = Field(default=None, max_length=32)
    style: dict[str, Any] | None = None

    @field_validator("createdAt")
    @classmethod
    def _ensure_utc(cls, v: datetime) -> datetime:
        # Naive timestamps would otherwise adopt the PostgreSQL server timezone.
        return v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v


class RecordOut(RecordIn):
    pass


class PushRequest(BaseModel):
    bucket: Bucket
    records: list[RecordIn] = Field(max_length=500)


class PushResponse(BaseModel):
    upserted: int
    wifi_passwords_stripped: int


class PullResponse(BaseModel):
    bucket: Bucket
    records: list[RecordOut]
    server_time: datetime


class SettingsPayload(BaseModel):
    settings: dict[str, Any]
