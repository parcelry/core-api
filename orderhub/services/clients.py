"""Clients for the services core-api calls synchronously."""

from functools import lru_cache

from parcelry_common.clients import InsufficientStock, InventoryClient, ServiceError, ShippingClient

from orderhub.config import SERVICE_NAME, get_settings

__all__ = ["InsufficientStock", "ServiceError", "get_inventory_client", "get_shipping_client"]


@lru_cache
def get_inventory_client() -> InventoryClient:
    settings = get_settings()
    return InventoryClient(
        settings.inventory_url,
        service_name=SERVICE_NAME,
        secret=settings.service_auth_secret,
        timeout=settings.http_timeout_seconds,
    )


@lru_cache
def get_shipping_client() -> ShippingClient:
    settings = get_settings()
    return ShippingClient(
        settings.shipping_url,
        service_name=SERVICE_NAME,
        secret=settings.service_auth_secret,
        timeout=settings.http_timeout_seconds,
    )
