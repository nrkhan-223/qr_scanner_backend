from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...core.quick_tech_database import get_db
from ...core.quick_tech_deps import get_current_user
from ...data.models.quick_tech_user import User
from ...data.schemas.quick_tech_premium_schemas import (
    PremiumPlansResponse,
    PremiumStatus,
    VerifyPurchaseRequest,
)
from . import quick_tech_premium_service as svc

router = APIRouter(prefix="/premium", tags=["premium"])


@router.get("/plans", response_model=PremiumPlansResponse)
def plans(db: Session = Depends(get_db)):
    return svc.get_plans(db)


@router.get("/status", response_model=PremiumStatus)
def status_(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return svc.get_status(db, user)


@router.post("/verify", response_model=PremiumStatus)
def verify(body: VerifyPurchaseRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return svc.verify_and_store(db, user, body.platform, body.product_id, body.token)


@router.post("/restore", response_model=PremiumStatus)
def restore(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return svc.refresh(db, user)
