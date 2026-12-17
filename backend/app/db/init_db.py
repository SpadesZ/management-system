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


class LegacySchemaError(AccountSafetyError):
    """A database with application tables but no alembic_version could not be brought to head (round 3, P8-6)."""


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


# A database with the application's tables but no alembic_version table ("legacy schema": created outside Alembic, or
# its version table lost) used to be stamped to head. A schema from an earlier revision then lacked the columns of the
# later ones and the start ended in an UndefinedColumn traceback, exit code 3 (round 3, P8-6: a 5b7e2c9d4a13 schema
# without users.credential_version). The revision the schema matches is now found from what each revision added, newest
# first; the database is stamped at that revision and upgraded to head, like any other database. Revisions that only
# change data or add an object that the start also repairs (5b7e2c9d4a13, 6f1d3b8a2c57: the role CHECK constraint;
# 9c2b4d1a7f88: an idempotent sequence default) have no required marker. A schema whose markers contradict each other
# (a later revision's table without an earlier one's) is refused with a message, never guessed.
# (revision, kind, table, name): kind "table" (table exists), "column" (table.name exists), "constraint" (optional
# marker: used to place the schema but not required when a later marker is present).
LEGACY_SCHEMA_MARKERS = (
    ("8c3f5a1e9d27", "column", "users", "credential_env"),
    ("7a4c9e2d1b68", "column", "users", "credential_version"),
    ("6f1d3b8a2c57", "constraint", "users", "ck_users_role_registered"),
    ("d8f1a37c4b2e", "table", "usage_event_request_keys", None),
    ("81d9497289c9", "table", "ai_account_history", None),
    ("284216425e18", "table", "users", None),
)


def _marker_present(connection, inspector, kind: str, table: str, name: str | None) -> bool:
    if not inspector.has_table(table):
        return False
    if kind == "table":
        return True
    if kind == "column":
        return any(column["name"] == name for column in inspector.get_columns(table))
    return connection.execute(
        text("SELECT 1 FROM pg_constraint WHERE conname = :name AND conrelid = to_regclass(:table)"),
        {"name": name, "table": table},
    ).first() is not None


def legacy_schema_revision(connection, inspector) -> str:
    """The revision a schema without alembic_version matches (see LEGACY_SCHEMA_MARKERS)."""
    present = [
        (revision, kind) for revision, kind, table, name in LEGACY_SCHEMA_MARKERS
        if _marker_present(connection, inspector, kind, table, name)
    ]
    if not present:
        raise LegacySchemaError(
            "Refusing to start: the database has application tables but no alembic_version table, and its schema "
            "does not match any migration revision (no users table). Restore the database from a backup or start "
            "with an empty database."
        )
    revision = present[0][0]
    position = [marker[0] for marker in LEGACY_SCHEMA_MARKERS].index(revision)
    missing = [
        f"{kind} {table}{'.' + name if kind == 'column' else ''} (revision {marker_revision})"
        for marker_revision, kind, table, name in LEGACY_SCHEMA_MARKERS[position + 1 :]
        if kind != "constraint" and not _marker_present(connection, inspector, kind, table, name)
    ]
    if missing:
        raise LegacySchemaError(
            "Refusing to start: the database has no alembic_version table and its schema is inconsistent: it has what "
            f"revision {revision} adds but lacks " + ", ".join(missing) + ". No revision is guessed. Restore the "
            "database, or recreate alembic_version with 'alembic stamp <revision>' for the revision the schema really "
            "has, and start again."
        )
    return revision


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
                revision = legacy_schema_revision(connection, inspector)
                command.stamp(cfg, revision)
                try:
                    command.upgrade(cfg, "head")
                except Exception as exc:  # noqa: BLE001 - a deliberate refusal keeps its own message
                    if _migration_refusal(exc) is not None:
                        raise
                    raise LegacySchemaError(
                        "Refusing to start: the database had no alembic_version table; its schema matched revision "
                        f"{revision}, but upgrading from there failed ({type(exc).__name__}). Nothing was changed. "
                        "Restore the database, or recreate alembic_version with 'alembic stamp <revision>' for the "
                        "revision the schema really has, and start again."
                    ) from None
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
