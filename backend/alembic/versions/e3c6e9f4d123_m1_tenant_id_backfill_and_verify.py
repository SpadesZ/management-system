# File Path: backend/alembic/versions/e3c6e9f4d123_m1_tenant_id_backfill_and_verify.py
# Timestamp: 2026-12-20T18:00:00+08:00
# Version: v0.1

"""M1 S3: backfill tenant_id into the default tenant and verify against the snapshot (P6.10 steps 4 and 5)

SAI-MS v1.2.0-rc.3 appendix P section P6.10 (MS-BE-010, MS-BE-020).

Step 4: public.tenant_backfill_batch(table, batch_size) (created by revision e2b5d8e3c012) sets tenant_id of one batch of old rows to the default tenant
and records its progress in tenant_backfill_progress (the last primary key for tables keyed by an integer id; the
other tables are small and are batched by "tenant_id IS NULL"). Every leaf table is a target, so the partitioned
usage_events is filled partition by partition. It can stop at any batch and continue: on a large database the
operator runs it batch by batch with a commit after each (python -m app.db.tenant_backfill), and this migration
then finds nothing left; otherwise this migration runs all batches (10,000 rows each) in its own transaction.
Step 5: public.tenant_migration_verify() computes the snapshot of revision e1a4c7d2b901 again and must be equal (rows per tenant table, cost_ledger
totals per currency exactly, usage_events rows per month), and no tenant table may keep a row without tenant_id.
Any difference stops the migration ("Refusing to migrate"), so nothing of steps 4 to 7 is committed.

Revision ID: e3c6e9f4d123
Revises: e2b5d8e3c012
Create Date: 2026-12-20 18:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

revision: str = "e3c6e9f4d123"
down_revision: Union[str, None] = "e2b5d8e3c012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEFAULT_TENANT_ID = "6d5f1c0e-3a1b-4c8e-9f00-000000000001"
BATCH_SIZE = 10000
PLATFORM_TABLES_SQL = (
    "ARRAY['alembic_version', 'tenants', 'platform_audit_logs', 'tenant_migration_snapshots', "
    "'tenant_backfill_progress']"
)

# Every leaf table that has tenant_id (partitions of usage_events one by one).
BACKFILL_TARGETS = f"""
    SELECT c.relname FROM pg_class c JOIN pg_namespace ns ON ns.oid = c.relnamespace
    WHERE ns.nspname = 'public' AND c.relkind = 'r' AND c.relname <> ALL ({PLATFORM_TABLES_SQL})
      AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'tenant_id'
                                               AND NOT a.attisdropped)
    ORDER BY c.relname
"""

VERIFY_FUNCTION = f"""
CREATE FUNCTION public.tenant_migration_verify() RETURNS jsonb
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $fn$
DECLARE
    t record;
    n bigint;
    before jsonb;
    before_sha text;
    after jsonb;
    nulls text := '';
BEGIN
    SELECT snapshot, sha256 INTO before, before_sha FROM public.tenant_migration_snapshots
     WHERE revision = 'e1a4c7d2b901' ORDER BY id DESC LIMIT 1;
    IF before IS NULL THEN
        RAISE EXCEPTION 'Refusing to migrate: the pre-migration snapshot of revision e1a4c7d2b901 is missing '
            '(SAI P6.10 step 0). Nothing was changed.';
    END IF;
    IF encode(sha256(convert_to(before::text, 'UTF8')), 'hex') <> before_sha THEN
        RAISE EXCEPTION 'Refusing to migrate: the pre-migration snapshot does not match its SHA-256 (changed after it '
            'was taken). Nothing was changed.';
    END IF;
    FOR t IN {BACKFILL_TARGETS} LOOP
        EXECUTE format('SELECT count(*) FROM public.%I WHERE tenant_id IS NULL', t.relname) INTO n;
        IF n > 0 THEN
            nulls := nulls || format(' %s (%s rows)', t.relname, n);
        END IF;
    END LOOP;
    IF nulls <> '' THEN
        RAISE EXCEPTION 'Refusing to migrate: rows without tenant_id remain after the backfill:%. Nothing was '
            'changed.', nulls;
    END IF;
    after := public.tenant_migration_snapshot();
    IF after IS DISTINCT FROM before THEN
        RAISE EXCEPTION 'Refusing to migrate: the data differs from the pre-migration snapshot (SAI P6.10 step 5). '
            'Before: %. After: %. Nothing was changed; restore from the step 0 backup if data was lost.',
            before, after;
    END IF;
    RETURN after;
END
$fn$;
REVOKE ALL ON FUNCTION public.tenant_migration_verify() FROM PUBLIC;
"""
RECORD_VERIFICATION = """
INSERT INTO public.tenant_migration_snapshots (revision, snapshot, sha256)
SELECT 'e3c6e9f4d123', s, encode(sha256(convert_to(s::text, 'UTF8')), 'hex')
FROM (SELECT public.tenant_migration_verify() AS s) x
"""


def upgrade() -> None:
    op.execute(
        f"""
        DO $$
        DECLARE t record; n bigint;
        BEGIN
            FOR t IN {BACKFILL_TARGETS} LOOP
                LOOP
                    n := public.tenant_backfill_batch(t.relname, {BATCH_SIZE});
                    EXIT WHEN n < 0;
                END LOOP;
            END LOOP;
        END $$
        """
    )
    op.execute(VERIFY_FUNCTION)
    op.execute(RECORD_VERIFICATION)


def downgrade() -> None:
    # Step 4 is idempotent: the rows keep their tenant_id (the column itself goes with the downgrade of step 2).
    op.execute(
        "DELETE FROM tenant_migration_snapshots WHERE revision = 'e3c6e9f4d123'; "
        "DELETE FROM tenant_backfill_progress; "
        "DROP FUNCTION public.tenant_migration_verify()"
    )
