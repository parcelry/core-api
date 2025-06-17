import logging
import uuid

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from orderhub.api.pagination import PageParams, page_params, paginate
from orderhub.auth.deps import Principal, get_principal
from orderhub.db import get_db
from orderhub.errors import ApiError
from orderhub.models import OrderEvent
from orderhub.schemas import CancelIn, OrderEventOut, OrderIn, QuoteIn
from orderhub.services import clients, quotes
from orderhub.services import orders as order_service
from orderhub.services.serializers import order_to_dict

log = logging.getLogger(__name__)
router = APIRouter(prefix="/orders", tags=["orders"])


@router.post("", status_code=201)
def create_order(
    body: OrderIn,
    response: Response,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    if idempotency_key is not None:
        idempotency_key = idempotency_key.strip()
        if not idempotency_key or len(idempotency_key) > 200:
            raise ApiError(422, "validation_error", "Idempotency-Key must be 1-200 characters")
    order, created = order_service.create_order(db, principal, body, idempotency_key)
    if not created:
        response.status_code = 200
    return order_to_dict(order)


@router.get("")
def list_orders(
    status: str | None = Query(None),
    q: str | None = Query(None),
    customer_id: uuid.UUID | None = Query(None),
    page: PageParams = Depends(page_params),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    stmt = order_service.list_orders_query(principal, status=status, q=q, customer_id=customer_id)
    items, total = paginate(db, stmt, page)
    return {"items": [order_to_dict(o) for o in items], "total": total}


@router.post("/quote")
def quote_order(
    body: QuoteIn, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> dict:
    return quotes.quote(db, principal, body)


@router.get("/{order_id}")
def get_order(
    order_id: uuid.UUID,
    expand: str | None = Query(None),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    order = order_service.get_order(db, principal, order_id)
    body = order_to_dict(order)
    if expand and "shipments" in {part.strip() for part in expand.split(",")}:
        db.commit()
        try:
            body["shipments"] = list(clients.get_shipping_client().list_shipments(str(order.id)))
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "could not load shipments",
                extra={"order_id": str(order.id), "error": f"{type(exc).__name__}: {exc}"},
            )
            body["shipments"] = []
            body["shipments_error"] = "shipping service unavailable"
    return body


@router.get("/{order_id}/events")
def order_timeline(
    order_id: uuid.UUID, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> dict:
    order = order_service.get_order(db, principal, order_id)
    events = db.scalars(
        select(OrderEvent).where(OrderEvent.order_id == order.id).order_by(OrderEvent.created_at, OrderEvent.id)
    )
    return {"items": [OrderEventOut.model_validate(e).model_dump(mode="json") for e in events]}


@router.post("/{order_id}/cancel")
def cancel_order(
    order_id: uuid.UUID,
    body: CancelIn | None = None,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    order = order_service.get_order(db, principal, order_id)
    reason = (body.reason if body else None) or "cancelled_by_user"
    order = order_service.cancel_order(db, order.id, reason=reason, actor=principal.actor)
    return order_to_dict(order)
