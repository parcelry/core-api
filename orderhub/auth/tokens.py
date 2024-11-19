"""User access tokens (HS256, issuer `parcelry-core`).

inventory, shipping and notifications verify these locally with the same secret.
"""

import time
from dataclasses import dataclass

import jwt

from orderhub.config import JWT_ISSUER, get_settings
from orderhub.models import User

ALGORITHM = "HS256"


class InvalidToken(Exception):
    pass


@dataclass(frozen=True)
class Claims:
    sub: str
    email: str
    role: str
    customer_id: str | None


def issue_user_token(user: User) -> str:
    settings = get_settings()
    now = int(time.time())
    claims = {
        "sub": str(user.id),
        "email": user.email,
        "customer_id": str(user.customer_id) if user.customer_id else None,
        "role": user.role,
        "iat": now,
        "exp": now + settings.jwt_ttl_seconds,
        "iss": JWT_ISSUER,
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm=ALGORITHM)


def decode_user_token(token: str) -> Claims:
    try:
        claims = jwt.decode(
            token,
            get_settings().jwt_secret,
            algorithms=[ALGORITHM],
            issuer=JWT_ISSUER,
            options={"require": ["exp", "iss", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidToken(f"invalid token: {exc}") from exc
    return Claims(
        sub=claims["sub"],
        email=claims.get("email", ""),
        role=claims.get("role", ""),
        customer_id=claims.get("customer_id"),
    )
