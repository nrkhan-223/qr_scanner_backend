# Quick QR Scanner – Python backend

FastAPI + SQLAlchemy backend that adds an **optional** user login system and opt-in history sync to the
Flutter app (SRS §6: local-first, no mandatory login, cloud sync is opt-in, account + cloud-data deletion).

Folder layout mirrors `lib/` (same `core / data / features` split and `quick_tech_` file naming):

```
backend/
  app/
    main.py                                  # app factory, routers under /api/v1
    core/        quick_tech_config.py        # env settings
                 quick_tech_database.py      # engine / session
                 quick_tech_security.py      # argon2 + JWT + refresh-token helpers
                 quick_tech_deps.py          # get_current_user dependency
    data/
      models/        quick_tech_user.py, quick_tech_refresh_token.py, quick_tech_qr_record.py
      schemas/       quick_tech_auth_schemas.py, quick_tech_sync_schemas.py
      repositories/  quick_tech_user_repository.py
    features/
      auth/   quick_tech_auth_router.py / _service.py
      users/  quick_tech_users_router.py
      sync/   quick_tech_sync_router.py / _service.py
      admin/  quick_tech_admin_router.py / _service.py / quick_tech_admin_ui.html
  tests/
```

## Run

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example           # set JWT_SECRET!
uvicorn app.main:app --reload   # http://127.0.0.1:8000/docs
pytest -q
```

Flutter: `flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000/api/v1` (Android emulator) –
add `http` and `flutter_secure_storage` to `pubspec.yaml`.

## Endpoints (`/api/v1`)

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/auth/register` | – | create account, returns tokens + user |
| POST | `/auth/login` | – | e-mail + password |
| POST | `/auth/refresh` | – | rotate refresh token, new access token |
| POST | `/auth/logout` | Bearer | revoke one refresh token or `all_devices` |
| POST | `/auth/change-password` | Bearer | revokes all other sessions |
| GET/PATCH | `/users/me` | Bearer | profile |
| DELETE | `/users/me` | Bearer + password | delete account **and all cloud data** |
| POST/GET | `/sync/records` | Bearer | push / pull `scanned` or `generated` records (wire format = `QrRecord.toJson()`) |
| DELETE | `/sync/records[/{id}]` | Bearer | delete one / clear a bucket |
| GET | `/premium/plans` | – | mobile pricing catalog (`product_id`, `amount`, `currency`, formatted price in BDT) |
| GET | `/premium/status` | Bearer | is the account Premium? (`monthly` / `lifetime`, expiry) |
| POST | `/premium/verify` | Bearer | send a Google purchaseToken / Apple transaction id; server verifies it with the store |
| POST | `/premium/restore` | Bearer | re-check stored purchases with the store (renewals, refunds) |
| GET/PUT | `/sync/settings` | Bearer | optional preferences backup (`isPro` is never accepted) |
| GET | `/admin` | – | built-in Admin Panel Web UI (sign in with an admin account) |
| POST | `/admin/login` | – | admin sign-in (returns tokens + user, rejects non-admins with 403) |
| GET | `/admin/stats` | Admin | dashboard metrics: user counts, subscriptions, total revenue, MRR, QR stats |
| GET/PATCH | `/admin/pricing` | Admin | view or edit plan pricing, titles, and currency (updates `/premium/plans`) |
| GET/POST | `/admin/users` | Admin | list/search/filter users or create a user |
| GET/PATCH/DELETE | `/admin/users/{id}` | Admin | inspect user detail (entitlements, sessions, QR stats), edit, or delete |
| POST | `/admin/users/{id}/revoke-sessions` | Admin | revoke all refresh tokens and invalidate access tokens |
| GET/POST | `/admin/entitlements` | Admin | list/filter entitlements with revenue total or manually grant an entitlement |
| GET/PATCH/DELETE | `/admin/entitlements/{id}` | Admin | view, edit (status, expiry, amount), or delete an entitlement |
| GET | `/admin/records` | Admin | list/search synced QR records across users |
| DELETE | `/admin/records/{user_id}/{record_id}` | Admin | delete a synced QR record |

## Security notes

- Passwords: Argon2id; min 8 chars with letters + digits; constant-time-ish login for unknown e-mails.
- Access token: 15 min JWT carrying a `token_version`; bumping it (password change / logout-all) kills every access token.
- Refresh tokens: opaque random, only a SHA-256 hash stored, **rotated on every use**; presenting an already-used token revokes the whole family (theft detection).
- Lockout: 5 failed logins ⇒ 15 min lock (configurable).
- WiFi passwords (`WIFI:…P:secret;`) are stripped server-side before storing (SRS §3.4) unless `ALLOW_WIFI_PASSWORD_SYNC=true`.
- Every sync query is scoped to the authenticated user id.

## Before production

- Set a strong `JWT_SECRET` and `APP_ENV=production` (startup fails otherwise); serve behind HTTPS.
- Switch `DATABASE_URL` to PostgreSQL and add Alembic migrations (tables are auto-created for now).
- Add IP-level rate limiting at the proxy/WAF; add e-mail verification and password-reset (needs an SMTP provider).
- Premium: set `PAYMENT_MODE=live` plus the Google / Apple credentials (see below). Add store webhooks (Google RTDN, Apple Server Notifications V2) so renewals/refunds update instantly; until then the app calls `/premium/restore` on sign-in.

## Payments (Premium) – how it works

Payments use the stores' billing (SRS §7; Apple/Google require it for digital unlocks), never a client-side flag:

1. Flutter buys via `in_app_purchase` (products `quick_qr_pro_monthly` subscription, `quick_qr_pro_lifetime` one-time).
2. Flutter sends the Google `purchaseToken` / Apple transaction id to `POST /premium/verify`.
3. The backend asks Google Play Developer API / App Store Server API whether it is paid and unexpired,
   acknowledges it on Google, stores an `Entitlement`, and returns the status. Only then does the app set `isPro`.
4. One purchase can only be linked to one account (409 otherwise). `isPro` can never be set through `/sync/settings`.

Setup for `PAYMENT_MODE=live`:
- **Google**: Play Console → API access → create a service account, grant "View financial data" + "Manage orders",
  download its JSON key → `GOOGLE_SERVICE_ACCOUNT_FILE`, set `GOOGLE_PACKAGE_NAME`.
- **Apple**: App Store Connect → Users and Access → Integrations → In-App Purchase key (.p8) →
  `APPLE_ISSUER_ID`, `APPLE_KEY_ID`, `APPLE_PRIVATE_KEY_PATH`, `APPLE_BUNDLE_ID`.
- Dev/testing: `PAYMENT_MODE=mock` accepts tokens like `mock-sub-1`, `mock-life-1`, `mock-expired-1` (refused in production).
- Add `in_app_purchase` to `pubspec.yaml`. Test with Play licence testers / Apple sandbox accounts.
