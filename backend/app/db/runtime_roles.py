# File Path: backend/app/db/runtime_roles.py
# Timestamp: 2026-12-20T18:00:00+08:00
# Version: v0.1
#
# M1 S4 (SAI-MS v1.2.0-rc.3 P6.10 "database roles", MS-BE-010, MS-BE-031 acceptance "4 roles rolbypassrls = false
# and own nothing"): the runtime connection of the API (ms_app) and of the worker (ms_worker) is checked at start.
# Production-like environments refuse to start when the runtime login could bypass row-level security or the
# privileges of its role: a superuser, a BYPASSRLS login, a login that owns a table or can use an owner's
# privileges (RESET ROLE would undo SET ROLE), no separate APP_DATABASE_URL / WORKER_DATABASE_URL, or a session
# that is not running as the runtime role. Development logs the same findings as a warning: the fallback keeps
# row-level security on (SET ROLE), but SQL that runs RESET ROLE could leave it.

from __future__ import annotations

import logging

from sqlalchemy import text

from app.core.config import get_settings
from app.db.seed import AccountSafetyError
from app.db.tenancy import ROLE_APP, ROLE_WORKER

logger = logging.getLogger(__name__)

_RUNTIME = {
    "api": (ROLE_APP, "APP_DATABASE_URL", "app_database_url"),
    "worker": (ROLE_WORKER, "WORKER_DATABASE_URL", "worker_database_url"),
}

_FACTS_SQL = text(
    """
    SELECT
        current_user AS current_role_name,
        login.rolsuper AS login_super,
        login.rolbypassrls AS login_bypassrls,
        target.rolsuper OR target.rolbypassrls AS role_unsafe,
        (SELECT count(*) FROM pg_catalog.pg_class c
           JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
          WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%'
            AND pg_catalog.pg_has_role(session_user, c.relowner, 'USAGE')) AS usable_owned_relations,
        (SELECT count(*) FROM pg_catalog.pg_namespace n
          WHERE n.nspname = 'public' AND pg_catalog.pg_has_role(session_user, n.nspowner, 'USAGE')) AS owns_schema
    FROM pg_catalog.pg_roles login
    LEFT JOIN pg_catalog.pg_roles target ON target.rolname = :role
    WHERE login.rolname = session_user
    """
)


class RuntimeRoleError(AccountSafetyError):
    """The runtime database login could bypass tenant isolation; the start is refused (exit code 1)."""


def runtime_role_problems(connection, role: str, *, separate_url: bool, url_name: str) -> list[str]:
    facts = connection.execute(_FACTS_SQL, {"role": role}).mappings().one()
    problems: list[str] = []
    if not separate_url:
        problems.append(
            f"{url_name} is not set: the runtime connection would use DATABASE_URL, the role that owns the tables"
        )
    if facts["login_super"]:
        problems.append("the runtime login is a superuser (superusers bypass row-level security)")
    if facts["login_bypassrls"]:
        problems.append("the runtime login has BYPASSRLS")
    if facts["role_unsafe"] is None:
        problems.append(f"database role {role} does not exist (run the migrations first)")
    elif facts["role_unsafe"]:
        problems.append(f"database role {role} has SUPERUSER or BYPASSRLS")
    if facts["usable_owned_relations"] or facts["owns_schema"]:
        problems.append(
            "the runtime login owns tables or schema public, or can use an owner's privileges (RESET ROLE would "
            "leave row-level security)"
        )
    if facts["current_role_name"] != role:
        problems.append(f"the runtime session runs as {facts['current_role_name']!r}, not {role!r}")
    return problems


def verify_runtime_connection(kind: str = "api") -> None:
    """Called by init_db() after migrations and the seed, still under the start-up lock."""
    from app.db import session as db_session

    role, url_name, field = _RUNTIME[kind]
    settings = get_settings()
    runtime_engine = db_session.engine if kind == "api" else db_session.worker_engine
    with runtime_engine.connect() as connection:
        problems = runtime_role_problems(
            connection, role, separate_url=getattr(settings, field) is not None, url_name=url_name
        )
        connection.rollback()
    if not problems:
        return
    if settings.is_production_like:
        raise RuntimeRoleError(
            f"Refusing to start: the {kind} database connection must run as {role} (SAI P6.10, MS-BE-010). Set "
            f"{url_name} to a login that is a member of {role}, owns nothing and is not a superuser, for example "
            f"CREATE ROLE <login> LOGIN PASSWORD '...' IN ROLE {role}. Problems: " + "; ".join(problems) + "."
        )
    logger.warning(
        "APP_ENV=%s: the %s database connection is not isolated as %s (%s). Row-level security still applies; a "
        "production-like start refuses this.",
        settings.app_env,
        kind,
        role,
        "; ".join(problems),
    )


class TenantCountError(AccountSafetyError):
    """SAI section 20.2 SI-3: a second tenant exists, or the deployment tenant is missing; the start is refused."""


def verify_single_tenant(migrator_connection) -> None:
    """SI-3: no second tenant may exist until row-level security, the pre-authentication tenant resolution
    (MS-BE-031) and the cross-tenant negative tests pass; the deployment tenant must exist (else the API would see
    no data). Production-like environments refuse to start; development logs a warning (the tests create a second
    tenant on purpose)."""
    from app.db.tenancy import deployment_tenant_id

    settings = get_settings()
    tenant = deployment_tenant_id()
    rows = [str(row) for row in migrator_connection.execute(text("SELECT id FROM tenants ORDER BY id")).scalars()]
    migrator_connection.rollback()
    problems: list[str] = []
    if len(rows) > 1:
        problems.append(f"{len(rows)} tenants exist; SAI 20.2 SI-3 allows one until MS-BE-031 passes")
    if str(tenant) not in rows:
        problems.append("the deployment tenant (DEPLOYMENT_TENANT_ID) does not exist in table tenants")
    if not problems:
        return
    if settings.is_production_like:
        raise TenantCountError("Refusing to start: " + "; ".join(problems) + ".")
    logger.warning("APP_ENV=%s: %s.", settings.app_env, "; ".join(problems))
