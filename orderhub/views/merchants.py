import re
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from orderhub.db import get_db
from orderhub.models import Merchant, User
from orderhub.security import hash_password, require_staff

router = APIRouter()


class MerchantIn(BaseModel):
    name: str
    contact_email: str


class UserIn(BaseModel):
    email: str
    password: str
    role: str
    merchant_id: uuid.UUID | None = None


def _merchant(m: Merchant) -> dict:
    return {"id": str(m.id), "name": m.name, "slug": m.slug, "contact_email": m.contact_email, "status": m.status}


@router.get("/merchants")
def list_merchants(_: User = Depends(require_staff), db: Session = Depends(get_db)):
    return [_merchant(m) for m in db.scalars(select(Merchant).order_by(Merchant.name))]


@router.post("/merchants", status_code=201)
def create_merchant(body: MerchantIn, _: User = Depends(require_staff), db: Session = Depends(get_db)):
    slug = re.sub(r"[^a-z0-9]+", "-", body.name.lower()).strip("-")
    merchant = Merchant(name=body.name, slug=slug, contact_email=body.contact_email)
    db.add(merchant)
    db.commit()
    return _merchant(merchant)


@router.post("/users", status_code=201)
def create_user(body: UserIn, _: User = Depends(require_staff), db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(409, "e-mail already in use")
    user = User(
        email=body.email.lower(),
        password_hash=hash_password(body.password),
        role=body.role,
        merchant_id=body.merchant_id,
    )
    db.add(user)
    db.commit()
    return {"id": str(user.id), "email": user.email, "role": user.role, "merchant_id": user.merchant_id}
