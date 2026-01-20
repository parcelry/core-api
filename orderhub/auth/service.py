"""Authentication for /internal/* (calls from other Parcelry services)."""

import hmac
import logging

from fastapi import Request
from parcelry_common.auth import AuthError, verify_service_token

from orderhub.config import SERVICE_NAME, get_settings
from orderhub.errors import ApiError

log = logging.getLogger(__name__)


def require_service(request: Request) -> str:
    """Returns the name of the calling service."""
    settings = get_settings()
    authorization = request.headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() == "bearer" and token.strip():
        try:
            claims = verify_service_token(token.strip(), settings.service_auth_secret, SERVICE_NAME)
        except AuthError as exc:
            log.warning("rejected service token", extra={"path": request.url.path, "reason": str(exc)})
            raise ApiError(401, "unauthorized", "invalid service token") from exc
        return str(claims.get("iss", "unknown"))

    # TODO(CORE-1034): remove once notifications is off parcelry-common 1.x and
    # sends service JWTs like everyone else.
    static_token = request.headers.get("x-internal-token")
    if static_token and settings.internal_api_token:
        if hmac.compare_digest(static_token.encode(), settings.internal_api_token.encode()):
            log.info("legacy X-Internal-Token used", extra={"path": request.url.path})
            return "legacy"

    raise ApiError(401, "unauthorized", "service authentication required")
