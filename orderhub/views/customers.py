import re
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from orderhub.db import get_db
from orderhub.models import Customer, User
from orderhub.security import hash_password, require_staff

router = APIRouter()


class CustomerIn(BaseModel):
    name: str
    contact_email: str


class UserIn(BaseModel):
    email: str
    password: str
    role: str
    customer_id: uuid.UUID | None = None


def _customer(m: Customer) -> dict:
    return {"id": str(m.id), "name": m.name, "slug": m.slug, "contact_email": m.contact_email, "status": m.status}


@router.get("/customers")
def list_customers(_: User = Depends(require_staff), db: Session = Depends(get_db)):
    return [_customer(m) for m in db.scalars(select(Customer).order_by(Customer.name))]


@router.post("/customers", status_code=201)
def create_customer(body: CustomerIn, _: User = Depends(require_staff), db: Session = Depends(get_db)):
    slug = re.sub(r"[^a-z0-9]+", "-", body.name.lower()).strip("-")
    customer = Customer(name=body.name, slug=slug, contact_email=body.contact_email)
    db.add(customer)
    db.commit()
    return _customer(customer)


@router.post("/users", status_code=201)
def create_user(body: UserIn, _: User = Depends(require_staff), db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(409, "e-mail already in use")
    user = User(
        email=body.email.lower(),
        password_hash=hash_password(body.password),
        role=body.role,
        customer_id=body.customer_id,
    )
    db.add(user)
    db.commit()
    return {"id": str(user.id), "email": user.email, "role": user.role, "customer_id": user.customer_id}
