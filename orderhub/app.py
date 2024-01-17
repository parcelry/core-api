import logging

from fastapi import FastAPI

from orderhub import __version__
from orderhub.config import settings
from orderhub.views import api_keys, auth, merchants, orders, products, shipments, stock

logging.basicConfig(level=settings.log_level)

app = FastAPI(title="orderhub", version=__version__)

app.include_router(api_keys.router, prefix="/api")
app.include_router(auth.router, prefix="/api")
app.include_router(merchants.router, prefix="/api")
app.include_router(products.router, prefix="/api")
app.include_router(orders.router, prefix="/api")
app.include_router(stock.router, prefix="/api")
app.include_router(shipments.router, prefix="/api")


@app.get("/healthz")
def healthz():
    return {"status": "ok"}
