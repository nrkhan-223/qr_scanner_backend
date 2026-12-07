"""Server-side receipt verification. The client's `isPro` flag is never trusted (SRS section 7)."""
import base64
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
import jwt
from fastapi import HTTPException, status

from ...core.quick_tech_config import Settings, get_settings


@dataclass
class VerifiedPurchase:
    ref: str  # unique purchase reference (stored in Entitlement.purchase_ref)
    product_id: str
    kind: str  # subscription | lifetime
    state: str  # active | expired | revoked
    expires_at: datetime | None


def _bad(msg: str, code: int = status.HTTP_402_PAYMENT_REQUIRED) -> HTTPException:
    return HTTPException(code, msg)


def _upstream(msg: str) -> HTTPException:
    return HTTPException(status.HTTP_502_BAD_GATEWAY, msg)


# --------------------------------------------------------------------------- mock (dev / tests)
def verify_mock(s: Settings, platform: str, product_id: str, token: str) -> VerifiedPurchase:
    if s.is_production:
        raise _bad("Mock payments are disabled", status.HTTP_403_FORBIDDEN)
    if not token.startswith("mock-"):
        raise _bad("Invalid purchase token")
    kind = s.products[product_id]
    state = "revoked" if "revoked" in token else "expired" if "expired" in token else "active"
    exp = None
    if kind == "subscription":
        delta = -86400 if state != "active" else 30 * 86400
        exp = datetime.fromtimestamp(time.time() + delta, tz=timezone.utc)
    return VerifiedPurchase(ref=token, product_id=product_id, kind=kind, state=state, expires_at=exp)


# --------------------------------------------------------------------------- Google Play
_PLAY = "https://androidpublisher.googleapis.com/androidpublisher/v3/applications"


def _google_headers(s: Settings) -> dict[str, str]:
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    if not (s.google_service_account_file and s.google_package_name):
        raise _upstream("Google Play verification is not configured")
    creds = service_account.Credentials.from_service_account_file(
        s.google_service_account_file, scopes=["https://www.googleapis.com/auth/androidpublisher"]
    )
    creds.refresh(Request())
    return {"Authorization": f"Bearer {creds.token}"}


def _parse_rfc3339(v: str) -> datetime:
    return datetime.fromisoformat(v.replace("Z", "+00:00"))


def verify_google(s: Settings, product_id: str, token: str) -> VerifiedPurchase:
    kind = s.products[product_id]
    pkg = s.google_package_name
    headers = _google_headers(s)
    with httpx.Client(timeout=20) as http:
        if kind == "subscription":
            r = http.get(f"{_PLAY}/{pkg}/purchases/subscriptionsv2/tokens/{token}", headers=headers)
            if r.status_code in (400, 404, 410):
                raise _bad("Purchase not found")
            if r.status_code != 200:
                raise _upstream("Google Play lookup failed")
            d = r.json()
            items = [i for i in d.get("lineItems", []) if i.get("productId") == product_id]
            if not items:
                raise _bad("Purchase does not match product")
            exp = _parse_rfc3339(items[0]["expiryTime"])
            st = d.get("subscriptionState", "")
            # CANCELED = auto-renew off but paid until expiry; IN_GRACE_PERIOD keeps access.
            ok = st in ("SUBSCRIPTION_STATE_ACTIVE", "SUBSCRIPTION_STATE_CANCELED", "SUBSCRIPTION_STATE_IN_GRACE_PERIOD")
            state = "active" if ok and exp > datetime.now(timezone.utc) else "expired"
            if d.get("acknowledgementState") == "ACKNOWLEDGEMENT_STATE_PENDING" and state == "active":
                http.post(f"{_PLAY}/{pkg}/purchases/subscriptions/{product_id}/tokens/{token}:acknowledge", headers=headers, json={})
            return VerifiedPurchase(ref=token, product_id=product_id, kind=kind, state=state, expires_at=exp)

        r = http.get(f"{_PLAY}/{pkg}/purchases/products/{product_id}/tokens/{token}", headers=headers)
        if r.status_code in (400, 404, 410):
            raise _bad("Purchase not found")
        if r.status_code != 200:
            raise _upstream("Google Play lookup failed")
        d = r.json()
        # purchaseState: 0 purchased, 1 canceled, 2 pending
        if d.get("purchaseState") == 2:
            raise _bad("Payment is still pending")
        state = "active" if d.get("purchaseState") == 0 else "revoked"
        if state == "active" and d.get("acknowledgementState", 0) == 0:
            http.post(f"{_PLAY}/{pkg}/purchases/products/{product_id}/tokens/{token}:acknowledge", headers=headers, json={})
        return VerifiedPurchase(ref=token, product_id=product_id, kind=kind, state=state, expires_at=None)


# --------------------------------------------------------------------------- Apple App Store
def _apple_jwt(s: Settings) -> str:
    if not (s.apple_issuer_id and s.apple_key_id and s.apple_private_key_path and s.apple_bundle_id):
        raise _upstream("App Store verification is not configured")
    with open(s.apple_private_key_path, "rb") as f:
        key = f.read()
    now = int(time.time())
    return jwt.encode(
        {"iss": s.apple_issuer_id, "iat": now, "exp": now + 1800, "aud": "appstoreconnect-v1", "bid": s.apple_bundle_id},
        key,
        algorithm="ES256",
        headers={"kid": s.apple_key_id, "typ": "JWT"},
    )


def _jws_payload(jws: str) -> dict:
    # The JWS was returned to us directly by Apple's API over TLS using our own credentials,
    # so we read the payload without re-validating the x5c chain.
    part = jws.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def verify_apple(s: Settings, product_id: str, transaction_id: str) -> VerifiedPurchase:
    kind = s.products[product_id]
    headers = {"Authorization": f"Bearer {_apple_jwt(s)}"}
    hosts = ["https://api.storekit.itunes.apple.com"]
    if s.apple_environment == "sandbox":
        hosts = ["https://api.storekit-sandbox.itunes.apple.com"]
    else:
        hosts.append("https://api.storekit-sandbox.itunes.apple.com")  # TestFlight / review builds
    resp = None
    with httpx.Client(timeout=20) as http:
        for h in hosts:
            resp = http.get(f"{h}/inApps/v1/transactions/{transaction_id}", headers=headers)
            if resp.status_code != 404:
                break
    if resp is None or resp.status_code == 404:
        raise _bad("Purchase not found")
    if resp.status_code != 200:
        raise _upstream("App Store lookup failed")
    t = _jws_payload(resp.json()["signedTransactionInfo"])
    if t.get("bundleId") != s.apple_bundle_id or t.get("productId") != product_id:
        raise _bad("Purchase does not match this app/product")
    exp = datetime.fromtimestamp(t["expiresDate"] / 1000, tz=timezone.utc) if t.get("expiresDate") else None
    if t.get("revocationDate"):
        state = "revoked"
    elif exp is not None and exp <= datetime.now(timezone.utc):
        state = "expired"
    else:
        state = "active"
    return VerifiedPurchase(
        ref=str(t.get("originalTransactionId") or transaction_id), product_id=product_id, kind=kind, state=state, expires_at=exp
    )


def verify_purchase(platform: str, product_id: str, token: str) -> VerifiedPurchase:
    s = get_settings()
    if product_id not in s.products:
        raise _bad("Unknown product", status.HTTP_400_BAD_REQUEST)
    if s.payment_mode.lower() == "mock":
        return verify_mock(s, platform, product_id, token)
    return verify_google(s, product_id, token) if platform == "google" else verify_apple(s, product_id, token)
