# File Path: backend/app/db/init_db.py
# Timestamp: 2026-12-20T18:00:00+08:00
# Version: v0.6

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from app.core.config import get_settings
from app.db.partitions import drop_expired_usage_partitions, ensure_usage_event_partitions
from app.db.seed import AccountSafetyError, seed_base_data
# M1 S4: migrations, partition maintenance and the seed run as the migrator (DATABASE_URL, the table owner); the
# runtime connections of the API and the worker are checked afterwards (app/db/runtime_roles.py).
from app.db.session import MigratorSessionLocal as SessionLocal, migrator_engine as engine
from app.db.runtime_roles import verify_runtime_connection, verify_single_tenant


_MIGRATION_LOCK_KEY = 91526001
# Raised by the migration guards (alembic/env.py, revision 6f1d3b8a2c57) with RAISE EXCEPTION; its message starts with
# this text. Revision 5b7e2c9d4a13 raises a Python exception of this class name instead.
_REFUSAL_PREFIX = "Refusing to migrate:"
_REFUSAL_CLASS_NAMES = frozenset({"UnregisteredRoleValuesError"})


class LegacySchemaError(AccountSafetyError):
    """A database with application tables but no alembic_version could not be brought to head (round 3, P8-6)."""


class MigrationStateError(AccountSafetyError):
    """alembic_version and the schema do not agree, or the upgrade failed (round 4, Q9-4): the start is refused with a
    message instead of a traceback and exit code 3."""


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
# (revision, kind, table, name): kind "table" (table exists), "column" (table.name exists), "function" (M1: a function
# named name in schema public, looked up once table exists), "constraint" (optional
# marker: used to place the schema but not required when a later marker is present).
LEGACY_SCHEMA_MARKERS = (
    # M1 S3/S4 (SAI P6.10): "function" = a function of that name in schema public (checked once table exists)
    ("e5e8a1b6f345", "function", "tenants", "maint_create_partition"),
    ("e4d7f0a5e234", "constraint", "users", "uq_users_tenant_id_id"),
    ("e3c6e9f4d123", "function", "tenants", "tenant_migration_verify"),
    ("e2b5d8e3c012", "column", "users", "tenant_id"),
    ("e1a4c7d2b901", "table", "tenants", None),
    ("b5e7d2c4a961", "column", "users", "admin_rule_attestation"),
    ("8c3f5a1e9d27", "column", "users", "credential_env"),
    ("7a4c9e2d1b68", "column", "users", "credential_version"),
    ("6f1d3b8a2c57", "constraint", "users", "ck_users_role_registered"),
    ("d8f1a37c4b2e", "table", "usage_event_request_keys", None),
    ("81d9497289c9", "table", "ai_account_history", None),
    ("284216425e18", "table", "users", None),
)


def _marker_label(kind: str, table: str, name: str | None, revision: str) -> str:
    if kind == "function":
        return f"function {name} (revision {revision})"
    return f"{kind} {table}{'.' + name if kind == 'column' else ''} (revision {revision})"


def _marker_present(connection, inspector, kind: str, table: str, name: str | None) -> bool:
    if not inspector.has_table(table):
        return False
    if kind == "table":
        return True
    if kind == "column":
        return any(column["name"] == name for column in inspector.get_columns(table))
    if kind == "function":
        return connection.execute(
            text(
                "SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'public' AND p.proname = :name"
            ),
            {"name": name},
        ).first() is not None
    return connection.execute(
        text("SELECT 1 FROM pg_constraint WHERE conname = :name AND conrelid = to_regclass(:table)"),
        {"name": name, "table": table},
    ).first() is not None


# Round 4 (Q9-4): the messages no longer suggest 'alembic stamp': stamping a revision the schema does not have is how
# a database gets into the states below (stamped at head without the head's columns).
_RESTORE_ADVICE = (
    "Restore the database from a backup taken before the change, or have the database owner repair it; do not change "
    "alembic_version by hand, because a revision recorded there that the schema does not have skips migrations."
)


def _revision_order(cfg: Config) -> list[str]:
    """Every revision of the migration scripts, newest first (one branch)."""
    from alembic.script import ScriptDirectory

    return [script.revision for script in ScriptDirectory.from_config(cfg).walk_revisions("base", "heads")]


def check_version_table(connection, inspector, cfg: Config) -> str | None:
    """Round 4 (Q9-4): what alembic_version says must agree with the schema before anything is upgraded. Returns
    None when the database has no stamped revision (an empty alembic_version is treated like a missing one), else the
    stamped revision. Refused (MigrationStateError, no traceback): more than one row, a revision the scripts do not
    know, a schema without what the stamped revision added, or with what a later revision adds."""
    rows = [row[0] for row in connection.execute(text("SELECT version_num FROM alembic_version")).all()]
    if not rows:
        return None
    order = _revision_order(cfg)
    if len(rows) > 1:
        raise MigrationStateError(
            "Refusing to start: alembic_version has more than one row (" + ", ".join(sorted(rows)) + "); this "
            "application has one migration branch. " + _RESTORE_ADVICE
        )
    stamped = rows[0]
    if stamped not in order:
        raise MigrationStateError(
            f"Refusing to start: alembic_version names revision {stamped!r}, which this application's migrations do "
            "not contain (a newer release, or an edited version table). Start the release that wrote it, or "
            + _RESTORE_ADVICE
        )
    position = order.index(stamped)
    newer = set(order[:position])
    missing: list[str] = []
    ahead: list[str] = []
    for revision, kind, table, name in LEGACY_SCHEMA_MARKERS:
        if kind == "constraint" or revision not in order:
            continue
        present = _marker_present(connection, inspector, kind, table, name)
        label = _marker_label(kind, table, name, revision)
        if revision in newer and present:
            ahead.append(label)
        elif revision not in newer and not present:
            missing.append(label)
    if missing or ahead:
        details = []
        if missing:
            details.append("it lacks " + ", ".join(missing))
        if ahead:
            details.append("it already has " + ", ".join(ahead) + ", which later revisions add")
        raise MigrationStateError(
            f"Refusing to start: alembic_version says revision {stamped}, but the schema does not match it: "
            + "; ".join(details) + ". No revision is guessed. " + _RESTORE_ADVICE
        )
    return stamped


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
        _marker_label(kind, table, name, marker_revision)
        for marker_revision, kind, table, name in LEGACY_SCHEMA_MARKERS[position + 1 :]
        if kind != "constraint" and not _marker_present(connection, inspector, kind, table, name)
    ]
    if missing:
        raise LegacySchemaError(
            "Refusing to start: the database has no alembic_version table and its schema is inconsistent: it has what "
            f"revision {revision} adds but lacks " + ", ".join(missing) + ". No revision is guessed. " + _RESTORE_ADVICE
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

            if has_version_table and check_version_table(connection, inspector, cfg) is not None:
                _upgrade(cfg)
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
                        + _RESTORE_ADVICE
                    ) from None
                return

            _upgrade(cfg)
        finally:
            cfg.attributes.pop("connection", None)


def _upgrade(cfg: Config) -> None:
    """alembic upgrade head; a failure that is not a deliberate refusal becomes MigrationStateError (round 4, Q9-4:
    it ended the start with a traceback and exit code 3). The transaction is rolled back, so nothing was changed."""
    try:
        command.upgrade(cfg, "head")
    except Exception as exc:  # noqa: BLE001 - a deliberate refusal keeps its own message
        if _migration_refusal(exc) is not None:
            raise
        raise MigrationStateError(
            f"Refusing to start: upgrading the database to the current revision failed ({type(exc).__name__}). "
            "Nothing was changed. " + _RESTORE_ADVICE
        ) from None


def _seed() -> None:
    session = SessionLocal()
    try:
        seed_base_data(session)
    except SQLAlchemyError:
        session.rollback()
        raise
    finally:
        session.close()


def _check_tenants() -> None:
    """M1 S4, SAI 20.2 SI-3: one tenant, the deployment tenant, until MS-BE-031 passes. Runs right after the
    migrations, before partition maintenance and the seed write anything as that tenant."""
    with engine.connect() as connection:
        verify_single_tenant(connection)


def _check_runtime(runtime: str) -> None:
    """M1 S4 (P6.10): the runtime database connection of this process runs as its role and cannot leave
    row-level security."""
    verify_runtime_connection(runtime)


def init_db(runtime: str = "api") -> None:
    """Migrate, maintain partitions, seed and check the runtime connection, one process at a time (MS-D34).

    runtime: "api" (the API and the CLI) or "worker": whose runtime database connection is checked (M1 S4).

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
            _check_tenants()
            ensure_usage_event_partitions(engine=engine, future_months=3)
            drop_expired_usage_partitions(engine=engine, retention_months=12)
            _seed()
            _check_runtime(runtime)
        finally:
            lock_connection.execute(text("SELECT pg_advisory_unlock(:lock_key)"), {"lock_key": _MIGRATION_LOCK_KEY})
