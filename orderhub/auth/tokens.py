"""User access tokens (HS256, issuer `parcelry-core`).

The other services verify these locally with the same parcelry-common code.
"""

from parcelry_common.auth import AuthError, UserClaims, mint_user_token, verify_user_token

from orderhub.config import get_settings
from orderhub.models import User


class InvalidToken(Exception):
    pass


def issue_user_token(user: User) -> str:
    settings = get_settings()
    return mint_user_token(
        settings.jwt_secret,
        user_id=str(user.id),
        email=user.email,
        customer_id=str(user.customer_id) if user.customer_id else None,
        role=user.role,
        ttl=settings.jwt_ttl_seconds,
    )


def decode_user_token(token: str) -> UserClaims:
    try:
        return verify_user_token(token, get_settings().jwt_secret)
    except AuthError as exc:
        raise InvalidToken(str(exc)) from exc
