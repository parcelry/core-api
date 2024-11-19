import logging

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from orderhub.auth.deps import Principal, get_principal
from orderhub.auth.passwords import verify_password
from orderhub.auth.tokens import issue_user_token
from orderhub.config import get_settings
from orderhub.db import get_db
from orderhub.errors import ApiError
from orderhub.models import Customer, User, utcnow
from orderhub.schemas import LoginIn, MeOut, TokenOut

log = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, db: Session = Depends(get_db)) -> TokenOut:
    email = body.email.strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    if not verify_password(body.password, user.password_hash if user else None) or user is None:
        log.info("login failed", extra={"email": email})
        raise ApiError(401, "invalid_credentials", "invalid e-mail or password")
    if not user.active:
        raise ApiError(401, "invalid_credentials", "invalid e-mail or password")
    if user.customer_id is not None:
        customer = db.get(Customer, user.customer_id)
        if customer is None or customer.status != "active":
            raise ApiError(403, "customer_suspended", "customer account is suspended")
    user.last_login_at = utcnow()
    db.commit()
    settings = get_settings()
    token = issue_user_token(user)
    return TokenOut(access_token=token, expires_in=settings.jwt_ttl_seconds)


@router.get("/me", response_model=MeOut)
def me(principal: Principal = Depends(get_principal)) -> MeOut:
    return MeOut(
        id=principal.user_id,
        email=principal.email,
        role=principal.role,
        customer_id=principal.customer_id,
        auth_method=principal.auth_method,
    )
