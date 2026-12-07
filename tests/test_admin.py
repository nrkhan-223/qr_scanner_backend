import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://postgres:postgres@localhost:5432/quick_qr_test")
os.environ["MAX_FAILED_LOGINS"] = "3"
os.environ["ADMIN_EMAIL"] = "admin@quicktech.dev"
os.environ["ADMIN_PASSWORD"] = "AdminPass123"
os.environ["MONTHLY_PRICE_CENTS"] = "19900"
os.environ["LIFETIME_PRICE_CENTS"] = "99900"
os.environ["DEFAULT_CURRENCY"] = "BDT"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import quick_tech_database as db_mod
from app.core.quick_tech_config import get_settings
from app.main import create_app


@pytest.fixture()
def client(monkeypatch):
    get_settings.cache_clear()
    test_pg_url = os.environ.get("TEST_DATABASE_URL")
    use_sqlite = True
    test_engine = None

    if test_pg_url:
        try:
            eng = create_engine(test_pg_url, future=True)
            with eng.connect():
                pass
            test_engine = eng
            use_sqlite = False
        except OperationalError:
            use_sqlite = True

    if use_sqlite:
        test_engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            future=True,
        )

    TestingSessionLocal = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(db_mod, "engine", test_engine)
    monkeypatch.setattr(db_mod, "SessionLocal", TestingSessionLocal)

    import app.main as main_mod

    monkeypatch.setattr(main_mod, "SessionLocal", TestingSessionLocal)

    db_mod.Base.metadata.drop_all(bind=test_engine)
    app = create_app()

    def _override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[db_mod.get_db] = _override_get_db

    with TestClient(app) as c:
        yield c

    db_mod.Base.metadata.drop_all(bind=test_engine)
    get_settings.cache_clear()


def hdr(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def login(c: TestClient, email: str, password: str, path: str = "/api/v1/admin/login") -> dict:
    r = c.post(path, json={"email": email, "password": password, "device": "test"})
    assert r.status_code == 200, r.text
    return r.json()


def reg(c: TestClient, email: str, password: str = "Passw0rd123", name: str = "User") -> dict:
    r = c.post("/api/v1/auth/register", json={"email": email, "password": password, "name": name})
    assert r.status_code == 201, r.text
    return r.json()


def test_admin_ui_served(client: TestClient):
    r = client.get("/admin")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "Quick QR Admin" in r.text


def test_mobile_pricing_endpoint_returns_bdt(client: TestClient):
    r = client.get("/api/v1/premium/plans")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["currency"] == "BDT"
    assert data["currency_symbol"] == "৳"
    assert len(data["plans"]) == 2
    monthly = next(p for p in data["plans"] if p["billing_period"] == "monthly")
    lifetime = next(p for p in data["plans"] if p["billing_period"] == "lifetime")
    assert monthly["price_cents"] == 19900
    assert monthly["amount"] == 199.0
    assert monthly["formatted_price"] == "৳199.00"
    assert lifetime["price_cents"] == 99900
    assert lifetime["formatted_price"] == "৳999.00"


def test_admin_can_edit_pricing_and_mobile_plans_update(client: TestClient):
    admin = login(client, "admin@quicktech.dev", "AdminPass123")
    ah = hdr(admin["access_token"])

    p0 = client.get("/api/v1/admin/pricing", headers=ah)
    assert p0.status_code == 200
    assert p0.json()["monthly_price_cents"] == 19900
    assert p0.json()["currency"] == "BDT"

    upd = client.patch(
        "/api/v1/admin/pricing",
        headers=ah,
        json={
            "monthly_price_cents": 24900,
            "lifetime_price_cents": 129900,
            "monthly_title": "Quick QR Pro Monthly",
            "lifetime_title": "Quick QR Pro Lifetime",
            "currency": "BDT",
        },
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["monthly_price_cents"] == 24900
    assert upd.json()["lifetime_price_cents"] == 129900

    # Mobile pricing API reflects updated values immediately
    plans = client.get("/api/v1/premium/plans").json()["plans"]
    monthly = next(x for x in plans if x["billing_period"] == "monthly")
    lifetime = next(x for x in plans if x["billing_period"] == "lifetime")
    assert monthly["title"] == "Quick QR Pro Monthly"
    assert monthly["formatted_price"] == "৳249.00"
    assert lifetime["formatted_price"] == "৳1,299.00"

    # Admin stats also reflect updated prices
    stats = client.get("/api/v1/admin/stats", headers=ah).json()
    assert stats["monthly_price_cents"] == 24900
    assert stats["lifetime_price_cents"] == 129900


def test_admin_auth_and_permissions(client: TestClient):
    # Unauthenticated rejected
    assert client.get("/api/v1/admin/stats").status_code == 401

    # Regular user gets 403
    user = reg(client, "user@example.com")
    assert user["user"]["is_admin"] is False
    assert client.get("/api/v1/admin/stats", headers=hdr(user["access_token"])).status_code == 403
    assert client.get("/api/v1/admin/users", headers=hdr(user["access_token"])).status_code == 403

    # Regular user is rejected on dedicated admin login endpoint
    assert client.post(
        "/api/v1/admin/login",
        json={"email": "user@example.com", "password": "Passw0rd123", "device": "test"},
    ).status_code == 403

    # Bootstrapped admin logs in and succeeds
    admin = login(client, "admin@quicktech.dev", "AdminPass123")
    assert admin["user"]["is_admin"] is True
    r = client.get("/api/v1/admin/stats", headers=hdr(admin["access_token"]))
    assert r.status_code == 200, r.text
    assert r.json()["admin_users"] == 1


def test_revenue_and_dashboard_stats(client: TestClient):
    admin = login(client, "admin@quicktech.dev", "AdminPass123")
    ah = hdr(admin["access_token"])

    u1 = reg(client, "alice@example.com", name="Alice")
    u2 = reg(client, "bob@example.com", name="Bob")
    u3 = reg(client, "carol@example.com", name="Carol")

    # Alice buys monthly ($4.99), Bob buys lifetime ($29.99), Carol has a revoked monthly ($4.99)
    assert client.post(
        "/api/v1/premium/verify",
        headers=hdr(u1["access_token"]),
        json={"platform": "google", "product_id": "quick_qr_pro_monthly", "token": "mock-sub-alice"},
    ).status_code == 200
    assert client.post(
        "/api/v1/premium/verify",
        headers=hdr(u2["access_token"]),
        json={"platform": "apple", "product_id": "quick_qr_pro_lifetime", "token": "mock-life-bob"},
    ).status_code == 200
    assert client.post(
        "/api/v1/premium/verify",
        headers=hdr(u3["access_token"]),
        json={"platform": "google", "product_id": "quick_qr_pro_monthly", "token": "mock-revoked-carol"},
    ).status_code == 402

    # Sync some QR records
    assert client.post(
        "/api/v1/sync/records",
        headers=hdr(u1["access_token"]),
        json={
            "bucket": "scanned",
            "records": [
                {
                    "id": "qr-1",
                    "type": "url",
                    "title": "Docs",
                    "content": "https://example.com",
                    "createdAt": "2026-12-07T10:00:00Z",
                    "isFavorite": True,
                    "source": "camera",
                }
            ],
        },
    ).status_code == 200

    stats = client.get("/api/v1/admin/stats", headers=ah).json()
    assert stats["total_users"] == 4  # admin + 3 users
    assert stats["active_premium_users"] == 2
    assert stats["active_subscriptions"] == 1
    assert stats["active_lifetime"] == 1
    assert stats["revoked_entitlements"] == 1
    assert stats["currency"] == "BDT"
    assert stats["total_revenue_cents"] == 19900 + 99900
    assert stats["revoked_revenue_cents"] == 19900
    assert stats["gross_revenue_cents"] == 19900 + 99900 + 19900
    assert stats["estimated_mrr_cents"] == 19900
    assert stats["monthly_revenue_cents"] == 19900
    assert stats["lifetime_revenue_cents"] == 99900
    assert stats["total_qr_records"] == 1
    assert stats["scanned_records"] == 1
    assert stats["favorite_records"] == 1
    assert len(stats["daily_series"]) == 14


def test_user_crud_lock_unlock_and_cascade_delete(client: TestClient):
    admin = login(client, "admin@quicktech.dev", "AdminPass123")
    ah = hdr(admin["access_token"])
    admin_id = admin["user"]["id"]

    # Create user via admin
    created = client.post(
        "/api/v1/admin/users",
        headers=ah,
        json={"email": "dave@example.com", "name": "Dave", "password": "Password123", "is_active": True, "is_admin": False},
    )
    assert created.status_code == 201, created.text
    dave_id = created.json()["id"]

    # List & filter
    listed = client.get("/api/v1/admin/users?q=dave", headers=ah).json()
    assert listed["total"] == 1 and listed["items"][0]["email"] == "dave@example.com"

    # Trigger lockout on Dave
    for _ in range(3):
        client.post("/api/v1/auth/login", json={"email": "dave@example.com", "password": "WrongPassword1"})
    assert client.post("/api/v1/auth/login", json={"email": "dave@example.com", "password": "Password123"}).status_code == 429

    # Filter locked users
    locked_res = client.get("/api/v1/admin/users?locked=true", headers=ah).json()
    assert locked_res["total"] == 1 and locked_res["items"][0]["id"] == dave_id

    # Unlock + edit name + reset password
    upd = client.patch(
        f"/api/v1/admin/users/{dave_id}",
        headers=ah,
        json={"name": "David Updated", "unlock": True, "new_password": "NewPassword123"},
    )
    assert upd.status_code == 200
    assert upd.json()["name"] == "David Updated"
    assert upd.json()["is_locked"] is False

    dave_tok = login(client, "dave@example.com", "NewPassword123", path="/api/v1/auth/login")["access_token"]

    # Deactivating user invalidates their active access token
    assert client.patch(f"/api/v1/admin/users/{dave_id}", headers=ah, json={"is_active": False}).status_code == 200
    assert client.get("/api/v1/users/me", headers=hdr(dave_tok)).status_code == 401

    # Inspect detail
    detail = client.get(f"/api/v1/admin/users/{dave_id}", headers=ah).json()
    assert detail["user"]["is_active"] is False

    # Prevent self-demotion, self-deactivation, and self-deletion
    assert client.patch(f"/api/v1/admin/users/{admin_id}", headers=ah, json={"is_admin": False}).status_code == 400
    assert client.patch(f"/api/v1/admin/users/{admin_id}", headers=ah, json={"is_active": False}).status_code == 400
    assert client.delete(f"/api/v1/admin/users/{admin_id}", headers=ah).status_code == 400

    # Delete Dave
    assert client.delete(f"/api/v1/admin/users/{dave_id}", headers=ah).status_code == 200
    assert client.get(f"/api/v1/admin/users/{dave_id}", headers=ah).status_code == 404


def test_entitlements_and_records_management(client: TestClient):
    admin = login(client, "admin@quicktech.dev", "AdminPass123")
    ah = hdr(admin["access_token"])

    u = reg(client, "eva@example.com", name="Eva")
    uid = u["user"]["id"]
    uh = hdr(u["access_token"])

    # Grant lifetime entitlement via admin
    grant = client.post(
        "/api/v1/admin/entitlements",
        headers=ah,
        json={
            "user_id": uid,
            "platform": "admin",
            "product_id": "quick_qr_pro_lifetime",
            "kind": "lifetime",
            "status": "active",
            "amount_cents": 1999,
        },
    )
    assert grant.status_code == 201, grant.text
    ent_id = grant.json()["id"]

    # User's /premium/status reflects admin-granted entitlement
    prem = client.get("/api/v1/premium/status", headers=uh).json()
    assert prem["is_premium"] is True
    assert prem["plan"] == "lifetime"
    assert prem["platform"] == "admin"

    # /premium/restore skips admin entitlements safely
    assert client.post("/api/v1/premium/restore", headers=uh).json()["is_premium"] is True

    # Get & Edit entitlement
    assert client.get(f"/api/v1/admin/entitlements/{ent_id}", headers=ah).status_code == 200
    patched = client.patch(
        f"/api/v1/admin/entitlements/{ent_id}",
        headers=ah,
        json={"status": "revoked", "amount_cents": 0},
    )
    assert patched.status_code == 200
    assert patched.json()["status"] == "revoked"
    assert client.get("/api/v1/premium/status", headers=uh).json()["is_premium"] is False

    # Delete entitlement
    assert client.delete(f"/api/v1/admin/entitlements/{ent_id}", headers=ah).status_code == 200
    assert client.get(f"/api/v1/admin/entitlements/{ent_id}", headers=ah).status_code == 404

    # Sync & delete QR record via admin
    client.post(
        "/api/v1/sync/records",
        headers=uh,
        json={
            "bucket": "generated",
            "records": [
                {
                    "id": "rec-99",
                    "type": "text",
                    "title": "Note",
                    "content": "Hello Admin",
                    "createdAt": "2026-12-07T11:00:00Z",
                    "isFavorite": False,
                    "source": "generated",
                }
            ],
        },
    )
    recs = client.get("/api/v1/admin/records?bucket=generated", headers=ah).json()
    assert recs["total"] == 1
    assert client.delete(f"/api/v1/admin/records/{uid}/rec-99", headers=ah).status_code == 200
    assert client.get("/api/v1/admin/records?bucket=generated", headers=ah).json()["total"] == 0
