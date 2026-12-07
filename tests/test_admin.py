import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://postgres:postgres@localhost:5432/quick_qr_test")
os.environ["MAX_FAILED_LOGINS"] = "3"
os.environ["ADMIN_EMAIL"] = "admin@quicktech.dev"
os.environ["ADMIN_PASSWORD"] = "AdminPass123"
os.environ["WEEKLY_PRICE_CENTS"] = "6900"
os.environ["MONTHLY_PRICE_CENTS"] = "19900"
os.environ["LIFETIME_PRICE_CENTS"] = "99900"
os.environ["FREE_MAX_SCANS"] = "10"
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
    assert "users-role-filter" not in r.text
    assert "cu-admin" not in r.text
    assert "eu-admin" not in r.text


def test_mobile_pricing_endpoint_returns_bdt(client: TestClient):
    r = client.get("/api/v1/premium/plans")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["currency"] == "BDT"
    assert data["currency_symbol"] == "৳"
    assert data["free_max_scans"] == 10
    assert len(data["plans"]) == 4

    free = next(p for p in data["plans"] if p["billing_period"] == "free")
    weekly = next(p for p in data["plans"] if p["billing_period"] == "weekly")
    monthly = next(p for p in data["plans"] if p["billing_period"] == "monthly")
    lifetime = next(p for p in data["plans"] if p["billing_period"] == "lifetime")

    assert free["price_cents"] == 0
    assert free["max_scans"] == 10
    assert free["is_unlimited_scans"] is False

    assert weekly["price_cents"] == 6900
    assert weekly["formatted_price"] == "৳69.00"
    assert weekly["max_scans"] is None
    assert weekly["is_unlimited_scans"] is True

    assert monthly["price_cents"] == 19900
    assert monthly["amount"] == 199.0
    assert monthly["formatted_price"] == "৳199.00"
    assert monthly["is_unlimited_scans"] is True

    assert lifetime["price_cents"] == 99900
    assert lifetime["formatted_price"] == "৳999.00"
    assert lifetime["is_unlimited_scans"] is True


def test_admin_can_edit_pricing_and_mobile_plans_update(client: TestClient):
    admin = login(client, "admin@quicktech.dev", "AdminPass123")
    ah = hdr(admin["access_token"])

    p0 = client.get("/api/v1/admin/pricing", headers=ah)
    assert p0.status_code == 200
    assert p0.json()["weekly_price_cents"] == 6900
    assert p0.json()["monthly_price_cents"] == 19900
    assert p0.json()["free_max_scans"] == 10
    assert p0.json()["currency"] == "BDT"

    upd = client.patch(
        "/api/v1/admin/pricing",
        headers=ah,
        json={
            "free_title": "Free Starter",
            "free_max_scans": 25,
            "weekly_price_cents": 7900,
            "weekly_title": "Quick QR Pro Weekly",
            "monthly_price_cents": 24900,
            "lifetime_price_cents": 129900,
            "monthly_title": "Quick QR Pro Monthly",
            "lifetime_title": "Quick QR Pro Lifetime",
            "currency": "BDT",
        },
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["free_max_scans"] == 25
    assert upd.json()["weekly_price_cents"] == 7900
    assert upd.json()["monthly_price_cents"] == 24900
    assert upd.json()["lifetime_price_cents"] == 129900

    # Mobile pricing API reflects updated values immediately
    plans_res = client.get("/api/v1/premium/plans").json()
    assert plans_res["free_max_scans"] == 25
    plans = plans_res["plans"]
    free = next(x for x in plans if x["billing_period"] == "free")
    weekly = next(x for x in plans if x["billing_period"] == "weekly")
    monthly = next(x for x in plans if x["billing_period"] == "monthly")
    lifetime = next(x for x in plans if x["billing_period"] == "lifetime")
    assert free["title"] == "Free Starter"
    assert free["max_scans"] == 25
    assert weekly["title"] == "Quick QR Pro Weekly"
    assert weekly["formatted_price"] == "৳79.00"
    assert monthly["title"] == "Quick QR Pro Monthly"
    assert monthly["formatted_price"] == "৳249.00"
    assert lifetime["formatted_price"] == "৳1,299.00"

    # Admin stats also reflect updated prices & free scan limit
    stats = client.get("/api/v1/admin/stats", headers=ah).json()
    assert stats["free_max_scans"] == 25
    assert stats["weekly_price_cents"] == 7900
    assert stats["monthly_price_cents"] == 24900
    assert stats["lifetime_price_cents"] == 129900


def test_weekly_pro_and_dynamic_free_scan_limit(client: TestClient):
    admin = login(client, "admin@quicktech.dev", "AdminPass123")
    ah = hdr(admin["access_token"])

    u = reg(client, "scanner@example.com", name="Scanner")
    uh = hdr(u["access_token"])

    # Default free plan allows 10 scans
    st = client.get("/api/v1/premium/status", headers=uh).json()
    assert st["is_premium"] is False
    assert st["plan"] == "free"
    assert st["max_scans"] == 10
    assert st["used_scans"] == 0
    assert st["remaining_scans"] == 10
    assert st["is_unlimited_scans"] is False

    def make_scan(i: int) -> dict:
        return {
            "id": f"scan-{i}",
            "type": "url",
            "title": f"Scan {i}",
            "content": f"https://example.com/{i}",
            "createdAt": "2026-12-07T10:00:00Z",
            "isFavorite": False,
            "source": "camera",
        }

    # Sync 10 scanned QR records -> allowed
    r10 = client.post(
        "/api/v1/sync/records",
        headers=uh,
        json={"bucket": "scanned", "records": [make_scan(i) for i in range(1, 11)]},
    )
    assert r10.status_code == 200, r10.text
    assert r10.json()["upserted"] == 10

    st2 = client.get("/api/v1/premium/status", headers=uh).json()
    assert st2["used_scans"] == 10
    assert st2["remaining_scans"] == 0

    # Updating an existing scanned record still succeeds
    r_upd = client.post(
        "/api/v1/sync/records",
        headers=uh,
        json={"bucket": "scanned", "records": [make_scan(1)]},
    )
    assert r_upd.status_code == 200

    # 11th scanned QR record blocked on free plan
    r11 = client.post(
        "/api/v1/sync/records",
        headers=uh,
        json={"bucket": "scanned", "records": [make_scan(11)]},
    )
    assert r11.status_code == 403

    # Admin dynamically raises free_max_scans to 12
    assert client.patch("/api/v1/admin/pricing", headers=ah, json={"free_max_scans": 12}).status_code == 200
    st3 = client.get("/api/v1/premium/status", headers=uh).json()
    assert st3["max_scans"] == 12
    assert st3["remaining_scans"] == 2

    # Now 11th & 12th succeed, 13th is blocked
    assert client.post(
        "/api/v1/sync/records",
        headers=uh,
        json={"bucket": "scanned", "records": [make_scan(11), make_scan(12)]},
    ).status_code == 200
    assert client.post(
        "/api/v1/sync/records",
        headers=uh,
        json={"bucket": "scanned", "records": [make_scan(13)]},
    ).status_code == 403

    # Upgrade to Weekly Pro -> unlimited scanning
    ver = client.post(
        "/api/v1/premium/verify",
        headers=uh,
        json={"platform": "google", "product_id": "quick_qr_pro_weekly", "token": "mock-week-scanner"},
    )
    assert ver.status_code == 200, ver.text
    vj = ver.json()
    assert vj["is_premium"] is True
    assert vj["plan"] == "weekly"
    assert vj["max_scans"] is None
    assert vj["remaining_scans"] is None
    assert vj["is_unlimited_scans"] is True

    # Pro user can scan/sync unlimited records
    r_pro = client.post(
        "/api/v1/sync/records",
        headers=uh,
        json={"bucket": "scanned", "records": [make_scan(i) for i in range(13, 25)]},
    )
    assert r_pro.status_code == 200 and r_pro.json()["upserted"] == 12

    # Admin filter & stats recognize Weekly Pro
    weekly_users = client.get("/api/v1/admin/users?premium=weekly", headers=ah).json()
    assert weekly_users["total"] == 1 and weekly_users["items"][0]["premium_plan"] == "weekly"
    stats = client.get("/api/v1/admin/stats", headers=ah).json()
    assert stats["active_weekly"] == 1
    assert stats["weekly_revenue_cents"] == 6900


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

    # Admin users are hidden from Users Management list
    all_users = client.get("/api/v1/admin/users", headers=ah).json()
    assert all_users["total"] == 0
    assert client.get("/api/v1/admin/users?q=admin@quicktech.dev", headers=ah).json()["total"] == 0

    # Cannot create admin user from user management
    assert client.post(
        "/api/v1/admin/users",
        headers=ah,
        json={"email": "otheradmin@example.com", "name": "Other Admin", "password": "Password123", "is_active": True, "is_admin": True},
    ).status_code == 400

    # Create user via admin
    created = client.post(
        "/api/v1/admin/users",
        headers=ah,
        json={"email": "dave@example.com", "name": "Dave", "password": "Password123", "is_active": True, "is_admin": False},
    )
    assert created.status_code == 201, created.text
    dave_id = created.json()["id"]

    # List & filter (admin remains hidden, only normal user appears)
    all_users = client.get("/api/v1/admin/users", headers=ah).json()
    assert all_users["total"] == 1 and all_users["items"][0]["id"] == dave_id
    listed = client.get("/api/v1/admin/users?q=dave", headers=ah).json()
    assert listed["total"] == 1 and listed["items"][0]["email"] == "dave@example.com"

    # Cannot grant admin privilege when editing normal user
    assert client.patch(
        f"/api/v1/admin/users/{dave_id}",
        headers=ah,
        json={"is_admin": True},
    ).status_code == 400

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
