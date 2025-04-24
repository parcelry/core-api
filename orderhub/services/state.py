"""Order status machine.

Statuses only ever move forward along
pending/on_hold -> confirmed -> fulfilling -> shipped -> delivered.
``cancelled`` is terminal. Shipment events can arrive late or out of order
(separate queues, redeliveries), so every transition goes through
``can_advance`` and stale events are recorded on the timeline without
touching the status.
"""

from orderhub.models.orders import (
    STATUS_CANCELLED,
    STATUS_CONFIRMED,
    STATUS_DELIVERED,
    STATUS_FULFILLING,
    STATUS_ON_HOLD,
    STATUS_PENDING,
    STATUS_SHIPPED,
)

_RANK = {
    STATUS_PENDING: 0,
    STATUS_ON_HOLD: 0,
    STATUS_CONFIRMED: 1,
    STATUS_FULFILLING: 2,
    STATUS_SHIPPED: 3,
    STATUS_DELIVERED: 4,
}

CANCELLABLE = frozenset({STATUS_PENDING, STATUS_ON_HOLD, STATUS_CONFIRMED, STATUS_FULFILLING})
AWAITING_STOCK = frozenset({STATUS_PENDING, STATUS_ON_HOLD})


def can_advance(current: str, target: str) -> bool:
    if current == STATUS_CANCELLED or target == STATUS_CANCELLED:
        return False
    return _RANK[target] > _RANK[current]


def can_cancel(current: str) -> bool:
    return current in CANCELLABLE
