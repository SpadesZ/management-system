# File Path: backend/app/db/session.py
# Timestamp: 2026-12-20T18:00:00+08:00
# Version: v0.2
#
# M1 S3/S4 (SAI-MS v1.2.0-rc.3 P6.10, MS-BE-010): three engines.
#   migrator_engine  DATABASE_URL: the role that owns the tables. Migrations, partition maintenance and the seed
#                    (init_db) only.
#   engine           APP_DATABASE_URL (API, CLI): a login that is ms_app or a member of it.
#   worker_engine    WORKER_DATABASE_URL (worker): a login that is ms_worker or a member of it.
# Each runtime connection runs SET ROLE ms_app / ms_worker when its login may, so it has exactly that role's
# privileges. Production-like environments refuse to start unless the runtime login is a separate,
# non-superuser, non-BYPASSRLS login that owns nothing (app.db.runtime_roles, called by init_db). In development
# a missing APP_DATABASE_URL / WORKER_DATABASE_URL falls back to DATABASE_URL with SET ROLE (row-level security
# still applies; the start logs a warning).

from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.tenancy import ROLE_APP, ROLE_WORKER, install_tenant_guc

settings = get_settings()

migrator_engine = create_engine(
    settings.database_url, pool_pre_ping=True, pool_size=5, max_overflow=10, pool_recycle=1800
)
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


install_tenant_guc(migrator_engine, default_to_deployment=True)
install_tenant_guc(engine, default_to_deployment=True)
install_tenant_guc(worker_engine, default_to_deployment=False)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
WorkerSessionLocal = sessionmaker(bind=worker_engine, autoflush=False, autocommit=False, expire_on_commit=False)
MigratorSessionLocal = sessionmaker(bind=migrator_engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db_session() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
