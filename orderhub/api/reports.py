import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from orderhub.auth.deps import Principal, get_principal, scope_customer
from orderhub.db import get_db
from orderhub.services import reports

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/summary")
def summary(
    customer_id: uuid.UUID | None = Query(None),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    return reports.summary(db, scope_customer(principal, customer_id))
