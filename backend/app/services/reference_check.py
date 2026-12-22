# File Path: backend/app/services/reference_check.py
# Timestamp: 2026-12-22T12:00:00+08:00
# Version: v0.1
# Ids in request bodies (MS-D130, MS-D142; audit W M-1, audit Y N-3): every body id that becomes a foreign key is
# looked up under the tenant's RLS before the write, so a missing id and another tenant's id get the same 400
# instead of the composite foreign key's 500. The check reads with the request's own session, so it sees exactly
# what the foreign key would accept.

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session


def require_reference(db: Session, model, value: int | None, field: str) -> None:
    """400 "Invalid {field}" when value is set and no row of model with that id is visible to this tenant."""
    if value is None:
        return
    if db.scalar(select(model.id).where(model.id == value)) is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid {field}")
