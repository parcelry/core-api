from fastapi import APIRouter

from orderhub.api import api_keys, auth, customers, orders, products, users

v1 = APIRouter(prefix="/v1")
v1.include_router(auth.router)
v1.include_router(customers.router)
v1.include_router(users.router)
v1.include_router(api_keys.router)
v1.include_router(products.router)
v1.include_router(orders.router)
