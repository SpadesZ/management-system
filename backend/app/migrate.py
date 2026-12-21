# File Path: backend/app/migrate.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.1
#
# The migration job (M1 follow-up, MS-D131, auditor W M-2; SAI-MS v1.2.0-rc.3 appendix P P6.10: "ms_migrator:
# only in the migration job (Alembic); it does not connect outside migrations").
#
#   python -m app.migrate
#
# Runs once per release, before the API, the worker and the maintenance job start, with DATABASE_URL (the migrator,
# the login that owns the tables): Alembic upgrade to head (or the legacy-schema path), the single-tenant check (SAI
# 20.2 SI-3), usage_events partition maintenance and the seed, under one advisory lock (a second job started at the
# same time waits). The API and the worker never migrate and, outside development, refuse to start when they are
# given DATABASE_URL or POSTGRES_PASSWORD; they refuse too when the schema is not at their release's revision.
# Docker Compose runs this as the one-shot service "migrate" (docker-compose.yml).
#
# Exit codes: 0 done; 1 refused (unsafe settings, a migration that refuses to change the data, a schema that does
# not match its alembic_version, a second tenant); anything else is an unexpected error with its traceback.

from app.core.config import PROCESS_MIGRATOR, load_settings_or_exit

load_settings_or_exit(process=PROCESS_MIGRATOR)

import sys  # noqa: E402

from app.db.init_db import code_head_revision, run_migration_job  # noqa: E402
from app.db.seed import AccountSafetyError  # noqa: E402


def main() -> int:
    try:
        run_migration_job()
    except AccountSafetyError as exc:
        print(str(exc), file=sys.stderr, flush=True)
        return 1
    print(f"migration job done: schema at revision {code_head_revision()}, partitions maintained, seed applied",
          flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
