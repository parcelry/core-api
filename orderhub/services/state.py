"""Which order statuses allow which operations."""

from orderhub.models.orders import (
    STATUS_CONFIRMED,
    STATUS_FULFILLING,
    STATUS_ON_HOLD,
    STATUS_PENDING,
)

CANCELLABLE = frozenset({STATUS_PENDING, STATUS_ON_HOLD, STATUS_CONFIRMED, STATUS_FULFILLING})
AWAITING_STOCK = frozenset({STATUS_PENDING, STATUS_ON_HOLD})


def can_cancel(current: str) -> bool:
    return current in CANCELLABLE
