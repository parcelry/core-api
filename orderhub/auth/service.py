"""Authentication for /internal/* (calls from other Parcelry services)."""

import logging

from fastapi import Request

from orderhub.config import get_settings
from orderhub.errors import ApiError

log = logging.getLogger(__name__)


def require_service(request: Request) -> str:
    settings = get_settings()
    token = request.headers.get("x-internal-token")
    if not settings.internal_api_token or token != settings.internal_api_token:
        log.warning("rejected internal call", extra={"path": request.url.path})
        raise ApiError(401, "unauthorized", "service authentication required")
    return "internal"
