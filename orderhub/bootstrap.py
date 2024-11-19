"""Create the initial staff admin from BOOTSTRAP_ADMIN_EMAIL / BOOTSTRAP_ADMIN_PASSWORD.

Safe to run on every deploy: an existing user is left untouched.

    python -m orderhub.bootstrap
"""

import logging
import sys

from sqlalchemy import func, select

from orderhub.auth.passwords import hash_password
from orderhub.config import SERVICE_NAME, get_settings
from orderhub.db import session_scope
from orderhub.logging_config import configure_logging
from orderhub.models import User
from orderhub.models.accounts import ROLE_STAFF

log = logging.getLogger("orderhub.bootstrap")


def ensure_admin(email: str, password: str) -> bool:
    """Returns True when the user was created."""
    email = email.strip().lower()
    with session_scope() as db:
        existing = db.scalar(select(User).where(func.lower(User.email) == email))
        if existing is not None:
            return False
        db.add(User(email=email, password_hash=hash_password(password), role=ROLE_STAFF, customer_id=None))
    return True


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level, SERVICE_NAME)
    if not settings.bootstrap_admin_email or not settings.bootstrap_admin_password:
        log.info("BOOTSTRAP_ADMIN_EMAIL / BOOTSTRAP_ADMIN_PASSWORD not set, nothing to do")
        return 0
    created = ensure_admin(settings.bootstrap_admin_email, settings.bootstrap_admin_password)
    log.info("admin user created" if created else "admin user already exists", extra={"email": settings.bootstrap_admin_email})
    return 0


if __name__ == "__main__":
    sys.exit(main())
