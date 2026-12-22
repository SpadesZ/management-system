# File Path: backend/app/core/reference_errors.py
# Timestamp: 2026-12-22T12:00:00+08:00
# Version: v0.1
# Backstop for MS-D130/MS-D142 (audit W M-1, audit Y N-3): the routers look up every body id before they write
# (app/services/reference_check.py), and this handler turns any composite tenant foreign key violation that still
# reaches the API (an id field a router does not check yet) into the same 400 for a missing id and another tenant's
# id, instead of a 500 with a traceback. Every other integrity error keeps its 500.

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from psycopg2 import errors as pg_errors
from sqlalchemy.exc import IntegrityError

logger = logging.getLogger("app.reference_errors")

TENANT_FOREIGN_KEY_SUFFIX = "_fkey_tenant"
INVALID_REFERENCE = {"detail": "Invalid reference"}


def tenant_foreign_key_constraint(exc: IntegrityError) -> str | None:
    orig = getattr(exc, "orig", None)
    if not isinstance(orig, pg_errors.ForeignKeyViolation):
        return None
    name = getattr(getattr(orig, "diag", None), "constraint_name", None) or ""
    return name if name.endswith(TENANT_FOREIGN_KEY_SUFFIX) else None


def register_reference_error_handler(app: FastAPI) -> None:
    @app.exception_handler(IntegrityError)
    async def integrity_error(request: Request, exc: IntegrityError):
        constraint = tenant_foreign_key_constraint(exc)
        if constraint is None:
            raise exc
        logger.warning("unchecked body id: %s %s violated %s", request.method, request.url.path, constraint)
        return JSONResponse(status_code=400, content=INVALID_REFERENCE)
