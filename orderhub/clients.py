"""Calls to the inventory service."""

import os

from parcelry_common.http import InternalClient, ServiceError

INVENTORY_URL = os.environ.get("INVENTORY_URL", "http://inventory:8080")
INTERNAL_API_TOKEN = os.environ.get("INTERNAL_API_TOKEN", "")


class InsufficientStock(Exception):
    pass


_inventory: InternalClient | None = None


def inventory() -> InternalClient:
    global _inventory
    if _inventory is None:
        _inventory = InternalClient(INVENTORY_URL, INTERNAL_API_TOKEN)
    return _inventory


def reserve(order_id: str, customer_id: str, lines: list[dict]) -> dict:
    try:
        return inventory().post(
            "/internal/reservations", json={"order_id": order_id, "customer_id": customer_id, "lines": lines}
        )
    except ServiceError as exc:
        if exc.status == 409:
            raise InsufficientStock(exc.message) from exc
        raise


def release(reservation_id: str) -> None:
    inventory().delete(f"/internal/reservations/{reservation_id}")
