from datetime import UTC, datetime

from orderhub.models import Customer, Order, Product


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def order_to_dict(order: Order) -> dict:
    customer_id = str(order.customer_id)
    return {
        "id": str(order.id),
        "order_number": order.order_number,
        "customer_id": customer_id,
        # Deprecated alias of customer_id, kept for pre-v2 API clients.
        "merchant_id": customer_id,
        "external_ref": order.external_ref,
        "status": order.status,
        "lines": [
            {
                "sku": line.sku,
                "name": line.name,
                "quantity": line.quantity,
                "unit_price_cents": line.unit_price_cents,
                "line_total_cents": line.line_total_cents,
            }
            for line in order.lines
        ],
        "subtotal_cents": order.subtotal_cents,
        "total_cents": order.total_cents,
        "currency": order.currency,
        "ship_to": order.ship_to,
        "service_level": order.service_level,
        "reservation_id": order.reservation_id,
        "warehouse_code": order.warehouse_code,
        "carrier": order.carrier,
        "tracking_number": order.tracking_number,
        "notes": order.notes,
        "created_at": iso(order.created_at),
        "updated_at": iso(order.updated_at),
    }


def customer_to_dict(customer: Customer) -> dict:
    return {
        "id": str(customer.id),
        "name": customer.name,
        "slug": customer.slug,
        "contact_email": customer.contact_email,
        "status": customer.status,
        "shipping_prefs": customer.shipping_prefs,
        "created_at": iso(customer.created_at),
    }


def event_lines(order: Order) -> list[dict]:
    return [
        {"sku": line.sku, "quantity": line.quantity, "unit_price_cents": line.unit_price_cents}
        for line in order.lines
    ]


def product_event_data(product: Product) -> dict:
    return {
        "product_id": str(product.id),
        "customer_id": str(product.customer_id),
        "sku": product.sku,
        "name": product.name,
        "weight_grams": product.weight_grams,
        "length_mm": product.length_mm,
        "width_mm": product.width_mm,
        "height_mm": product.height_mm,
        "active": product.active,
    }


def order_created_data(order: Order) -> dict:
    return {
        "order_id": str(order.id),
        "order_number": order.order_number,
        "customer_id": str(order.customer_id),
        "status": order.status,
        "lines": event_lines(order),
        "total_cents": order.total_cents,
        "currency": order.currency,
        "ship_to": order.ship_to,
        "service_level": order.service_level,
        "created_at": iso(order.created_at),
    }


def order_confirmed_data(order: Order) -> dict:
    return {
        "order_id": str(order.id),
        "order_number": order.order_number,
        "customer_id": str(order.customer_id),
        "reservation_id": order.reservation_id,
        "warehouse_code": order.warehouse_code,
        "lines": event_lines(order),
        "total_cents": order.total_cents,
        "currency": order.currency,
        "ship_to": order.ship_to,
        "service_level": order.service_level,
    }


def order_cancelled_data(order: Order, reservation_id: str | None, reason: str) -> dict:
    return {
        "order_id": str(order.id),
        "order_number": order.order_number,
        "customer_id": str(order.customer_id),
        "reservation_id": reservation_id,
        "reason": reason,
    }
