# File Path: backend/app/db/runtime_roles.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.2
#
# M1 S4 (SAI-MS v1.2.0-rc.3 P6.10 "database roles", MS-BE-010, MS-BE-031 acceptance "4 roles rolbypassrls = false
# and own nothing"): the runtime connection of the API (ms_app) and of the worker (ms_worker) is checked at start.
# Production-like environments refuse to start when the runtime login could bypass row-level security or the
# privileges of its role: a superuser, a BYPASSRLS login, a login that owns a table or can use an owner's
# privileges (RESET ROLE would undo SET ROLE), no separate APP_DATABASE_URL / WORKER_DATABASE_URL, or a session
# that is not running as the runtime role. Development logs the same findings as a warning: the fallback keeps
# row-level security on (SET ROLE), but SQL that runs RESET ROLE could leave it.
#
# M1 follow-up: start_runtime() is the whole database start of a runtime process (MS-D131, auditor W M-2): no
# migration, no seed; the schema must be at the code's revision (refused in every environment when it is not), the
# deployment tenant must exist and the database must refuse a second tenant (SI-3, revision e6f9b2c7a456), and the
# login is checked as above. A login that is a member of any role other than its runtime role is refused too
# (auditor W L-2: a login in ms_app and ms_platform passed, and RESET ROLE gave it ms_platform's privileges).

from __future__ import annotations

import logging

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.config import RUNTIME_URL_SETTINGS, get_settings, migrator_credentials_given
from app.db.seed import AccountSafetyError
from app.db.tenancy import ROLE_APP, ROLE_MAINTENANCE, ROLE_WORKER

logger = logging.getLogger(__name__)

_RUNTIME_ROLES = {"api": ROLE_APP, "worker": ROLE_WORKER, "maintenance": ROLE_MAINTENANCE}
_RUNTIME = {kind: (role, *RUNTIME_URL_SETTINGS[kind]) for kind, role in _RUNTIME_ROLES.items()}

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
          WHERE n.nspname = 'public' AND pg_catalog.pg_has_role(session_user, n.nspowner, 'USAGE')) AS owns_schema,
        (SELECT coalesce(array_agg(r.rolname::text ORDER BY r.rolname), ARRAY[]::text[]) FROM pg_catalog.pg_roles r
          WHERE r.rolname NOT IN (session_user, :role)
            AND pg_catalog.pg_has_role(session_user, r.oid, 'MEMBER')) AS other_memberships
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
    other = list(facts["other_memberships"] or [])
    if other:
        shown = ", ".join(other[:5]) + (f" and {len(other) - 5} more" if len(other) > 5 else "")
        problems.append(
            f"the runtime login is a member of roles other than {role} ({shown}); RESET ROLE would give it their "
            "privileges"
        )
    if facts["current_role_name"] != role:
        problems.append(f"the runtime session runs as {facts['current_role_name']!r}, not {role!r}")
    return problems


def _runtime_engine(kind: str):
    from app.db import session as db_session

    if kind == "api":
        return db_session.engine
    if kind == "worker":
        return db_session.worker_engine
    return db_session.get_maintenance_engine()


def verify_runtime_connection(kind: str = "api") -> None:
    """The login of this runtime process (part of start_runtime)."""
    role, url_name, field = _RUNTIME[kind]
    settings = get_settings()
    with _runtime_engine(kind).connect() as connection:
        problems = runtime_role_problems(
            connection, role, separate_url=getattr(settings, field) is not None, url_name=url_name
        )
        connection.rollback()
    _report_runtime_problems(kind, role, url_name, problems)


def _report_runtime_problems(kind: str, role: str, url_name: str, problems: list[str]) -> None:
    settings = get_settings()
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


class MigratorCredentialsError(AccountSafetyError):
    """MS-D131: a runtime process outside development was given the migrator's credentials."""


class SchemaRevisionError(AccountSafetyError):
    """MS-D131: the database schema is not at the revision of this release; the migration job has not run."""


_START_FACTS_SQL = text(
    "SELECT schema_revision, tenant_exists, single_tenant_guard FROM public.ms_runtime_start_facts(:tenant)"
)


def start_facts(connection, tenant) -> dict | None:
    """ms_runtime_start_facts(tenant) on a runtime connection; None when the function does not exist yet or the
    login may not run it (a schema before revision e6f9b2c7a456, or a login outside the runtime roles)."""
    try:
        row = connection.execute(_START_FACTS_SQL, {"tenant": str(tenant)}).mappings().one()
    except DBAPIError as exc:
        if getattr(exc.orig, "pgcode", None) in {"42883", "42501"}:
            connection.rollback()
            return None
        raise
    return dict(row)


def start_runtime(kind: str) -> None:
    """The database start of a runtime process: the API ("api"), the worker ("worker"), the partition maintenance
    job ("maintenance"). It never migrates, seeds or connects as the migrator (MS-D131, SAI P6.10).

    Refused in every environment: a schema that is not at this release's revision (the migration job has not run,
    or the database is newer). Refused in production-like environments, warned about in development: the
    migrator's credentials in this process, no runtime login of its own, a login that could leave row-level
    security, a missing deployment tenant, a database without the SI-3 guard."""
    from app.db.init_db import code_head_revision
    from app.db.tenancy import deployment_tenant_id

    role, url_name, field = _RUNTIME[kind]
    settings = get_settings()
    given = migrator_credentials_given(settings)
    if settings.is_production_like:
        # normally refused already by the settings check (app.core.config); repeated here before any connection
        if given:
            raise MigratorCredentialsError(
                f"Refusing to start: {' and '.join(given)} must not be set for the {kind} (SAI P6.10: the migrator "
                "connects only for migrations). Run python -m app.migrate with them, and start the "
                f"{kind} with {url_name} only."
            )
        if getattr(settings, field) is None:
            raise RuntimeRoleError(f"Refusing to start: {url_name} is not set; the {kind} must run as {role}.")
    head = code_head_revision()
    with _runtime_engine(kind).connect() as connection:
        facts = start_facts(connection, deployment_tenant_id())
        connection.rollback()
        problems = runtime_role_problems(
            connection, role, separate_url=getattr(settings, field) is not None, url_name=url_name
        )
        connection.rollback()
    if facts is None or facts["schema_revision"] != head:
        found = "an older schema (no ms_runtime_start_facts)" if facts is None else (
            f"revision {facts['schema_revision'] or '(none)'}"
        )
        raise SchemaRevisionError(
            f"Refusing to start: the database schema is at {found}, this release needs revision {head}. Run the "
            "migration job first (python -m app.migrate, with DATABASE_URL, the migrator); the "
            f"{kind} never migrates. If the database is newer, start the release that migrated it."
        )
    tenant_problems: list[str] = []
    if not facts["tenant_exists"]:
        tenant_problems.append("the deployment tenant (DEPLOYMENT_TENANT_ID) does not exist in table tenants")
    if not facts["single_tenant_guard"]:
        tenant_problems.append(
            "the database does not refuse a second tenant (index tenants_si3_single_tenant is missing; SAI 20.2 SI-3)"
        )
    if tenant_problems:
        if settings.is_production_like:
            raise TenantCountError("Refusing to start: " + "; ".join(tenant_problems) + ".")
        logger.warning("APP_ENV=%s: %s.", settings.app_env, "; ".join(tenant_problems))
    if given:
        logger.warning(
            "APP_ENV=%s: the %s was given %s, the migrator's credentials; a production-like start refuses this.",
            settings.app_env, kind, " and ".join(given),
        )
    _report_runtime_problems(kind, role, url_name, problems)
    if kind in ("api", "worker"):
        _verify_accounts(kind)


def _verify_accounts(kind: str) -> None:
    """The account refusals of the seed, as this process's runtime login (app.db.seed.verify_account_safety)."""
    from app.db import session as db_session
    from app.db.seed import verify_account_safety
    from app.db.tenancy import deployment_tenant_id, tenant_context

    factory = db_session.SessionLocal if kind == "api" else db_session.WorkerSessionLocal
    with tenant_context(deployment_tenant_id()):
        db = factory()
        try:
            verify_account_safety(db)
        finally:
            db.close()
