import hashlib
import secrets

from passlib.context import CryptContext

_pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")

API_KEY_PREFIX = "pcl_"

# Verified against when the e-mail is unknown so login timing does not reveal accounts.
_DUMMY_HASH = _pwd.hash("orderhub-dummy-password")


def hash_password(password: str) -> str:
    return _pwd.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    if not password_hash:
        _pwd.verify(password, _DUMMY_HASH)
        return False
    try:
        return _pwd.verify(password, password_hash)
    except ValueError:
        return False


def generate_api_key() -> str:
    return API_KEY_PREFIX + secrets.token_hex(20)


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()
