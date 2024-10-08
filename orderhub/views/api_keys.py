import hashlib
import secrets
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from orderhub.db import get_db
from orderhub.models import ApiKey, User
from orderhub.security import current_user

router = APIRouter(prefix="/api-keys")


class ApiKeyIn(BaseModel):
    name: str = "default"


def _key(k: ApiKey) -> dict:
    return {"id": str(k.id), "name": k.name, "prefix": k.prefix, "created_at": k.created_at.isoformat()}


@router.get("")
def list_keys(user: User = Depends(current_user), db: Session = Depends(get_db)):
    stmt = select(ApiKey).where(ApiKey.customer_id == user.customer_id, ApiKey.revoked_at.is_(None))
    return [_key(k) for k in db.scalars(stmt)]


@router.post("", status_code=201)
def create_key(body: ApiKeyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.customer_id is None:
        raise HTTPException(422, "API keys belong to a customer")
    plaintext = "pcl_" + secrets.token_hex(20)
    key = ApiKey(
        customer_id=user.customer_id,
        name=body.name,
        prefix=plaintext[:12],
        key_hash=hashlib.sha256(plaintext.encode()).hexdigest(),
        created_by=user.id,
    )
    db.add(key)
    db.commit()
    return {**_key(key), "key": plaintext}


@router.delete("/{key_id}", status_code=204)
def revoke_key(key_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    key = db.get(ApiKey, key_id)
    if key is None or key.customer_id != user.customer_id:
        raise HTTPException(404, "API key not found")
    key.revoked_at = datetime.now(timezone.utc)
    db.commit()
