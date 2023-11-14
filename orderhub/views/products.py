import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from orderhub.db import get_db
from orderhub.models import Product, User
from orderhub.security import current_user

router = APIRouter(prefix="/products")


class ProductIn(BaseModel):
    merchant_id: uuid.UUID | None = None
    sku: str
    name: str
    description: str | None = None
    unit_price_cents: int
    currency: str = "EUR"
    weight_grams: int = 0


def _product(p: Product) -> dict:
    return {
        "id": str(p.id),
        "merchant_id": str(p.merchant_id),
        "sku": p.sku,
        "name": p.name,
        "description": p.description,
        "unit_price_cents": p.unit_price_cents,
        "currency": p.currency,
        "weight_grams": p.weight_grams,
        "active": p.active,
    }


@router.get("")
def list_products(user: User = Depends(current_user), db: Session = Depends(get_db)):
    stmt = select(Product).order_by(Product.sku)
    if user.role != "staff":
        stmt = stmt.where(Product.merchant_id == user.merchant_id)
    return [_product(p) for p in db.scalars(stmt)]


@router.post("", status_code=201)
def create_product(body: ProductIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    merchant_id = body.merchant_id if user.role == "staff" else user.merchant_id
    if merchant_id is None:
        raise HTTPException(422, "merchant_id is required")
    product = Product(merchant_id=merchant_id, **body.model_dump(exclude={"merchant_id"}))
    db.add(product)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "SKU already exists") from exc
    return _product(product)
