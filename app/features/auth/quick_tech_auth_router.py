from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from ...core.quick_tech_database import get_db
from ...core.quick_tech_deps import get_current_user
from ...data.models.quick_tech_user import User
from ...data.schemas.quick_tech_auth_schemas import (
    AuthResponse,
    ChangePasswordRequest,
    LoginRequest,
    LogoutRequest,
    MessageOut,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
)
from . import quick_tech_auth_service as svc

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(body: RegisterRequest, db: Session = Depends(get_db)):
    return svc.register(db, email=body.email, password=body.password, name=body.name, device=body.device)


@router.post("/login", response_model=AuthResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)):
    return svc.login(db, email=body.email, password=body.password, device=body.device)


@router.post("/refresh", response_model=TokenPair)
def refresh(body: RefreshRequest, db: Session = Depends(get_db)):
    return svc.refresh(db, raw_token=body.refresh_token)


@router.post("/logout", response_model=MessageOut)
def logout(body: LogoutRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    svc.logout(db, user=user, raw_token=body.refresh_token, all_devices=body.all_devices)
    return MessageOut(message="Signed out")


@router.post("/change-password", response_model=TokenPair)
def change_password(body: ChangePasswordRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return svc.change_password(db, user=user, current=body.current_password, new=body.new_password)
