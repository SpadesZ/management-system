# File Path: backend/app/db/tenancy.py
# Timestamp: 2026-12-20T18:00:00+08:00
# Version: v0.1
#
# M1 slices S3/S4 (SAI-MS v1.2.0-rc.3, appendix P section P6.10, MS-BE-010, MS-BE-020, MS-BE-027): the tenant of
# every database transaction, the database roles, and the tenant prefix of data kept outside the database.
#
# Tenant isolation is enforced by PostgreSQL row-level security (FORCE ROW LEVEL SECURITY, policies on
# current_setting('app.tenant_id')), not by application filters. This module only says which tenant a transaction
# belongs to: every transaction on an engine registered here starts with set_config('app.tenant_id', ..., true)
# (SET LOCAL). A transaction with no tenant sets nothing, and every query on a tenant table then fails (fail closed).
#
# Which tenant: the worker runs each job under the job's tenant (tenant_context). The API, the CLI and the seed run
# under the deployment tenant: Owner decision PX-14 option A (2026-12-20) makes a self-hosted deployment a single
# tenant on a single domain, and SAI section 20.2 SI-1/SI-3 forbid a second tenant in any deployment until the
# pre-authentication tenant resolution (MS-BE-031, Host or key tag -> tenant) and the cross-tenant tests pass. When
# MS-BE-031 is built, the API's default is replaced by the tenant resolved from the request.

from __future__ import annotations

import contextvars
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

# P6.10 step 1: the default tenant has a fixed UUID; existing single-company data moves into it.
DEFAULT_TENANT_ID = uuid.UUID("6d5f1c0e-3a1b-4c8e-9f00-000000000001")
DEFAULT_TENANT_NAME = "Default tenant"

# P6.10 "database roles". The migrator is the role that owns the tables (the DATABASE_URL user, used for
# migrations and the seed only); the other four never own anything and never bypass row-level security.
ROLE_APP = "ms_app"
ROLE_WORKER = "ms_worker"
ROLE_MAINTENANCE = "ms_maintenance"
ROLE_PLATFORM = "ms_platform"
MANAGED_ROLES = (ROLE_APP, ROLE_WORKER, ROLE_MAINTENANCE, ROLE_PLATFORM)

# Platform tables: no tenant_id, no grant to ms_app or ms_worker (P6.10: "no global table an application role can
# read"). Every other table in schema public is a tenant table with tenant_id and FORCE ROW LEVEL SECURITY.
# M1 S8 (revision e8b1d4f0a789): the controlled registry of plan 25.3 is a platform table too (tenants only choose
# ACTIVE entries, through registry_active_entries()).
PLATFORM_TABLES = frozenset(
    {"alembic_version", "tenants", "platform_audit_logs", "tenant_migration_snapshots", "tenant_backfill_progress",
     "resource_registry_entries"}
)

# P1.7 tenant states. The worker serves tenants whose data is kept; PURGING and PURGED get no work.
TENANT_STATUSES = ("TRIAL", "TRIAL_EXPIRED", "ACTIVE", "SUSPENDED", "TERMINATED", "PURGING", "PURGED")

GUC = "app.tenant_id"

_current_tenant: contextvars.ContextVar[uuid.UUID | None] = contextvars.ContextVar("ms_tenant_id", default=None)


class TenantContextError(RuntimeError):
    """Raised where a tenant is required and none is set (fail closed)."""


def _as_uuid(value: uuid.UUID | str) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


@contextmanager
def tenant_context(tenant_id: uuid.UUID | str) -> Iterator[uuid.UUID]:
    """Run the enclosed database transactions (and Redis and file access) as tenant_id."""
    token = _current_tenant.set(_as_uuid(tenant_id))
    try:
        yield _current_tenant.get()
    finally:
        _current_tenant.reset(token)


def context_tenant() -> uuid.UUID | None:
    return _current_tenant.get()


def deployment_tenant_id() -> uuid.UUID:
    from app.core.config import get_settings

    return _as_uuid(get_settings().deployment_tenant_id)


def current_tenant_id(*, default_to_deployment: bool = True) -> uuid.UUID:
    """The tenant of the current work: the tenant_context, else (API, CLI) the deployment tenant."""
    tenant = _current_tenant.get()
    if tenant is None and default_to_deployment:
        tenant = deployment_tenant_id()
    if tenant is None:
        raise TenantContextError("no tenant is set for this work; refusing to touch tenant data")
    return tenant


def install_tenant_guc(engine, *, default_to_deployment: bool) -> None:
    """Every transaction on engine starts with SET LOCAL app.tenant_id (P6.10 step 3).

    default_to_deployment: the API and migrator engines use the deployment tenant when no tenant_context is set;
    the worker engine does not (a worker transaction without a job tenant sets nothing and fails closed)."""
    from sqlalchemy import event

    @event.listens_for(engine, "begin")
    def _set_tenant(conn) -> None:  # pragma: no cover - exercised by the live tests
        tenant = _current_tenant.get()
        if tenant is None and default_to_deployment:
            tenant = deployment_tenant_id()
        if tenant is not None:
            conn.exec_driver_sql("SELECT pg_catalog.set_config(%(guc)s, %(tenant)s, true)", {"guc": GUC, "tenant": str(tenant)})


def redis_key(*parts: object, tenant_id: uuid.UUID | str | None = None) -> str:
    """MS-BE-010: every Redis key starts with t:{tenant_id}:."""
    tenant = _as_uuid(tenant_id) if tenant_id is not None else current_tenant_id()
    if not parts:
        raise ValueError("a Redis key needs at least one part after the tenant prefix")
    return ":".join(["t", str(tenant), *(str(part) for part in parts)])


def tenant_file_dir(base_dir: str | Path, tenant_id: uuid.UUID | str) -> Path:
    """MS-BE-010: export and billing import files live under tenants/{tenant_id}/."""
    return Path(base_dir) / "tenants" / str(_as_uuid(tenant_id))


def path_belongs_to_tenant(path: str | Path, base_dir: str | Path, tenant_id: uuid.UUID | str) -> bool:
    """True only when path is inside tenants/{tenant_id}/ of base_dir (checked before any file is served)."""
    root = tenant_file_dir(base_dir, tenant_id).resolve()
    try:
        Path(path).resolve().relative_to(root)
    except ValueError:
        return False
    return True
