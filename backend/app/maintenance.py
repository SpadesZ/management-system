# File Path: backend/app/maintenance.py
# Timestamp: 2026-12-23T14:00:00+08:00
# Version: v0.2
#
# The partition maintenance job (M1 follow-up, MS-D131; SAI-MS v1.2.0-rc.3 appendix P P6.10, role ms_maintenance:
# "creating and dropping partitions, purging by retention" through whitelisted SECURITY DEFINER functions only).
#
#   python -m app.maintenance
#
# Creates the usage_events partitions of this month and the next three, and drops those older than the retention
# (12 months, appendix P P7.2; the database refuses less). Until MS-D131 the API and the worker did this at every
# start as the table owner; they no longer connect as the owner, so this job runs on a schedule (at least monthly,
# for example daily from cron or a systemd timer) with MAINTENANCE_DATABASE_URL, a login that is a member of
# ms_maintenance only. The migration job (python -m app.migrate) does the same at each release.
# Outside development it refuses to start with the migrator's credentials (DATABASE_URL, POSTGRES_PASSWORD), without
# MAINTENANCE_DATABASE_URL, with a login that could leave its role, or when the schema is not at this release's
# revision.
# M1 audit AA F3 (MS-D151): afterwards it runs resource_registry_verify() (revision eb2e5c8d3a12): every registry
# entry's definition_hash recomputed, the approval rules, the six initial resource kinds as seeded. The registry's
# "never changes, never removed" rules are a trigger that a superuser (session_replication_role = replica) or the
# table owner (DISABLE TRIGGER) can switch off; this reports such a change, it cannot prevent it.
#
# Exit codes: 0 done; 1 refused, or the registry check found a problem (printed as JSON on standard error).

from app.core.config import load_settings_or_exit

load_settings_or_exit(process="maintenance")

import json  # noqa: E402
import sys  # noqa: E402

from sqlalchemy import text  # noqa: E402

from app.db.init_db import PARTITION_MONTHS_AHEAD, USAGE_EVENTS_RETENTION_MONTHS  # noqa: E402
from app.db.partitions import drop_expired_usage_partitions, ensure_usage_event_partitions  # noqa: E402
from app.db.runtime_roles import start_runtime  # noqa: E402
from app.db.seed import AccountSafetyError  # noqa: E402
from app.db.session import get_maintenance_engine  # noqa: E402


def main() -> int:
    try:
        start_runtime("maintenance")
    except AccountSafetyError as exc:
        print(str(exc), file=sys.stderr, flush=True)
        return 1
    engine = get_maintenance_engine()
    ensure_usage_event_partitions(engine=engine, future_months=PARTITION_MONTHS_AHEAD)
    drop_expired_usage_partitions(engine=engine, retention_months=USAGE_EVENTS_RETENTION_MONTHS)
    print("partition maintenance done", flush=True)
    return verify_registry(engine)


def verify_registry(engine, *, out=sys.stdout, err=sys.stderr) -> int:
    with engine.connect() as connection:
        result = connection.execute(text("SELECT public.resource_registry_verify()")).scalar_one()
        connection.rollback()
    if result.get("ok") is not True:
        print("registry check failed: " + json.dumps(result, sort_keys=True), file=err, flush=True)
        return 1
    print(f"registry check passed ({result['entries']} entries)", file=out, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
