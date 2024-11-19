import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from orderhub.api.pagination import PageParams, page_params, paginate
from orderhub.auth.deps import Principal, require_admin, scope_customer
from orderhub.auth.passwords import hash_password
from orderhub.db import get_db
from orderhub.errors import ApiError, forbidden, not_found
from orderhub.models import Customer, User
from orderhub.models.accounts import MERCHANT_ROLES, ROLE_STAFF
from orderhub.schemas import UserIn, UserOut, UserPatch

router = APIRouter(prefix="/users", tags=["users"])


@router.get("")
def list_users(
    customer_id: uuid.UUID | None = Query(None),
    page: PageParams = Depends(page_params),
    principal: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(User).order_by(User.email)
    scoped = scope_customer(principal, customer_id)
    if scoped is not None:
        stmt = stmt.where(User.customer_id == scoped)
    items, total = paginate(db, stmt, page)
    return {"items": [UserOut.model_validate(u).model_dump(mode="json") for u in items], "total": total}


@router.post("", status_code=201, response_model=UserOut)
def create_user(
    body: UserIn, principal: Principal = Depends(require_admin), db: Session = Depends(get_db)
) -> User:
    if principal.is_staff:
        if body.role == ROLE_STAFF:
            if body.customer_id is not None:
                raise ApiError(422, "validation_error", "staff users cannot belong to a customer")
            customer_id = None
        else:
            if body.customer_id is None:
                raise ApiError(422, "validation_error", "customer_id is required for merchant users")
            customer_id = body.customer_id
    else:
        if body.role not in MERCHANT_ROLES:
            raise forbidden("cannot create staff users")
        customer_id = scope_customer(principal, body.customer_id)

    if customer_id is not None and db.get(Customer, customer_id) is None:
        raise ApiError(422, "unknown_customer", "customer does not exist")

    email = str(body.email).strip().lower()
    if db.scalar(select(User.id).where(func.lower(User.email) == email)) is not None:
        raise ApiError(409, "email_taken", "a user with this e-mail already exists")
    user = User(email=email, password_hash=hash_password(body.password), role=body.role, customer_id=customer_id)
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ApiError(409, "email_taken", "a user with this e-mail already exists") from exc
    return user


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: uuid.UUID,
    body: UserPatch,
    principal: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
) -> User:
    user = db.get(User, user_id)
    if user is None or (not principal.is_staff and user.customer_id != principal.customer_id):
        raise not_found("user")
    if body.role is not None and body.role != user.role:
        if not principal.is_staff and body.role not in MERCHANT_ROLES:
            raise forbidden("cannot grant the staff role")
        if (body.role == ROLE_STAFF) != (user.customer_id is None):
            raise ApiError(422, "validation_error", "role does not match the user's customer assignment")
        user.role = body.role
    if body.active is not None:
        if user.id == principal.user_id and not body.active:
            raise ApiError(409, "conflict", "you cannot deactivate yourself")
        user.active = body.active
    if body.password:
        user.password_hash = hash_password(body.password)
    db.commit()
    return user
