import hashlib
import time
import uuid

import jwt
from fastapi import Depends, HTTPException, Request
from passlib.context import CryptContext
from sqlalchemy import select
from sqlalchemy.orm import Session

from orderhub.config import settings
from orderhub.db import get_db
from orderhub.models import ApiKey, User

pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")

ISSUER = "parcelry-core"


def hash_password(password: str) -> str:
    return pwd.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return pwd.verify(password, password_hash)


def create_token(user: User) -> str:
    now = int(time.time())
    claims = {
        "sub": str(user.id),
        "email": user.email,
        "merchant_id": str(user.merchant_id) if user.merchant_id else None,
        "role": user.role,
        "iat": now,
        "exp": now + settings.jwt_ttl_seconds,
        "iss": ISSUER,
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm="HS256")


def _user_for_api_key(db: Session, key: str) -> User:
    row = db.scalar(
        select(ApiKey).where(ApiKey.key_hash == hashlib.sha256(key.encode()).hexdigest(), ApiKey.revoked_at.is_(None))
    )
    if row is None:
        raise HTTPException(401, "invalid API key")
    # a key acts as a merchant admin of its merchant
    return User(id=row.created_by, email="", role="merchant_admin", merchant_id=row.merchant_id, active=True)


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    api_key = request.headers.get("x-api-key")
    if api_key:
        return _user_for_api_key(db, api_key)
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(401, "authentication required")
    try:
        claims = jwt.decode(header[7:], settings.jwt_secret, algorithms=["HS256"], issuer=ISSUER)
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "invalid token") from exc
    user = db.get(User, uuid.UUID(claims["sub"]))
    if user is None or not user.active:
        raise HTTPException(401, "invalid token")
    return user


def require_staff(user: User = Depends(current_user)) -> User:
    if user.role != "staff":
        raise HTTPException(403, "staff only")
    return user
