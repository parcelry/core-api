import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

from orderhub import __version__
from orderhub.api import health, internal, legacy, v1
from orderhub.config import SERVICE_NAME, get_settings
from orderhub.db import get_engine
from orderhub.errors import install_error_handlers
from orderhub.logging_config import configure_logging, request_id_var

log = logging.getLogger("orderhub.http")

_QUIET_PATHS = {"/healthz", "/readyz"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("api starting", extra={"version": __version__})
    yield
    get_engine().dispose()
    log.info("api stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, SERVICE_NAME)
    app = FastAPI(title="Parcelry Core API", version=__version__, lifespan=lifespan)
    install_error_handlers(app)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = (request.headers.get("x-request-id") or str(uuid.uuid4()))[:64]
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            if request.url.path not in _QUIET_PATHS:
                log.info(
                    "request",
                    extra={
                        "method": request.method,
                        "path": request.url.path,
                        "status": response.status_code,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    },
                )
            return response
        finally:
            request_id_var.reset(token)

    app.include_router(health.router)
    app.include_router(v1)
    app.include_router(legacy.router)
    app.include_router(internal.router)
    return app


app = create_app()
