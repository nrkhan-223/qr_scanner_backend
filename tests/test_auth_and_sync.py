import os

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@localhost:5432/quick_qr_test",
)
os.environ["MAX_FAILED_LOGINS"] = "3"

from datetime import timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.quick_tech_config import Settings
from app.core.quick_tech_database import Base, engine, init_db
from app.data.schemas.quick_tech_sync_schemas import RecordIn
from app.main import app

API = "/api/v1"
PW = "Passw0rd123"


@pytest.fixture()
def client():
    try:
        with engine.connect():
            pass
    except OperationalError as exc:
        pytest.skip(f"PostgreSQL test database unavailable (set TEST_DATABASE_URL): {exc}")

    Base.metadata.drop_all(bind=engine)
    init_db()
    with TestClient(app) as c:
        yield c
    Base.metadata.drop_all(bind=engine)


def reg(c, email="a@example.com", pw=PW):
    return c.post(f"{API}/auth/register", json={"email": email, "password": pw, "name": "Ann"})


def hdr(tok):
    return {"Authorization": f"Bearer {tok}"}


def test_register_login_me(client):
    r = reg(client)
    assert r.status_code == 201, r.text
    assert reg(client).status_code == 409
    assert client.post(f"{API}/auth/register", json={"email": "b@example.com", "password": "short"}).status_code == 422
    assert client.post(f"{API}/auth/register", json={"email": "b@example.com", "password": "allletters"}).status_code == 422
    tok = client.post(f"{API}/auth/login", json={"email": "A@Example.com", "password": PW}).json()["access_token"]
    me = client.get(f"{API}/users/me", headers=hdr(tok))
    assert me.status_code == 200 and me.json()["email"] == "a@example.com"
    assert "password" not in me.text
    assert client.get(f"{API}/users/me").status_code == 401
    assert client.get(f"{API}/users/me", headers=hdr("garbage")).status_code == 401


def test_wrong_password_and_lockout(client):
    reg(client)
    for _ in range(3):
        assert client.post(f"{API}/auth/login", json={"email": "a@example.com", "password": "nope12345"}).status_code == 401
    r = client.post(f"{API}/auth/login", json={"email": "a@example.com", "password": PW})
    assert r.status_code == 429
    assert client.post(f"{API}/auth/login", json={"email": "ghost@example.com", "password": PW}).status_code == 401


def test_refresh_rotation_and_reuse_detection(client):
    d = reg(client).json()
    r1 = d["refresh_token"]
    r2 = client.post(f"{API}/auth/refresh", json={"refresh_token": r1})
    assert r2.status_code == 200
    new = r2.json()["refresh_token"]
    # reuse of the old token -> rejected and family revoked
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": r1}).status_code == 401
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": new}).status_code == 401


def test_logout_and_logout_all(client):
    d = reg(client).json()
    h = hdr(d["access_token"])
    assert client.post(f"{API}/auth/logout", json={"refresh_token": d["refresh_token"]}, headers=h).status_code == 200
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": d["refresh_token"]}).status_code == 401
    assert client.post(f"{API}/auth/logout", json={"all_devices": True}, headers=h).status_code == 200
    assert client.get(f"{API}/users/me", headers=h).status_code == 401  # access token invalidated


def test_change_password(client):
    d = reg(client).json()
    h = hdr(d["access_token"])
    assert client.post(f"{API}/auth/change-password", json={"current_password": "bad", "new_password": "NewPass123"}, headers=h).status_code == 400
    r = client.post(f"{API}/auth/change-password", json={"current_password": PW, "new_password": "NewPass123"}, headers=h)
    assert r.status_code == 200
    assert client.get(f"{API}/users/me", headers=h).status_code == 401
    assert client.get(f"{API}/users/me", headers=hdr(r.json()["access_token"])).status_code == 200
    assert client.post(f"{API}/auth/login", json={"email": "a@example.com", "password": PW}).status_code == 401
    assert client.post(f"{API}/auth/login", json={"email": "a@example.com", "password": "NewPass123"}).status_code == 200


def rec(i, **kw):
    base = dict(id=f"id-{i}", type="url", title="t", content="https://x.dev", createdAt="2026-12-01T10:00:00Z",
                isFavorite=False, source="camera", format=None, style=None)
    base.update(kw)
    return base


def test_sync_isolation_wifi_strip_and_delete_account(client):
    a = reg(client, "a@example.com").json()
    b = reg(client, "b@example.com").json()
    wifi = r"WIFI:T:WPA;S:Home;P:s3cr\;et;H:true;;"
    r = client.post(f"{API}/sync/records", headers=hdr(a["access_token"]), json={
        "bucket": "generated",
        "records": [rec(1, type="wifi", content=wifi, source="generated",
                        style={"fg": 1, "bg": 2, "dots": "rounded", "logo": "none", "res": 1024}), rec(2)],
    })
    assert r.status_code == 200 and r.json() == {"upserted": 2, "wifi_passwords_stripped": 1}
    pulled = client.get(f"{API}/sync/records?bucket=generated", headers=hdr(a["access_token"])).json()["records"]
    assert len(pulled) == 2
    w = next(x for x in pulled if x["id"] == "id-1")
    assert "s3cr" not in w["content"] and w["content"].startswith("WIFI:T:WPA;S:Home;P:;")
    assert w["style"]["res"] == 1024
    # user B sees nothing
    assert client.get(f"{API}/sync/records?bucket=generated", headers=hdr(b["access_token"])).json()["records"] == []
    # B cannot delete A's record
    assert client.delete(f"{API}/sync/records/id-1?bucket=generated", headers=hdr(b["access_token"])).status_code == 404
    # invalid type rejected
    assert client.post(f"{API}/sync/records", headers=hdr(a["access_token"]), json={"bucket": "scanned", "records": [rec(3, type="evil")]}).status_code == 422
    # settings whitelist (isPro must not be settable)
    s = client.put(f"{API}/sync/settings", headers=hdr(a["access_token"]), json={"settings": {"darkMode": False, "isPro": True}}).json()
    assert s["settings"] == {"darkMode": False}
    # delete account removes everything
    assert client.request("DELETE", f"{API}/users/me", headers=hdr(a["access_token"]), json={"password": "wrong"}).status_code == 400
    assert client.request("DELETE", f"{API}/users/me", headers=hdr(a["access_token"]), json={"password": PW}).status_code == 200
    assert client.get(f"{API}/users/me", headers=hdr(a["access_token"])).status_code == 401
    assert client.post(f"{API}/auth/login", json={"email": "a@example.com", "password": PW}).status_code == 401


def test_sync_duplicate_ids_and_bucket_mismatch(client):
    a = reg(client, "dup@example.com").json()
    h = hdr(a["access_token"])
    # Duplicate IDs in a single push batch should update cleanly without IntegrityError
    r = client.post(f"{API}/sync/records", headers=h, json={
        "bucket": "scanned",
        "records": [rec(1, title="first"), rec(1, title="second")],
    })
    assert r.status_code == 200 and r.json() == {"upserted": 2, "wifi_passwords_stripped": 0}
    pulled = client.get(f"{API}/sync/records?bucket=scanned", headers=h).json()["records"]
    assert len(pulled) == 1 and pulled[0]["title"] == "second"

    # Pushing an existing scanned ID into 'generated' should skip it and report upserted=1 (not 2)
    r2 = client.post(f"{API}/sync/records", headers=h, json={
        "bucket": "generated",
        "records": [rec(1, title="hijack"), rec(2, title="valid")],
    })
    assert r2.status_code == 200 and r2.json() == {"upserted": 1, "wifi_passwords_stripped": 0}
    assert len(client.get(f"{API}/sync/records?bucket=generated", headers=h).json()["records"]) == 1


def test_postgres_url_normalization_and_naive_datetime():
    s1 = Settings(database_url="postgres://user:pass@localhost:5432/qr")
    s2 = Settings(database_url="postgresql://user:pass@localhost:5432/qr")
    assert s1.database_url == "postgresql+psycopg://user:pass@localhost:5432/qr"
    assert s2.database_url == "postgresql+psycopg://user:pass@localhost:5432/qr"

    with pytest.raises(ValueError):
        Settings(database_url="sqlite:///./local.db")

    r = RecordIn(**rec(9, createdAt="2026-12-01T10:00:00"))
    assert r.createdAt.tzinfo == timezone.utc


def test_premium_flow(client):
    a = reg(client, "a@example.com").json()
    b = reg(client, "b@example.com").json()
    ha, hb = hdr(a["access_token"]), hdr(b["access_token"])
    assert client.get(f"{API}/premium/status", headers=ha).json()["is_premium"] is False
    assert client.get(f"{API}/premium/status").status_code == 401

    def verify(h, product, token, platform="google"):
        return client.post(f"{API}/premium/verify", headers=h, json={"platform": platform, "product_id": product, "token": token})

    assert verify(ha, "bad_product", "mock-x").status_code == 400
    assert verify(ha, "quick_qr_pro_monthly", "real-looking-token").status_code == 402
    assert verify(ha, "quick_qr_pro_monthly", "mock-expired-1").status_code == 402
    assert client.get(f"{API}/premium/status", headers=ha).json()["is_premium"] is False

    r = verify(ha, "quick_qr_pro_monthly", "mock-sub-1")
    assert r.status_code == 200 and r.json()["is_premium"] and r.json()["plan"] == "monthly"
    # the same purchase cannot be claimed by another account
    assert verify(hb, "quick_qr_pro_monthly", "mock-sub-1").status_code == 409
    assert client.get(f"{API}/premium/status", headers=hb).json()["is_premium"] is False
    # lifetime
    r = verify(hb, "quick_qr_pro_lifetime", "mock-life-1", platform="apple")
    assert r.json()["plan"] == "lifetime" and r.json()["expires_at"] is None
    assert client.post(f"{API}/premium/restore", headers=hb).json()["is_premium"] is True
    # client can never set isPro through settings sync
    client.put(f"{API}/sync/settings", headers=ha, json={"settings": {"isPro": True}})
    assert client.get(f"{API}/premium/status", headers=hb).json()["plan"] == "lifetime"
