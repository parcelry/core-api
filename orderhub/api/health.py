import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from orderhub.db import get_engine

log = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}


@router.get("/readyz")
def readyz():
    # The API only talks to Postgres; events leave through the outbox, so a
    # broker outage must not take the pods out of rotation.
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        log.warning("readiness check failed", extra={"error": f"{type(exc).__name__}: {exc}"})
        return JSONResponse({"status": "unavailable", "checks": {"database": "down"}}, status_code=503)
    return {"status": "ok", "checks": {"database": "ok"}}
