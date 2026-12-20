# File Path: backend/app/core/audit.py
# Timestamp: 2026-12-20T12:00:00+08:00
# Version: v0.2

import ipaddress
from contextvars import ContextVar
from typing import Any

from sqlalchemy.orm import Session

from app.models.entities import AuditLog

# M1 slice S2 (MS-D19): the address of the client of the request being handled, set by
# RequestClientAddressMiddleware. It is the peer address the ASGI server reports: uvicorn replaces it with the
# X-Forwarded-For address only when the peer is a trusted proxy (by default 127.0.0.1, --forwarded-allow-ips).
# Outside a request (CLI, seed, worker) it is None.
_request_client_address: ContextVar[str | None] = ContextVar("request_client_address", default=None)


def normalized_client_address(host: object) -> str | None:
    """The host as a normalised IP address, or None when it is not one (so a long or odd value never reaches the
    64-character column)."""
    if not isinstance(host, str):
        return None
    try:
        return str(ipaddress.ip_address(host.strip()))
    except ValueError:
        return None


def current_client_address() -> str | None:
    return _request_client_address.get()


class RequestClientAddressMiddleware:
    """Pure ASGI middleware: keeps the request's client address in a context variable for write_audit_log."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        client = scope.get("client")
        token = _request_client_address.set(normalized_client_address(client[0] if client else None))
        try:
            await self.app(scope, receive, send)
        finally:
            _request_client_address.reset(token)


def write_audit_log(
    db: Session,
    *,
    actor_user_id: int | None,
    action: str,
    resource_type: str,
    resource_id: str | None,
    source: str,
    ip_address: str | None,
    before_json: dict[str, Any] | None,
    after_json: dict[str, Any] | None,
    metadata_json: dict[str, Any] | None = None,
) -> None:
    log = AuditLog(
        actor_user_id=actor_user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        source=source,
        # An address given by the caller wins; otherwise the address of the current request (MS-D19).
        ip_address=ip_address if ip_address is not None else current_client_address(),
        before_json=before_json,
        after_json=after_json,
        metadata_json=metadata_json or {},
    )
    db.add(log)
