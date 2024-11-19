"""Clients for the services core-api calls synchronously."""

from functools import lru_cache

from parcelry_common.http import InternalClient, ServiceError

from orderhub.config import get_settings

__all__ = ["InsufficientStock", "ServiceError", "get_inventory_client", "get_shipping_client"]


class InsufficientStock(Exception):
    def __init__(self, details: list | None = None) -> None:
        super().__init__("insufficient stock")
        self.details = details or []


class InventoryClient:
    def __init__(self, http) -> None:
        self._http = http

    def reserve(self, order_id: str, customer_id: str, lines: list[dict]) -> dict:
        body = {"order_id": order_id, "customer_id": customer_id, "lines": lines}
        try:
            return self._http.post("/internal/reservations", json=body)
        except ServiceError as exc:
            if exc.status == 409 and exc.code == "insufficient_stock":
                raise InsufficientStock(getattr(exc, "details", None)) from None
            raise

    def release(self, reservation_id: str) -> None:
        self._http.delete(f"/internal/reservations/{reservation_id}")

    def availability(self, customer_id: str, skus: list[str]) -> dict[str, int]:
        result = self._http.get("/internal/availability", params={"customer_id": customer_id, "sku": ",".join(skus)})
        found = {item["sku"]: item["available"] for item in result.get("items", [])}
        return {sku: found.get(sku, 0) for sku in skus}


class ShippingClient:
    def __init__(self, http) -> None:
        self._http = http

    def list_shipments(self, order_id: str) -> list[dict]:
        return self._http.get("/internal/shipments", params={"order_id": order_id}).get("items", [])

    def quote_rate(self, customer_id: str, ship_to: dict, service_level: str, weight_grams: int) -> dict:
        body = {
            "customer_id": customer_id,
            "ship_to": ship_to,
            "service_level": service_level,
            "weight_grams": weight_grams,
        }
        return self._http.post("/internal/rates/quote", json=body)


@lru_cache
def get_inventory_client() -> InventoryClient:
    settings = get_settings()
    return InventoryClient(InternalClient(settings.inventory_url, settings.internal_api_token))


@lru_cache
def get_shipping_client() -> ShippingClient:
    settings = get_settings()
    return ShippingClient(InternalClient(settings.shipping_url, settings.internal_api_token))
