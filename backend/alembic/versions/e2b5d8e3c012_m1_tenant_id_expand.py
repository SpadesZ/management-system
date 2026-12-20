# File Path: backend/alembic/versions/e2b5d8e3c012_m1_tenant_id_expand.py
# Timestamp: 2026-12-20T18:00:00+08:00
# Version: v0.1

"""M1 S3: tenant_id on every tenant table (P6.10 step 2, expand)

SAI-MS v1.2.0-rc.3 appendix P section P6.10 step 2 (MS-BE-010, MS-BE-020 expand/contract). Every table of schema
public except the platform tables (tenants, platform_audit_logs, tenant_migration_snapshots, tenant_backfill_progress,
alembic_version) gets a nullable tenant_id referencing tenants(id). Existing rows keep NULL (they are filled in
batches by step 4, revision e3c6e9f4d123); the column default is the default tenant, set after the column is added,
so every new write has a tenant at once. An index (tenant_id, primary key columns) is added to each table.
It also creates public.tenant_backfill_batch(table, batch_size), the batch step of step 4, so the operator can run
step 4 batch by batch, committing each (python -m app.db.tenant_backfill), before revision e3c6e9f4d123 runs.

Deviation, recorded in docs/M1_Plan.md: the spec says CREATE INDEX CONCURRENTLY. init_db runs every pending revision
in one transaction under the start-up lock (MS-D34), where CONCURRENTLY is not possible, so the index is built in
the migration's transaction. On a large production table the operator builds the same index CONCURRENTLY before the
upgrade (the name is fixed: ix_<table>_tenant_id); the migration then keeps it (IF NOT EXISTS).

Revision ID: e2b5d8e3c012
Revises: e1a4c7d2b901
Create Date: 2026-12-20 18:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

revision: str = "e2b5d8e3c012"
down_revision: Union[str, None] = "e1a4c7d2b901"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEFAULT_TENANT_ID = "6d5f1c0e-3a1b-4c8e-9f00-000000000001"
PLATFORM_TABLES_SQL = (
    "ARRAY['alembic_version', 'tenants', 'platform_audit_logs', 'tenant_migration_snapshots', "
    "'tenant_backfill_progress']"
)

# The tenant tables: base and partitioned tables of schema public that are not partitions or platform tables.
BATCH_SIZE = 10000

BACKFILL_FUNCTION = f"""
CREATE OR REPLACE FUNCTION public.tenant_backfill_batch(p_table text, p_batch integer DEFAULT {BATCH_SIZE})
RETURNS bigint
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $fn$
DECLARE
    rel oid;
    by_id boolean;
    last_key text;
    done boolean;
    max_id bigint;
    n bigint;
BEGIN
    SELECT c.oid INTO rel FROM pg_class c JOIN pg_namespace ns ON ns.oid = c.relnamespace
     WHERE ns.nspname = 'public' AND c.relname = p_table AND c.relkind = 'r'
       AND c.relname <> ALL ({PLATFORM_TABLES_SQL});
    IF rel IS NULL OR NOT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = rel AND attname = 'tenant_id'
                                                                AND NOT attisdropped) THEN
        RAISE EXCEPTION 'tenant_backfill_batch: % is not a tenant table', p_table;
    END IF;
    IF p_batch < 1 THEN
        RAISE EXCEPTION 'tenant_backfill_batch: batch size must be positive';
    END IF;
    SELECT p.last_key, p.finished INTO last_key, done FROM public.tenant_backfill_progress p
     WHERE p.table_name = p_table;
    IF done THEN
        RETURN -1;
    END IF;
    by_id := EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = rel AND attname = 'id' AND NOT attisdropped
                                                   AND atttypid IN ('int2'::regtype, 'int4'::regtype, 'int8'::regtype));
    IF by_id THEN
        -- one primary-key range: the next p_batch ids after the last one done
        EXECUTE format(
            'WITH ids AS (SELECT id FROM public.%I WHERE id > $1 ORDER BY id LIMIT $2), '
            'upd AS (UPDATE public.%I t SET tenant_id = %L::uuid FROM ids WHERE t.id = ids.id '
            'AND t.tenant_id IS NULL RETURNING 1) '
            'SELECT (SELECT max(id) FROM ids), (SELECT count(*) FROM upd)', p_table, p_table, '{DEFAULT_TENANT_ID}')
          INTO max_id, n USING coalesce(last_key::bigint, -9223372036854775808), p_batch;
        INSERT INTO public.tenant_backfill_progress AS p (table_name, last_key, updated_rows, finished, updated_at)
        VALUES (p_table, coalesce(max_id::text, last_key), n, max_id IS NULL, now())
        ON CONFLICT (table_name) DO UPDATE SET last_key = excluded.last_key,
            updated_rows = p.updated_rows + excluded.updated_rows, finished = excluded.finished, updated_at = now();
        RETURN CASE WHEN max_id IS NULL THEN -1 ELSE n END;
    END IF;
    EXECUTE format(
        'UPDATE public.%I SET tenant_id = %L::uuid WHERE ctid = ANY (ARRAY(SELECT ctid FROM public.%I '
        'WHERE tenant_id IS NULL LIMIT $1))', p_table, '{DEFAULT_TENANT_ID}', p_table) USING p_batch;
    GET DIAGNOSTICS n = ROW_COUNT;
    INSERT INTO public.tenant_backfill_progress AS p (table_name, last_key, updated_rows, finished, updated_at)
    VALUES (p_table, NULL, n, n = 0, now())
    ON CONFLICT (table_name) DO UPDATE SET updated_rows = p.updated_rows + excluded.updated_rows,
        finished = excluded.finished, updated_at = now();
    RETURN CASE WHEN n = 0 THEN -1 ELSE n END;
END
$fn$;
REVOKE ALL ON FUNCTION public.tenant_backfill_batch(text, integer) FROM PUBLIC;
"""


TENANT_TABLES_QUERY = f"""
    SELECT c.oid, c.relname FROM pg_class c JOIN pg_namespace ns ON ns.oid = c.relnamespace
    WHERE ns.nspname = 'public' AND c.relkind IN ('r', 'p') AND NOT c.relispartition
      AND c.relname <> ALL ({PLATFORM_TABLES_SQL})
    ORDER BY c.relname
"""


def upgrade() -> None:
    op.execute(BACKFILL_FUNCTION)
    op.execute(
        f"""
        DO $$
        DECLARE t record; pk text; idx text;
        BEGIN
            FOR t IN {TENANT_TABLES_QUERY} LOOP
                EXECUTE format('ALTER TABLE public.%I ADD COLUMN tenant_id uuid', t.relname);
                EXECUTE format('ALTER TABLE public.%I ADD CONSTRAINT %I FOREIGN KEY (tenant_id) REFERENCES '
                               'public.tenants (id)', t.relname, 'fk_' || t.relname || '_tenant_id');
                -- the default is set after the column exists, so existing rows stay NULL until step 4
                EXECUTE format('ALTER TABLE public.%I ALTER COLUMN tenant_id SET DEFAULT %L::uuid', t.relname,
                               '{DEFAULT_TENANT_ID}');
                SELECT string_agg(quote_ident(a.attname), ', ' ORDER BY array_position(i.indkey, a.attnum))
                  INTO pk
                  FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey)
                 WHERE i.indrelid = t.oid AND i.indisprimary;
                idx := 'ix_' || t.relname || '_tenant_id';
                EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON public.%I (tenant_id%s)', idx, t.relname,
                               CASE WHEN pk IS NULL THEN '' ELSE ', ' || pk END);
            END LOOP;
        END $$
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION public.tenant_backfill_batch(text, integer)")
    op.execute(
        f"""
        DO $$
        DECLARE t record;
        BEGIN
            FOR t IN {TENANT_TABLES_QUERY} LOOP
                EXECUTE format('ALTER TABLE public.%I DROP COLUMN IF EXISTS tenant_id', t.relname);
            END LOOP;
        END $$
        """
    )
