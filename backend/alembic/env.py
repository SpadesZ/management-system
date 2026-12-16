# File Path: backend/alembic/env.py
# Timestamp: 2026-12-16T20:00:00+08:00
# Version: v0.4

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config
from sqlalchemy import pool

from app.core.config import load_settings_or_exit
from app.db.base import Base
from app.models import *  # noqa: F403

# Production-like APP_ENV: refuse to migrate with unsafe settings, exactly like the API and the worker,
# even when DATABASE_URL comes straight from the environment. Development only logs a warning.
# The validated Settings object is the single source of the database URL: pydantic-settings reads
# DATABASE_URL without regard to case (and from .env), so a second, case-sensitive os.getenv() lookup could
# pick a different, unvalidated URL (audit D L-1).
_settings = load_settings_or_exit()

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    # disable_existing_loggers=False: the API runs migrations at startup (init_db); the default (True) silenced the
    # uvicorn and application loggers for the rest of the process, so a refused migration showed no reason (N7-4).
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# add your model's MetaData object here
# for 'autogenerate' support
# from myapp import mymodel
# target_metadata = mymodel.Base.metadata
target_metadata = Base.metadata


def _database_url() -> str:
    return _settings.database_url


# Guard that runs before any migration (round 2, M-N5, N7-8). Revision 5b7e2c9d4a13 normalises users.role with
# Python's str.upper(), which also maps non-ASCII letters ("admın" with a dotless i becomes "ADMIN", "ſecurity"
# becomes "SECURITY"), while its offline (--sql) form uses PostgreSQL and fails on the same values. Historical
# revisions are not edited, so this check runs first, online and offline, with the ASCII-only rule of revision
# 6f1d3b8a2c57 and app.core.rbac: while users exists without ck_users_role_registered, every users.role value must
# be a registered role code after trimming ASCII whitespace and upper-casing ASCII letters; otherwise nothing is
# migrated and the user ids are listed. Once the constraint exists the check does nothing.
_ROLE_CODES = ("ADMIN", "AUDITOR", "EMPLOYEE", "FINANCE", "MANAGER", "SECURITY")
_ASCII_SPACE_SQL = "' ' || chr(9) || chr(10) || chr(11) || chr(12) || chr(13)"
_CANONICAL_ROLE_SQL = (
    f"translate(btrim(role, {_ASCII_SPACE_SQL}), 'abcdefghijklmnopqrstuvwxyz', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ')"
)
ROLE_PRECHECK_SQL = f"""
DO $$
DECLARE bad text;
BEGIN
    IF to_regclass('users') IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'ck_users_role_registered' AND conrelid = to_regclass('users')
    ) THEN
        EXECUTE 'SELECT string_agg(id::text, '', '' ORDER BY id) FROM users WHERE {_CANONICAL_ROLE_SQL.replace("'", "''")} '
                'NOT IN ({", ".join("''" + code + "''" for code in _ROLE_CODES)})' INTO bad;
        IF bad IS NOT NULL THEN
            RAISE EXCEPTION 'Refusing to migrate: users.role must be one of {", ".join(_ROLE_CODES)} (ASCII letters; '
                'case and surrounding ASCII spaces are ignored). These user ids have another value: %. Nothing was '
                'changed. Set a registered role for each of them and start again; no role is guessed, because a guess '
                'could give or remove privileges.', bad;
        END IF;
    END IF;
END $$
"""

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = _database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.execute(ROLE_PRECHECK_SQL)
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    connectable = config.attributes.get("connection", None)

    if connectable is None:
        cfg = config.get_section(config.config_ini_section, {})
        cfg["sqlalchemy.url"] = _database_url()
        connectable = engine_from_config(
            cfg,
            prefix="sqlalchemy.",
            poolclass=pool.NullPool,
        )

        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                compare_server_default=True,
            )

            with context.begin_transaction():
                context.execute(ROLE_PRECHECK_SQL)
                context.run_migrations()
        return

    context.configure(
        connection=connectable,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.execute(ROLE_PRECHECK_SQL)
        context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
