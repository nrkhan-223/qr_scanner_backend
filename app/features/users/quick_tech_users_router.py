from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...core.quick_tech_database import get_db
from ...core.quick_tech_deps import get_current_user
from ...data.models.quick_tech_user import User
from ...data.schemas.quick_tech_auth_schemas import DeleteAccountRequest, MessageOut, UpdateProfileRequest, UserOut
from ..auth import quick_tech_auth_service as auth_svc

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.patch("/me", response_model=UserOut)
def update_me(body: UpdateProfileRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user.name = body.name.strip()
    db.commit()
    return user


@router.delete("/me", response_model=MessageOut)
def delete_me(body: DeleteAccountRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    auth_svc.delete_account(db, user=user, password=body.password)
    return MessageOut(message="Account and all cloud data deleted")
