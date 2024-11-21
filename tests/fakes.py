import uuid

from orderhub.services import clients


class ServiceDown(Exception):
    """Stands in for any transport error raised by a service client."""


class FakeInventory:
    def __init__(self) -> None:
        self.mode = "ok"  # ok | insufficient | down
        self.warehouse = "AMS1"
        self.stock: dict[str, int] = {}
        self.reserve_calls: list[dict] = []
        self.released: list[str] = []
        self.release_error: Exception | None = None
        self.reservations: dict[str, dict] = {}

    def reserve(self, order_id, customer_id, lines, preferred_warehouse=None):
        self.reserve_calls.append({"order_id": order_id, "customer_id": customer_id, "lines": lines})
        if self.mode == "down":
            raise ServiceDown("inventory unreachable")
        if self.mode == "insufficient":
            details = [{"sku": line["sku"], "requested": line["quantity"], "available": 0} for line in lines]
            raise clients.InsufficientStock(details)
        if order_id not in self.reservations:
            self.reservations[order_id] = {
                "reservation_id": str(uuid.uuid4()),
                "order_id": order_id,
                "warehouse_code": self.warehouse,
                "status": "active",
                "expires_at": "2030-01-01T00:00:00Z",
                "lines": lines,
            }
        return self.reservations[order_id]

    def release(self, reservation_id):
        if self.release_error is not None:
            raise self.release_error
        self.released.append(reservation_id)

    def availability(self, customer_id, skus):
        if self.mode == "down":
            raise ServiceDown("inventory unreachable")
        return {sku: self.stock.get(sku, 0) for sku in skus}


class FakeShipping:
    def __init__(self) -> None:
        self.down = False
        self.shipments: list[dict] = []
        self.quote_calls: list[dict] = []
        self.rate = {
            "carrier": "northwind",
            "service": "ground",
            "amount_cents": 695,
            "currency": "EUR",
            "estimated_days": 3,
        }

    def list_shipments(self, order_id):
        if self.down:
            raise ServiceDown("shipping unreachable")
        return [s for s in self.shipments if s["orderId"] == order_id]

    def quote_rate(self, customer_id, ship_to, service_level, weight_grams):
        self.quote_calls.append(
            {
                "customer_id": customer_id,
                "ship_to": ship_to,
                "service_level": service_level,
                "weight_grams": weight_grams,
            }
        )
        if self.down:
            raise ServiceDown("shipping unreachable")
        return dict(self.rate)
