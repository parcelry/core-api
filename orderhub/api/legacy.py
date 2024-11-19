"""Un-versioned order routes from before /v1 existed.

The ERP connector some early customers run still posts to /api/orders.
"""

from fastapi import APIRouter

from orderhub.api import orders

router = APIRouter(prefix="/api", tags=["legacy"], deprecated=True)

router.add_api_route("/orders", orders.create_order, methods=["POST"], status_code=201)
router.add_api_route("/orders", orders.list_orders, methods=["GET"])
router.add_api_route("/orders/{order_id}", orders.get_order, methods=["GET"])
