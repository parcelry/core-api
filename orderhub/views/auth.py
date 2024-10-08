from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from orderhub.config import settings
from orderhub.db import get_db
from orderhub.models import User
from orderhub.security import create_token, current_user, verify_password

router = APIRouter(prefix="/auth")


class LoginIn(BaseModel):
    email: str
    password: str


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not user.active or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "invalid e-mail or password")
    return {"access_token": create_token(user), "token_type": "bearer", "expires_in": settings.jwt_ttl_seconds}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return {"id": str(user.id), "email": user.email, "role": user.role, "customer_id": user.customer_id}
