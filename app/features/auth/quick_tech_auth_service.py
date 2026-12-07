import uuid
from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...core.quick_tech_config import get_settings
from ...core.quick_tech_security import (
    create_access_token,
    hash_password,
    hash_refresh_token,
    needs_rehash,
    new_refresh_token,
    utcnow,
    verify_password,
)
from ...data.models.quick_tech_refresh_token import RefreshToken
from ...data.models.quick_tech_user import User
from ...data.repositories.quick_tech_user_repository import aware, get_by_email
from ...data.schemas.quick_tech_auth_schemas import AuthResponse, TokenPair, UserOut

_BAD_CREDS = HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
_BAD_REFRESH = HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired refresh token")


def _issue_tokens(db: Session, user: User, *, family_id: str | None = None, device: str = "") -> tuple[TokenPair, RefreshToken]:
    s = get_settings()
    access, expires_in = create_access_token(user.id, token_version=user.token_version)
    raw, token_hash = new_refresh_token()
    row = RefreshToken(
        user_id=user.id,
        family_id=family_id or str(uuid.uuid4()),
        token_hash=token_hash,
        device=device,
        expires_at=utcnow() + timedelta(days=s.refresh_token_days),
    )
    db.add(row)
    db.flush()
    return TokenPair(access_token=access, refresh_token=raw, expires_in=expires_in), row


def _auth_response(pair: TokenPair, user: User) -> AuthResponse:
    return AuthResponse(**pair.model_dump(), user=UserOut.model_validate(user))


def register(db: Session, *, email: str, password: str, name: str, device: str) -> AuthResponse:
    email = email.lower()
    if get_by_email(db, email):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    user = User(email=email, name=name.strip(), password_hash=hash_password(password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:  # race between two registrations
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    pair, _ = _issue_tokens(db, user, device=device)
    db.commit()
    return _auth_response(pair, user)


def login(db: Session, *, email: str, password: str, device: str) -> AuthResponse:
    s = get_settings()
    user = get_by_email(db, email)
    now = utcnow()

    if user and user.locked_until and aware(user.locked_until) > now:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed attempts. Try again later.")

    ok = verify_password(password, user.password_hash if user else None)
    if not user or not ok or not user.is_active:
        if user:
            user.failed_logins += 1
            if user.failed_logins >= s.max_failed_logins:
                user.locked_until = now + timedelta(minutes=s.lockout_minutes)
                user.failed_logins = 0
            db.commit()
        raise _BAD_CREDS

    user.failed_logins = 0
    user.locked_until = None
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    pair, _ = _issue_tokens(db, user, device=device)
    db.commit()
    return _auth_response(pair, user)


def refresh(db: Session, *, raw_token: str) -> TokenPair:
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_token)))
    if row is None:
        raise _BAD_REFRESH

    if row.revoked_at is not None:
        # A rotated/revoked token was presented again => likely stolen. Kill the whole family.
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == row.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )
        db.commit()
        raise _BAD_REFRESH

    if aware(row.expires_at) <= utcnow():
        raise _BAD_REFRESH

    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise _BAD_REFRESH

    pair, new_row = _issue_tokens(db, user, family_id=row.family_id, device=row.device)
    row.revoked_at = utcnow()
    row.replaced_by = new_row.id
    db.commit()
    return pair


def logout(db: Session, *, user: User, raw_token: str | None, all_devices: bool) -> None:
    now = utcnow()
    if all_devices:
        user.token_version += 1
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
    elif raw_token:
        db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.user_id == user.id,
                RefreshToken.token_hash == hash_refresh_token(raw_token),
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
    db.commit()


def change_password(db: Session, *, user: User, current: str, new: str) -> TokenPair:
    if not verify_password(current, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    user.password_hash = hash_password(new)
    user.token_version += 1  # invalidates all other access tokens
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    pair, _ = _issue_tokens(db, user)  # keep this device signed in
    db.commit()
    return pair


def delete_account(db: Session, *, user: User, password: str) -> None:
    """SRS §6: account deletion + cloud-data deletion. Cascades to tokens and synced records."""
    if not verify_password(password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Password is incorrect")
    db.delete(user)
    db.commit()
