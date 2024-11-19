import re
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from orderhub.api.pagination import PageParams, page_params, paginate
from orderhub.auth.deps import Principal, get_principal, require_staff
from orderhub.db import get_db
from orderhub.errors import ApiError, not_found
from orderhub.models import Customer
from orderhub.schemas import CustomerIn, CustomerOut, CustomerPatch

router = APIRouter(prefix="/customers", tags=["customers"])


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:80] or "customer"


@router.get("")
def list_customers(
    q: str | None = Query(None),
    page: PageParams = Depends(page_params),
    _: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(Customer).order_by(Customer.name)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Customer.name.ilike(like), Customer.slug.ilike(like)))
    items, total = paginate(db, stmt, page)
    return {"items": [CustomerOut.model_validate(c).model_dump(mode="json") for c in items], "total": total}


@router.post("", status_code=201, response_model=CustomerOut)
def create_customer(
    body: CustomerIn, _: Principal = Depends(require_staff), db: Session = Depends(get_db)
) -> Customer:
    customer = Customer(
        name=body.name.strip(),
        slug=body.slug or slugify(body.name),
        contact_email=str(body.contact_email),
        preferred_carrier=body.shipping_prefs.preferred_carrier,
        default_service_level=body.shipping_prefs.default_service_level,
    )
    db.add(customer)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ApiError(409, "slug_taken", f"a customer with slug '{customer.slug}' already exists") from exc
    return customer


@router.get("/{customer_id}", response_model=CustomerOut)
def get_customer(
    customer_id: uuid.UUID, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> Customer:
    # merchants may read their own record (the console shows it on the settings page)
    if not principal.is_staff and principal.customer_id != customer_id:
        raise not_found("customer")
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise not_found("customer")
    return customer


@router.patch("/{customer_id}", response_model=CustomerOut)
def update_customer(
    customer_id: uuid.UUID,
    body: CustomerPatch,
    _: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
) -> Customer:
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise not_found("customer")
    fields = body.model_fields_set
    if "name" in fields and body.name:
        customer.name = body.name.strip()
    if "contact_email" in fields and body.contact_email:
        customer.contact_email = str(body.contact_email)
    if "status" in fields and body.status:
        customer.status = body.status
    if body.shipping_prefs is not None:
        prefs = body.shipping_prefs
        if "preferred_carrier" in prefs.model_fields_set:
            customer.preferred_carrier = prefs.preferred_carrier
        if prefs.default_service_level:
            customer.default_service_level = prefs.default_service_level
    db.commit()
    return customer
