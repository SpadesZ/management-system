# File Path: backend/app/db/session.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.3
#
# M1 S3/S4 (SAI-MS v1.2.0-rc.3 P6.10, MS-BE-010): the database engines.
#   get_migrator_engine()    DATABASE_URL: the role that owns the tables. Only the migration job (python -m
#                            app.migrate: migrations, partition maintenance, seed) and the tenant backfill. Created on
#                            first use; a runtime process (API, worker, maintenance job) never creates it (MS-D131).
#   engine                   APP_DATABASE_URL (API, CLI): a login that is ms_app or a member of it.
#   worker_engine            WORKER_DATABASE_URL (worker): a login that is ms_worker or a member of it.
#   get_maintenance_engine() MAINTENANCE_DATABASE_URL (python -m app.maintenance): a login in ms_maintenance.
# Each runtime connection runs SET ROLE ms_app / ms_worker / ms_maintenance when its login may, so it has exactly
# that role's privileges. Production-like environments refuse to start a runtime process that holds the migrator's
# credentials or has no runtime login of its own (app.core.config), and check the login against the database at
# start (app.db.runtime_roles.start_runtime). In development a missing runtime URL falls back to DATABASE_URL with
# SET ROLE (row-level security still applies; the start logs a warning).

from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.tenancy import ROLE_APP, ROLE_MAINTENANCE, ROLE_WORKER, install_tenant_guc

settings = get_settings()

engine = create_engine(
    settings.app_database_url or settings.database_url,
    pool_pre_ping=True,
    pool_size=20,
    max_overflow=40,
    pool_recycle=1800,
)
worker_engine = create_engine(
    settings.worker_database_url or settings.database_url, pool_pre_ping=True, pool_size=5, max_overflow=5
)

# True when session_user may SET ROLE to the runtime role: a superuser (development only, refused in production
# by app.db.runtime_roles), or a member of the role.
_SET_ROLE_CHECK = """
SELECT r.rolsuper OR pg_catalog.pg_has_role(session_user, target.oid, 'MEMBER')
FROM pg_catalog.pg_roles r JOIN pg_catalog.pg_roles target ON target.rolname = %(role)s
WHERE r.rolname = session_user
"""


def adopt_runtime_role(dbapi_connection, role: str) -> None:
    """SET ROLE role on a new connection when the login may; otherwise the login keeps its own role (the start
    is refused in production, see app.db.runtime_roles)."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute(_SET_ROLE_CHECK, {"role": role})
        row = cursor.fetchone()
        if row and row[0]:
            cursor.execute(f'SET ROLE "{role}"')
        dbapi_connection.commit()
    except Exception:  # noqa: BLE001 - e.g. a PostgreSQL 16 membership without the SET option
        dbapi_connection.rollback()
    finally:
        cursor.close()


@event.listens_for(engine, "connect")
def _app_connect(dbapi_connection, _record) -> None:
    adopt_runtime_role(dbapi_connection, ROLE_APP)


@event.listens_for(worker_engine, "connect")
def _worker_connect(dbapi_connection, _record) -> None:
    adopt_runtime_role(dbapi_connection, ROLE_WORKER)


install_tenant_guc(engine, default_to_deployment=True)
install_tenant_guc(worker_engine, default_to_deployment=False)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
WorkerSessionLocal = sessionmaker(bind=worker_engine, autoflush=False, autocommit=False, expire_on_commit=False)


class MigratorInRuntimeProcessError(RuntimeError):
    """A runtime process (API, worker, maintenance job) asked for the migrator's connection (MS-D131)."""


_lazy_engines: dict[str, object] = {}


def get_migrator_engine():
    """The migrator's engine (DATABASE_URL), for the migration job and the tenant backfill only."""
    from app.core.config import is_runtime_process, process_kind

    if is_runtime_process():
        raise MigratorInRuntimeProcessError(
            f"the {process_kind()} process never connects as the migrator (SAI P6.10); run python -m app.migrate"
        )
    if "migrator" not in _lazy_engines:
        migrator = create_engine(
            settings.database_url, pool_pre_ping=True, pool_size=5, max_overflow=10, pool_recycle=1800
        )
        install_tenant_guc(migrator, default_to_deployment=True)
        _lazy_engines["migrator"] = migrator
    return _lazy_engines["migrator"]


def migrator_session() -> Session:
    return Session(bind=get_migrator_engine(), autoflush=False, autocommit=False, expire_on_commit=False)


def get_maintenance_engine():
    """The partition maintenance job's engine (MAINTENANCE_DATABASE_URL, SET ROLE ms_maintenance). Its functions
    need no tenant, so no app.tenant_id is set."""
    if "maintenance" not in _lazy_engines:
        maintenance = create_engine(
            settings.maintenance_database_url or settings.database_url, pool_pre_ping=True, pool_size=1,
            max_overflow=0,
        )

        @event.listens_for(maintenance, "connect")
        def _maintenance_connect(dbapi_connection, _record) -> None:
            adopt_runtime_role(dbapi_connection, ROLE_MAINTENANCE)

        _lazy_engines["maintenance"] = maintenance
    return _lazy_engines["maintenance"]


def get_db_session() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
