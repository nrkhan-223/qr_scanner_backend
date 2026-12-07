from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env.example", extra="ignore")

    app_name: str = "Quick QR Scanner API"
    app_env: str = "development"
    database_url: str = "postgresql+psycopg://postgres:123456@localhost:5432/quick_qr"

    jwt_secret: str = "dev-only-insecure-secret-change-me"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    refresh_token_days: int = 30

    max_failed_logins: int = 5
    lockout_minutes: int = 15

    cors_origins: str = "*"
    allow_wifi_password_sync: bool = False

    payment_mode: str = "mock"
    free_product_id: str = "quick_qr_free"
    free_max_scans: int = 10
    weekly_product_id: str = "quick_qr_pro_weekly"
    monthly_product_id: str = "quick_qr_pro_monthly"
    lifetime_product_id: str = "quick_qr_pro_lifetime"
    weekly_price_cents: int = 6900  # ৳69.00 (minor units / paisa)
    monthly_price_cents: int = 19900  # ৳199.00 (minor units / paisa)
    lifetime_price_cents: int = 99900  # ৳999.00 (minor units / paisa)
    default_currency: str = "BDT"

    admin_email: str = ""
    admin_password: str = ""

    google_package_name: str = ""
    google_service_account_file: str = ""  # path to JSON key of a service account with Play "View financial data" access

    apple_bundle_id: str = ""
    apple_issuer_id: str = ""
    apple_key_id: str = ""
    apple_private_key_path: str = ""  # .p8 file from App Store Connect > Keys > In-App Purchase
    apple_environment: str = "production"  # production | sandbox (production falls back to sandbox on 404)

    @field_validator("database_url")
    @classmethod
    def _normalize_db_url(cls, v: str) -> str:
        v = v.strip()
        if v.startswith("postgres://"):
            v = "postgresql+psycopg://" + v[len("postgres://"):]
        elif v.startswith("postgresql://"):
            v = "postgresql+psycopg://" + v[len("postgresql://"):]
        if not v.startswith("postgresql+"):
            raise ValueError("DATABASE_URL must be a PostgreSQL URL (postgresql+psycopg://...)")
        return v

    @property
    def products(self) -> dict[str, str]:
        """product_id -> kind"""
        return {
            self.weekly_product_id: "subscription",
            self.monthly_product_id: "subscription",
            self.lifetime_product_id: "lifetime",
        }

    @property
    def product_prices_cents(self) -> dict[str, int]:
        """product_id -> price in cents"""
        return {
            self.weekly_product_id: self.weekly_price_cents,
            self.monthly_product_id: self.monthly_price_cents,
            self.lifetime_product_id: self.lifetime_price_cents,
        }

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.is_production and s.jwt_secret.startswith("dev-only"):
        raise RuntimeError("JWT_SECRET must be set to a strong random value in production")
    if s.is_production and s.payment_mode.lower() != "live":
        raise RuntimeError("PAYMENT_MODE must be 'live' in production")
    return s
