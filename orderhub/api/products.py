import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from orderhub.api.pagination import PageParams, page_params, paginate
from orderhub.auth.deps import Principal, get_principal, require_admin, scope_customer, target_customer
from orderhub.db import get_db
from orderhub.errors import ApiError, not_found
from orderhub.events import outbox
from orderhub.models import Customer, Product
from orderhub.schemas import ProductIn, ProductOut, ProductPatch
from orderhub.services.serializers import product_event_data

router = APIRouter(prefix="/products", tags=["products"])


def _get_scoped(db: Session, principal: Principal, product_id: uuid.UUID) -> Product:
    product = db.get(Product, product_id)
    if product is None or (not principal.is_staff and product.customer_id != principal.customer_id):
        raise not_found("product")
    return product


@router.get("")
def list_products(
    customer_id: uuid.UUID | None = Query(None),
    q: str | None = Query(None),
    active: bool | None = Query(None),
    page: PageParams = Depends(page_params),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(Product).order_by(Product.sku, Product.id)
    scoped = scope_customer(principal, customer_id)
    if scoped is not None:
        stmt = stmt.where(Product.customer_id == scoped)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Product.sku.ilike(like), Product.name.ilike(like)))
    if active is not None:
        stmt = stmt.where(Product.active.is_(active))
    items, total = paginate(db, stmt, page)
    return {"items": [ProductOut.model_validate(p).model_dump(mode="json") for p in items], "total": total}


@router.post("", status_code=201, response_model=ProductOut)
def create_product(
    body: ProductIn, principal: Principal = Depends(require_admin), db: Session = Depends(get_db)
) -> Product:
    customer_id = target_customer(principal, body.customer_id)
    if db.get(Customer, customer_id) is None:
        raise ApiError(422, "unknown_customer", "customer does not exist")
    product = Product(customer_id=customer_id, **body.model_dump(exclude={"customer_id"}))
    db.add(product)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ApiError(409, "sku_taken", f"SKU '{body.sku}' already exists for this customer") from exc
    outbox.enqueue(db, "product.created", product_event_data(product))
    db.commit()
    return product


@router.get("/{product_id}", response_model=ProductOut)
def get_product(
    product_id: uuid.UUID, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> Product:
    return _get_scoped(db, principal, product_id)


@router.patch("/{product_id}", response_model=ProductOut)
def update_product(
    product_id: uuid.UUID,
    body: ProductPatch,
    principal: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Product:
    product = _get_scoped(db, principal, product_id)
    changes = body.model_dump(exclude_unset=True)
    for required in ("name", "unit_price_cents", "weight_grams", "active"):
        if required in changes and changes[required] is None:
            raise ApiError(422, "validation_error", f"{required} cannot be null")
    changed = False
    for field, value in changes.items():
        if getattr(product, field) != value:
            setattr(product, field, value)
            changed = True
    if changed:
        outbox.enqueue(db, "product.updated", product_event_data(product))
        db.commit()
    return product
