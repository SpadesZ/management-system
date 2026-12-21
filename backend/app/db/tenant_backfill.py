# File Path: backend/app/db/tenant_backfill.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.2
#
# M1 S3, SAI-MS v1.2.0-rc.3 P6.10 step 4 for large databases: run the tenant_id backfill batch by batch, one commit
# per batch, before the migration of step 4/5 (revision e3c6e9f4d123), which then finds nothing left. It can stop
# at any point (Ctrl-C, --max-batches) and continue where it stopped: the progress (last primary key per table) is
# kept in tenant_backfill_progress. Runs as the migrator (DATABASE_URL), at revision e2b5d8e3c012.
#
#   python -m app.db.tenant_backfill [--batch-size 10000] [--max-batches N]

from __future__ import annotations

import argparse
import sys

from sqlalchemy import text

TARGETS_SQL = text(
    """
    SELECT c.relname FROM pg_class c JOIN pg_namespace ns ON ns.oid = c.relnamespace
    WHERE ns.nspname = 'public' AND c.relkind = 'r'
      AND c.relname NOT IN ('alembic_version', 'tenants', 'platform_audit_logs', 'tenant_migration_snapshots',
                            'tenant_backfill_progress')
      AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'tenant_id'
                                               AND NOT a.attisdropped)
    ORDER BY c.relname
    """
)


def run_backfill(engine, *, batch_size: int = 10000, max_batches: int | None = None, out=sys.stdout) -> bool:
    """Returns True when every table is done, False when it stopped after max_batches."""
    with engine.connect() as conn:
        targets = list(conn.execute(TARGETS_SQL).scalars())
        conn.rollback()
    batches = 0
    for table in targets:
        while True:
            if max_batches is not None and batches >= max_batches:
                print(f"stopped after {batches} batches; run again to continue", file=out)
                return False
            with engine.begin() as conn:
                updated = conn.execute(
                    text("SELECT public.tenant_backfill_batch(:table, :batch)"), {"table": table, "batch": batch_size}
                ).scalar_one()
            batches += 1
            if updated < 0:
                break
            print(f"{table}: {updated} rows", file=out)
    print(f"backfill complete ({batches} batches)", file=out)
    return True


def main(argv: list[str] | None = None) -> int:
    from app.core.config import load_settings_or_exit

    load_settings_or_exit()
    from app.db.session import get_migrator_engine

    parser = argparse.ArgumentParser(prog="python -m app.db.tenant_backfill")
    parser.add_argument("--batch-size", type=int, default=10000)
    parser.add_argument("--max-batches", type=int, default=None)
    args = parser.parse_args(argv)
    done = run_backfill(get_migrator_engine(), batch_size=args.batch_size, max_batches=args.max_batches)
    return 0 if done else 3


if __name__ == "__main__":
    raise SystemExit(main())
