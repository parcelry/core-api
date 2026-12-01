import uuid
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from orderhub.auth.passwords import API_KEY_PREFIX, hash_api_key
from orderhub.auth.tokens import InvalidToken, decode_user_token
from orderhub.db import get_db
from orderhub.errors import ApiError, forbidden
from orderhub.models import ApiKey, Customer, User, utcnow
from orderhub.models.accounts import ROLE_MERCHANT_ADMIN, ROLE_STAFF


@dataclass(frozen=True)
class Principal:
    role: str
    customer_id: uuid.UUID | None
    user_id: uuid.UUID | None = None
    email: str | None = None
    auth_method: str = "jwt"
    api_key_id: uuid.UUID | None = None

    @property
    def is_staff(self) -> bool:
        return self.role == ROLE_STAFF

    @property
    def is_admin(self) -> bool:
        return self.role in (ROLE_STAFF, ROLE_MERCHANT_ADMIN)

    @property
    def actor(self) -> str:
        if self.email:
            return self.email
        return f"api_key:{self.api_key_id}"


def _unauthorized(message: str = "authentication required") -> ApiError:
    return ApiError(401, "unauthorized", message)


def _from_api_key(db: Session, key: str) -> Principal:
    if not key.startswith(API_KEY_PREFIX):
        raise _unauthorized("invalid API key")
    row = db.scalar(select(ApiKey).where(ApiKey.key_hash == hash_api_key(key), ApiKey.revoked_at.is_(None)))
    if row is None:
        raise _unauthorized("invalid API key")
    customer = db.get(Customer, row.customer_id)
    if customer is None or customer.status != "active":
        raise _unauthorized("invalid API key")
    now = utcnow()
    # last_used_at is informational; avoid a write on every request
    if row.last_used_at is None or (now - row.last_used_at).total_seconds() > 60:
        row.last_used_at = now
        db.commit()
    return Principal(
        role=ROLE_MERCHANT_ADMIN, customer_id=row.customer_id, auth_method="api_key", api_key_id=row.id
    )


def _from_bearer(db: Session, token: str) -> Principal:
    try:
        claims = decode_user_token(token)
    except InvalidToken as exc:
        raise _unauthorized(str(exc) or "invalid token") from exc
    try:
        user_id = uuid.UUID(str(claims.sub))
    except ValueError as exc:
        raise _unauthorized("invalid token") from exc
    row = db.execute(
        select(User, Customer.status).outerjoin(Customer, Customer.id == User.customer_id).where(User.id == user_id)
    ).first()
    if row is None or not row[0].active:
        raise _unauthorized("user is disabled")
    user, customer_status = row
    # A token outlives a suspension by up to its TTL, so the customer is checked on every request.
    if user.customer_id is not None and customer_status != "active":
        raise ApiError(403, "customer_suspended", "customer account is suspended")
    return Principal(role=user.role, customer_id=user.customer_id, user_id=user.id, email=user.email)


def get_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    authorization = request.headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() == "bearer" and token.strip():
        return _from_bearer(db, token.strip())
    api_key = request.headers.get("x-api-key")
    if api_key:
        return _from_api_key(db, api_key.strip())
    raise _unauthorized()


def require_staff(principal: Principal = Depends(get_principal)) -> Principal:
    if not principal.is_staff:
        raise forbidden("staff only")
    return principal


def require_admin(principal: Principal = Depends(get_principal)) -> Principal:
    if not principal.is_admin:
        raise forbidden("admin role required")
    return principal


def scope_customer(principal: Principal, requested: uuid.UUID | None = None) -> uuid.UUID | None:
    """Customer id a query must be restricted to (None = no restriction, staff only)."""
    if principal.is_staff:
        return requested
    if requested is not None and requested != principal.customer_id:
        raise forbidden("cannot access another customer")
    return principal.customer_id


def target_customer(principal: Principal, requested: uuid.UUID | None) -> uuid.UUID:
    """Customer id a write applies to. Staff must name one explicitly."""
    customer_id = scope_customer(principal, requested)
    if customer_id is None:
        raise ApiError(422, "validation_error", "customer_id is required for staff users")
    return customer_id
