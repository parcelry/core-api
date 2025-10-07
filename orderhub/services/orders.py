import logging
import uuid
from datetime import timedelta

from sqlalchemy import or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from orderhub.auth.deps import Principal, scope_customer, target_customer
from orderhub.config import get_settings
from orderhub.errors import ApiError, not_found
from orderhub.events import outbox
from orderhub.models import Customer, IdempotencyKey, Order, OrderEvent, OrderLine, Product, utcnow
from orderhub.models.orders import (
    ORDER_STATUSES,
    STATUS_CANCELLED,
    STATUS_CONFIRMED,
    STATUS_ON_HOLD,
    STATUS_PENDING,
)
from orderhub.schemas import OrderIn, OrderLineIn
from orderhub.services import clients, state
from orderhub.services.serializers import order_cancelled_data, order_confirmed_data, order_created_data

log = logging.getLogger(__name__)

SPLIT_MIN_LINES = 8

RESERVED = "reserved"
INSUFFICIENT = "insufficient_stock"
UNAVAILABLE = "inventory_unavailable"
SKIPPED = "skipped"


def add_timeline(db: Session, order: Order, type_: str, message: str, data: dict | None = None) -> OrderEvent:
    event = OrderEvent(order_id=order.id, type=type_, message=message, data=data or {})
    db.add(event)
    return event


def lock_order(db: Session, order_id: uuid.UUID) -> Order | None:
    """Load the order FOR UPDATE, refreshing any copy the session already holds."""
    return db.scalar(
        select(Order).where(Order.id == order_id).with_for_update().execution_options(populate_existing=True)
    )


def next_order_number(db: Session) -> str:
    seq = db.execute(text("SELECT nextval('order_number_seq')")).scalar_one()
    return f"PO-{seq:06d}"


def merge_lines(lines: list[OrderLineIn]) -> list[tuple[str, int]]:
    """Collapse repeated SKUs; inventory reserves one line per SKU."""
    merged: dict[str, int] = {}
    for line in lines:
        merged[line.sku] = merged.get(line.sku, 0) + line.quantity
    return list(merged.items())


def price_lines(db: Session, customer_id: uuid.UUID, lines: list[OrderLineIn]) -> tuple[list[dict], str]:
    """Snapshot name and unit price from the catalogue. Returns (lines, currency)."""
    wanted = merge_lines(lines)
    products = {
        p.sku: p
        for p in db.scalars(
            select(Product).where(
                Product.customer_id == customer_id,
                Product.sku.in_([sku for sku, _ in wanted]),
                Product.active.is_(True),
            )
        )
    }
    unknown = [sku for sku, _ in wanted if sku not in products]
    if unknown:
        raise ApiError(
            422, "unknown_sku", f"unknown or inactive SKU: {', '.join(unknown)}", details=[{"sku": s} for s in unknown]
        )
    currencies = {p.currency for p in products.values()}
    if len(currencies) > 1:
        raise ApiError(422, "mixed_currency", "all lines of an order must use the same currency")
    priced = []
    for sku, quantity in wanted:
        product = products[sku]
        priced.append(
            {
                "sku": sku,
                "name": product.name,
                "quantity": quantity,
                "unit_price_cents": product.unit_price_cents,
                "line_total_cents": product.unit_price_cents * quantity,
                "weight_grams": product.weight_grams,
            }
        )
    return priced, currencies.pop()


def _find_idempotent(db: Session, customer_id: uuid.UUID, key: str) -> Order | None:
    row = db.scalar(
        select(IdempotencyKey).where(IdempotencyKey.customer_id == customer_id, IdempotencyKey.key == key)
    )
    if row is None:
        return None
    if row.expires_at <= utcnow():
        db.delete(row)
        db.flush()
        return None
    return db.get(Order, row.order_id)


def create_order(
    db: Session, principal: Principal, body: OrderIn, idempotency_key: str | None = None
) -> tuple[Order, bool]:
    """Create an order and try to reserve stock. Returns (order, created)."""
    settings = get_settings()
    customer_id = target_customer(principal, body.customer_id)
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise ApiError(422, "unknown_customer", "customer does not exist")
    if customer.status != "active":
        raise ApiError(409, "customer_suspended", "customer account is suspended")

    if idempotency_key:
        existing = _find_idempotent(db, customer_id, idempotency_key)
        if existing is not None:
            return existing, False

    priced, currency = price_lines(db, customer_id, body.lines)
    subtotal = sum(line["line_total_cents"] for line in priced)
    order = Order(
        id=uuid.uuid4(),
        order_number=next_order_number(db),
        customer_id=customer_id,
        external_ref=body.external_ref,
        status=STATUS_PENDING,
        subtotal_cents=subtotal,
        # Shipping is invoiced separately at month end; the order total is the goods value.
        total_cents=subtotal,
        currency=currency,
        ship_to=body.ship_to.model_dump(),
        service_level=body.service_level or customer.default_service_level,
        notes=body.notes,
    )
    if settings.enable_split_shipments and len(priced) >= SPLIT_MIN_LINES:
        # shipping reads this marker and may split the order across warehouses
        order.notes = f"{order.notes or ''} [split-eligible]".strip()
    order.lines = [
        OrderLine(
            position=index,
            sku=line["sku"],
            name=line["name"],
            quantity=line["quantity"],
            unit_price_cents=line["unit_price_cents"],
            line_total_cents=line["line_total_cents"],
        )
        for index, line in enumerate(priced)
    ]
    db.add(order)
    add_timeline(db, order, "order.created", f"Order created by {principal.actor}", {"status": STATUS_PENDING})
    db.flush()
    if idempotency_key:
        db.add(
            IdempotencyKey(
                customer_id=customer_id,
                key=idempotency_key,
                order_id=order.id,
                expires_at=utcnow() + timedelta(hours=settings.idempotency_key_ttl_hours),
            )
        )
        try:
            db.flush()
        except IntegrityError:
            # Lost a race against a concurrent request carrying the same key.
            db.rollback()
            existing = _find_idempotent(db, customer_id, idempotency_key)
            if existing is None:
                raise
            return existing, False
    outbox.enqueue(db, "order.created", order_created_data(order))
    # Commit before calling inventory: if it is slow or down the order must survive as pending.
    db.commit()

    attempt_reservation(db, order.id)
    db.refresh(order)
    return order, True


def attempt_reservation(db: Session, order_id: uuid.UUID) -> str:
    """Ask inventory to reserve stock for a pending/on-hold order and apply the outcome."""
    order = db.get(Order, order_id)
    if order is None or order.status not in state.AWAITING_STOCK:
        return SKIPPED
    lines = [{"sku": line.sku, "quantity": line.quantity} for line in order.lines]
    customer_id = str(order.customer_id)
    db.commit()  # do not hold a transaction open across the HTTP call

    reservation: dict | None = None
    shortage: list | None = None
    try:
        reservation = clients.get_inventory_client().reserve(
            order_id=str(order_id), customer_id=customer_id, lines=lines
        )
        outcome = RESERVED
    except clients.InsufficientStock as exc:
        outcome = INSUFFICIENT
        shortage = list(getattr(exc, "details", None) or [])
    except Exception as exc:  # noqa: BLE001 - network errors, 5xx, malformed replies
        outcome = UNAVAILABLE
        log.warning(
            "inventory reservation failed", extra={"order_id": str(order_id), "error": f"{type(exc).__name__}: {exc}"}
        )

    order = lock_order(db, order_id)
    if order is None:
        return SKIPPED
    if order.status not in state.AWAITING_STOCK:
        # Cancelled (or confirmed by a parallel attempt) while we were talking to inventory.
        cancelled = order.status == STATUS_CANCELLED
        db.commit()
        if cancelled and reservation:
            release_reservation(str(reservation.get("reservation_id")), order_id)
        return SKIPPED

    order.reservation_attempts += 1
    order.last_reservation_attempt_at = utcnow()
    if outcome == RESERVED and reservation:
        order.status = STATUS_CONFIRMED
        order.reservation_id = str(reservation["reservation_id"])
        order.warehouse_code = reservation.get("warehouse_code")
        add_timeline(
            db,
            order,
            "order.confirmed",
            f"Stock reserved in {order.warehouse_code}",
            {"reservation_id": order.reservation_id, "warehouse_code": order.warehouse_code},
        )
        outbox.enqueue(db, "order.confirmed", order_confirmed_data(order))
    elif outcome == INSUFFICIENT and order.status != STATUS_ON_HOLD:
        order.status = STATUS_ON_HOLD
        add_timeline(db, order, "order.on_hold", "Insufficient stock, order put on hold", {"shortage": shortage})
    db.commit()
    log.info(
        "reservation attempt",
        extra={"order_id": str(order_id), "outcome": outcome, "status": order.status},
    )
    return outcome


def release_reservation(reservation_id: str, order_id: uuid.UUID) -> bool:
    """Best effort. Inventory also releases when it consumes order.cancelled."""
    try:
        clients.get_inventory_client().release(reservation_id)
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "reservation release failed",
            extra={
                "order_id": str(order_id),
                "reservation_id": reservation_id,
                "error": f"{type(exc).__name__}: {exc}",
            },
        )
        return False


def cancel_order(db: Session, order_id: uuid.UUID, reason: str, actor: str, release: bool = True) -> Order:
    order = lock_order(db, order_id)
    if order is None:
        raise not_found("order")
    if not state.can_cancel(order.status):
        db.rollback()
        raise ApiError(409, "not_cancellable", f"order in status '{order.status}' cannot be cancelled")
    previous = order.status
    reservation_id = order.reservation_id
    order.status = STATUS_CANCELLED
    order.cancel_reason = reason
    add_timeline(
        db, order, "order.cancelled", f"Order cancelled by {actor}: {reason}", {"reason": reason, "from": previous}
    )
    outbox.enqueue(db, "order.cancelled", order_cancelled_data(order, reservation_id, reason))
    db.commit()
    if release and reservation_id:
        release_reservation(reservation_id, order.id)
    return order


def get_order(db: Session, principal: Principal, order_id: uuid.UUID) -> Order:
    order = db.get(Order, order_id)
    if order is None or (not principal.is_staff and order.customer_id != principal.customer_id):
        raise not_found("order")
    return order


def list_orders_query(
    principal: Principal,
    status: str | None = None,
    q: str | None = None,
    customer_id: uuid.UUID | None = None,
):
    stmt = select(Order).order_by(Order.created_at.desc(), Order.order_number.desc())
    scoped = scope_customer(principal, customer_id)
    if scoped is not None:
        stmt = stmt.where(Order.customer_id == scoped)
    if status:
        statuses = [s.strip() for s in status.split(",") if s.strip()]
        invalid = [s for s in statuses if s not in ORDER_STATUSES]
        if invalid:
            raise ApiError(422, "validation_error", f"unknown status: {', '.join(invalid)}")
        stmt = stmt.where(Order.status.in_(statuses))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Order.order_number.ilike(like), Order.external_ref.ilike(like)))
    return stmt
