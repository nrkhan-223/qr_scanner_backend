from collections.abc import Iterator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .quick_tech_config import get_settings


class Base(DeclarativeBase):
    pass


def _make_engine(url: str):
    return create_engine(
        url,
        future=True,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
        pool_recycle=1800,
    )


engine = _make_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def register_models() -> None:
    """Import all ORM models so they register on Base.metadata."""
    from ..data.models import (  # noqa: F401
        quick_tech_entitlement,
        quick_tech_pricing,
        quick_tech_qr_record,
        quick_tech_refresh_token,
        quick_tech_user,
    )


def _ensure_schema_columns() -> None:
    """Safely backfill new columns on databases created before Alembic adoption."""
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    stmts: list[str] = []
    if "users" in tables:
        user_cols = {c["name"] for c in insp.get_columns("users")}
        if "is_admin" not in user_cols:
            stmts.append("ALTER TABLE users ADD COLUMN is_admin BOOLEAN NOT NULL DEFAULT false")
    if "entitlements" in tables:
        ent_cols = {c["name"] for c in insp.get_columns("entitlements")}
        if "amount_cents" not in ent_cols:
            stmts.append("ALTER TABLE entitlements ADD COLUMN amount_cents INTEGER")
        if "currency" not in ent_cols:
            stmts.append("ALTER TABLE entitlements ADD COLUMN currency VARCHAR(8) NOT NULL DEFAULT 'BDT'")
    if stmts:
        with engine.begin() as conn:
            for sql in stmts:
                conn.execute(text(sql))


def init_db() -> None:
    register_models()
    Base.metadata.create_all(bind=engine)
    _ensure_schema_columns()


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
