import logging

from sqlalchemy.orm import Session

from orderhub.models import Order, Product, Shipment
from orderhub.shipping import carriers

log = logging.getLogger(__name__)

DEFAULT_CARRIER = "northwind"


def create_shipment(db: Session, order: Order) -> Shipment:
    weight = 0
    for line in order.lines:
        product = db.query(Product).filter_by(merchant_id=order.merchant_id, sku=line.sku).one()
        weight += product.weight_grams * line.quantity
    shipment = Shipment(order_id=order.id, carrier=DEFAULT_CARRIER, status="pending")
    db.add(shipment)
    try:
        label = carriers.buy_label(DEFAULT_CARRIER, order.order_number, order.ship_to, weight)
    except carriers.CarrierError:
        log.exception("label purchase failed for %s", order.order_number)
        return shipment
    shipment.tracking_number = label["tracking_number"]
    shipment.label_zpl = label["label_zpl"]
    shipment.status = "label_created"
    order.status = "fulfilling"
    return shipment
