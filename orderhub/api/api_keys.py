import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from orderhub.api.pagination import PageParams, page_params, paginate
from orderhub.auth.deps import Principal, require_admin, scope_customer, target_customer
from orderhub.auth.passwords import generate_api_key, hash_api_key
from orderhub.db import get_db
from orderhub.errors import ApiError, not_found
from orderhub.models import ApiKey, Customer, utcnow
from orderhub.schemas import ApiKeyCreated, ApiKeyIn, ApiKeyOut

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


@router.get("")
def list_api_keys(
    customer_id: uuid.UUID | None = Query(None),
    page: PageParams = Depends(page_params),
    principal: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(ApiKey).where(ApiKey.revoked_at.is_(None)).order_by(ApiKey.created_at.desc())
    scoped = scope_customer(principal, customer_id)
    if scoped is not None:
        stmt = stmt.where(ApiKey.customer_id == scoped)
    items, total = paginate(db, stmt, page)
    return {"items": [ApiKeyOut.model_validate(k).model_dump(mode="json") for k in items], "total": total}


@router.post("", status_code=201, response_model=ApiKeyCreated)
def create_api_key(
    body: ApiKeyIn, principal: Principal = Depends(require_admin), db: Session = Depends(get_db)
) -> ApiKeyCreated:
    customer_id = target_customer(principal, body.customer_id)
    if db.get(Customer, customer_id) is None:
        raise ApiError(422, "unknown_customer", "customer does not exist")
    key = generate_api_key()
    row = ApiKey(
        customer_id=customer_id,
        name=body.name,
        prefix=key[:12],
        key_hash=hash_api_key(key),
        created_by=principal.user_id,
    )
    db.add(row)
    db.commit()
    out = ApiKeyOut.model_validate(row)
    return ApiKeyCreated(**out.model_dump(), key=key)


@router.delete("/{key_id}", status_code=204)
def revoke_api_key(
    key_id: uuid.UUID, principal: Principal = Depends(require_admin), db: Session = Depends(get_db)
) -> Response:
    row = db.get(ApiKey, key_id)
    if row is None or row.revoked_at is not None:
        raise not_found("api key")
    if not principal.is_staff and row.customer_id != principal.customer_id:
        raise not_found("api key")
    row.revoked_at = utcnow()
    db.commit()
    return Response(status_code=204)
