# File Path: backend/app/db/partitions.py
# Timestamp: 2026-12-20T18:00:00+08:00
# Version: v0.2
#
# M1 S4 (SAI-MS v1.2.0-rc.3 P6.10, ms_maintenance): partitions are created and dropped only by the whitelisted
# SECURITY DEFINER functions maint_create_partition and maint_drop_expired_partitions (migration e5e8a1b6f345).
# Each call writes one platform audit row with its parameters and the number of affected partitions, and a new
# partition gets row-level security and no direct privilege for any application role (access only through the
# parent table and its policy).

from datetime import UTC, datetime

from dateutil.relativedelta import relativedelta
from sqlalchemy import text
from sqlalchemy.engine import Engine


def _month_start(dt: datetime) -> datetime:
    return datetime(dt.year, dt.month, 1, tzinfo=UTC)


def ensure_usage_event_partitions(engine: Engine, future_months: int = 3) -> None:
    now = _month_start(datetime.now(UTC))
    months = [now + relativedelta(months=offset) for offset in range(0, future_months + 1)]

    with engine.begin() as conn:
        for month_start in months:
            conn.execute(text("SELECT public.maint_create_partition(:month)"), {"month": month_start.date()})


def drop_expired_usage_partitions(engine: Engine, retention_months: int = 12) -> None:
    with engine.begin() as conn:
        conn.execute(text("SELECT public.maint_drop_expired_partitions(:months)"), {"months": retention_months})
