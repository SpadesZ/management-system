# File Path: backend/app/db/init_db.py
# Timestamp: 2026-12-16T20:00:00+08:00
# Version: v0.4

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from app.core.config import get_settings
from app.db.partitions import drop_expired_usage_partitions, ensure_usage_event_partitions
from app.db.seed import AccountSafetyError, seed_base_data
from app.db.session import SessionLocal, engine


_MIGRATION_LOCK_KEY = 91526001
# Raised by the migration guards (alembic/env.py, revision 6f1d3b8a2c57) with RAISE EXCEPTION; its message starts with
# this text. Revision 5b7e2c9d4a13 raises a Python exception of this class name instead.
_REFUSAL_PREFIX = "Refusing to migrate:"
_REFUSAL_CLASS_NAMES = frozenset({"UnregisteredRoleValuesError"})


class MigrationRefusedError(AccountSafetyError):
    """A migration refused to change the data (for example users.role values that are not registered role codes).
    The API and the worker print the message and exit with code 1, like any other unsafe start (round 2, N7-4: the
    refusal used to end in a silent exit code 3)."""


def _migration_refusal(exc: BaseException) -> str | None:
    """The refusal message when exc is a deliberate refusal by a migration, else None."""
    if type(exc).__name__ in _REFUSAL_CLASS_NAMES:
        return str(exc)
    if isinstance(exc, DBAPIError) and getattr(exc.orig, "pgcode", None) == "P0001":
        message = str(getattr(exc.orig, "diag", None) and exc.orig.diag.message_primary or exc.orig)
        if message.startswith(_REFUSAL_PREFIX):
            return message
    return None


def _build_alembic_config() -> Config:
    backend_root = Path(__file__).resolve().parents[2]
    cfg = Config(str(backend_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_root / "alembic"))
    # Alembic's Config is a ConfigParser, where "%" starts an interpolation. A strong password with characters
    # such as "@", "/" or "%" is percent-encoded in DATABASE_URL ("%40"), which made init_db() fail and print
    # the whole URL, password included, in the traceback (MS-D48). "%%" is ConfigParser's literal "%".
    cfg.set_main_option("sqlalchemy.url", get_settings().database_url.replace("%", "%%"))
    return cfg


def _run_migrations() -> None:
    """Upgrade (or stamp a legacy schema) in one transaction that is committed before returning."""
    cfg = _build_alembic_config()

    with engine.begin() as connection:
        cfg.attributes["connection"] = connection
        try:
            inspector = inspect(connection)
            has_version_table = inspector.has_table("alembic_version")
            has_legacy_schema = any(
                inspector.has_table(table_name)
                for table_name in ("users", "departments", "providers", "models")
            )

            if has_version_table:
                command.upgrade(cfg, "head")
                return

            if has_legacy_schema:
                command.stamp(cfg, "head")
                return

            command.upgrade(cfg, "head")
        finally:
            cfg.attributes.pop("connection", None)


def _seed() -> None:
    session = SessionLocal()
    try:
        seed_base_data(session)
    except SQLAlchemyError:
        session.rollback()
        raise
    finally:
        session.close()


def init_db() -> None:
    """Migrate, maintain partitions and seed, one process at a time (MS-D34).

    The API and the worker both call this at startup. The advisory lock is held on its own autocommit
    connection for the whole sequence, so a second process waits until the first has committed the schema
    and the seed data instead of inserting the same seed rows concurrently (unique violation, exit 3).
    """
    with engine.connect() as lock_connection:
        lock_connection.execution_options(isolation_level="AUTOCOMMIT")
        lock_connection.execute(text("SELECT pg_advisory_lock(:lock_key)"), {"lock_key": _MIGRATION_LOCK_KEY})
        try:
            try:
                _run_migrations()
            except Exception as exc:  # noqa: BLE001 - only a deliberate refusal is turned into a clean exit
                message = _migration_refusal(exc)
                if message is None:
                    raise
                raise MigrationRefusedError(message) from None
            ensure_usage_event_partitions(engine=engine, future_months=3)
            drop_expired_usage_partitions(engine=engine, retention_months=12)
            _seed()
        finally:
            lock_connection.execute(text("SELECT pg_advisory_unlock(:lock_key)"), {"lock_key": _MIGRATION_LOCK_KEY})
