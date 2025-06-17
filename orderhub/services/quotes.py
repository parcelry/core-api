import logging

from sqlalchemy.orm import Session

from orderhub.auth.deps import Principal, target_customer
from orderhub.errors import ApiError
from orderhub.models import Customer
from orderhub.schemas import QuoteIn
from orderhub.services import clients
from orderhub.services.orders import price_lines

log = logging.getLogger(__name__)


def quote(db: Session, principal: Principal, body: QuoteIn) -> dict:
    customer_id = target_customer(principal, body.customer_id)
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise ApiError(422, "unknown_customer", "customer does not exist")
    priced, currency = price_lines(db, customer_id, body.lines)
    service_level = body.service_level or customer.default_service_level
    subtotal = sum(line["line_total_cents"] for line in priced)
    weight = sum(line["weight_grams"] * line["quantity"] for line in priced)
    ship_to = body.ship_to.model_dump()
    db.commit()  # release the connection's transaction before the outbound calls

    available: dict[str, int | None] = {}
    try:
        available = dict(
            clients.get_inventory_client().availability(str(customer_id), [line["sku"] for line in priced])
        )
        inventory_ok = True
    except Exception as exc:  # noqa: BLE001
        inventory_ok = False
        log.warning("availability lookup failed", extra={"error": f"{type(exc).__name__}: {exc}"})
    availability = [
        {
            "sku": line["sku"],
            "requested": line["quantity"],
            "available": available.get(line["sku"], 0) if inventory_ok else None,
        }
        for line in priced
    ]

    shipping_cents = carrier = service = None
    try:
        rate = clients.get_shipping_client().quote_rate(
            customer_id=str(customer_id), ship_to=ship_to, service_level=service_level, weight_grams=weight
        )
        shipping_cents = int(rate["amount_cents"])
        carrier = rate.get("carrier")
        service = rate.get("service")
        if rate.get("currency") and rate["currency"] != currency:
            log.warning(
                "rate quote currency differs from order currency",
                extra={"rate_currency": rate["currency"], "order_currency": currency},
            )
    except Exception as exc:  # noqa: BLE001
        log.warning("rate quote failed", extra={"error": f"{type(exc).__name__}: {exc}"})

    return {
        "subtotal_cents": subtotal,
        "shipping_cents": shipping_cents,
        "total_cents": subtotal + (shipping_cents or 0),
        "currency": currency,
        "availability": availability,
        "carrier": carrier,
        "service": service,
    }
