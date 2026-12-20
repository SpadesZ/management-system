# File Path: backend/alembic/versions/e4d7f0a5e234_m1_tenant_id_constraints.py
# Timestamp: 2026-12-20T18:00:00+08:00
# Version: v0.1

"""M1 S4: tenant_id NOT NULL and tenant-scoped foreign keys (P6.10 step 6, constraint part)

SAI-MS v1.2.0-rc.3 appendix P section P6.10 step 6 (MS-BE-010): tenant_id becomes NOT NULL (CHECK ... NOT VALID,
VALIDATE, SET NOT NULL); every foreign key between two tenant tables becomes a composite (tenant_id, column) ->
(tenant_id, id) key, so a row can only reference a row of its own tenant ("cross-tenant foreign key test: insert
referencing another tenant's row -> refused"). Foreign keys check rows as the table owner, without row-level
security; without this step a tenant could reference (and probe) another tenant's ids.

Unique keys: every existing unique key of a tenant table gets a tenant-scoped twin, a unique index
(tenant_id, the same columns) named <original name, at most 52 characters>_per_tenant (users.email ->
(tenant_id, email), users.employee_no, department and project codes, and the others). As the spec says, the old
global unique keys stay for now: step 8 (next release) removes them, after the login by tenant URL (MS-BE-031,
PX-14 option A) is built; until then an email or code stays unique in the whole deployment, which SAI 20.2 SI-3
(one tenant) makes the same thing.

Deviation, recorded in docs/M1_Plan.md: the spec says CREATE UNIQUE INDEX CONCURRENTLY; for the reason given in
revision e2b5d8e3c012 the index is built in the migration's transaction (the operator may build it CONCURRENTLY
beforehand under the same name; IF NOT EXISTS keeps it).

Revision ID: e4d7f0a5e234
Revises: e3c6e9f4d123
Create Date: 2026-12-20 18:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

revision: str = "e4d7f0a5e234"
down_revision: Union[str, None] = "e3c6e9f4d123"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PLATFORM_TABLES_SQL = (
    "ARRAY['alembic_version', 'tenants', 'platform_audit_logs', 'tenant_migration_snapshots', "
    "'tenant_backfill_progress']"
)
TENANT_TABLES_QUERY = f"""
    SELECT c.oid, c.relname, c.relkind FROM pg_class c JOIN pg_namespace ns ON ns.oid = c.relnamespace
    WHERE ns.nspname = 'public' AND c.relkind IN ('r', 'p') AND NOT c.relispartition
      AND c.relname <> ALL ({PLATFORM_TABLES_SQL})
    ORDER BY c.relname
"""
# Single-column foreign keys between tenant tables that reference the parent's id (all of them in this schema).
TENANT_FKS_QUERY = f"""
    SELECT con.conname, con.conrelid::regclass::text AS child, ch.relname AS child_name, par.relname AS parent,
           a.attname AS col, pa.attname AS parent_col, con.confdeltype, con.confupdtype
    FROM pg_constraint con
    JOIN pg_class ch ON ch.oid = con.conrelid
    JOIN pg_class par ON par.oid = con.confrelid
    JOIN pg_namespace ns ON ns.oid = ch.relnamespace AND ns.nspname = 'public'
    JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = con.conkey[1]
    JOIN pg_attribute pa ON pa.attrelid = con.confrelid AND pa.attnum = con.confkey[1]
    WHERE con.contype = 'f' AND array_length(con.conkey, 1) = 1 AND con.conparentid = 0
      AND NOT ch.relispartition
      AND ch.relname <> ALL ({PLATFORM_TABLES_SQL}) AND par.relname <> ALL ({PLATFORM_TABLES_SQL})
    ORDER BY 1
"""

# Unique, non-primary indexes of tenant tables that do not contain tenant_id (the original unique keys).
GLOBAL_UNIQUE_QUERY = f"""
    SELECT c.relname AS table_name, i.relname AS index_name, 0 = ANY (ix.indkey::int2[]) AS has_expression,
           (SELECT string_agg(quote_ident(a.attname), ', ' ORDER BY k.ord)
              FROM unnest(ix.indkey::int2[]) WITH ORDINALITY k(attnum, ord)
              JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.attnum) AS columns,
           pg_get_expr(ix.indpred, ix.indrelid) AS predicate
    FROM pg_index ix
    JOIN pg_class i ON i.oid = ix.indexrelid
    JOIN pg_class c ON c.oid = ix.indrelid
    JOIN pg_namespace ns ON ns.oid = c.relnamespace AND ns.nspname = 'public'
    WHERE ix.indisunique AND NOT ix.indisprimary AND c.relkind = 'r' AND NOT c.relispartition
      AND c.relname <> ALL ({PLATFORM_TABLES_SQL})
      AND NOT EXISTS (SELECT 1 FROM pg_attribute ta WHERE ta.attrelid = c.oid AND ta.attname = 'tenant_id'
                                                   AND ta.attnum = ANY (ix.indkey::int2[]))
    ORDER BY 1, 2
"""


def upgrade() -> None:
    op.execute(
        f"""
        DO $$
        DECLARE t record; f record; u record; ck text;
        BEGIN
            FOR t IN {TENANT_TABLES_QUERY} LOOP
                IF t.relkind = 'r' THEN
                    ck := 'ck_' || t.relname || '_tenant_id_not_null';
                    EXECUTE format('ALTER TABLE public.%I ADD CONSTRAINT %I CHECK (tenant_id IS NOT NULL) NOT VALID',
                                   t.relname, ck);
                    EXECUTE format('ALTER TABLE public.%I VALIDATE CONSTRAINT %I', t.relname, ck);
                    EXECUTE format('ALTER TABLE public.%I ALTER COLUMN tenant_id SET NOT NULL', t.relname);
                    EXECUTE format('ALTER TABLE public.%I DROP CONSTRAINT %I', t.relname, ck);
                ELSE
                    -- partitioned table: NOT VALID check constraints are not supported; SET NOT NULL scans each
                    -- partition once
                    EXECUTE format('ALTER TABLE public.%I ALTER COLUMN tenant_id SET NOT NULL', t.relname);
                END IF;
            END LOOP;
            -- every referenced tenant table gets UNIQUE (tenant_id, id) as the target of the composite keys
            FOR t IN SELECT DISTINCT parent FROM ({TENANT_FKS_QUERY}) x ORDER BY 1 LOOP
                EXECUTE format('ALTER TABLE public.%I ADD CONSTRAINT %I UNIQUE (tenant_id, id)', t.parent,
                               'uq_' || t.parent || '_tenant_id_id');
            END LOOP;
            FOR f IN {TENANT_FKS_QUERY} LOOP
                IF f.parent_col <> 'id' OR f.confdeltype <> 'a' OR f.confupdtype <> 'a' THEN
                    RAISE EXCEPTION 'Refusing to migrate: foreign key % on % has a form this migration does not '
                        'convert (not to id, or an ON DELETE/UPDATE action). Nothing was changed.', f.conname, f.child;
                END IF;
                EXECUTE format('ALTER TABLE public.%I ADD CONSTRAINT %I FOREIGN KEY (tenant_id, %I) REFERENCES '
                               'public.%I (tenant_id, id)', f.child_name, f.conname || '_tenant', f.col, f.parent);
                EXECUTE format('ALTER TABLE public.%I DROP CONSTRAINT %I', f.child_name, f.conname);
            END LOOP;
            -- step 6, unique keys: a tenant-scoped twin of every unique key that does not contain tenant_id
            FOR u IN {GLOBAL_UNIQUE_QUERY} LOOP
                IF u.has_expression THEN
                    RAISE EXCEPTION 'Refusing to migrate: unique index % on % has an expression column, which this '
                        'migration does not convert. Nothing was changed.', u.index_name, u.table_name;
                END IF;
                EXECUTE format('CREATE UNIQUE INDEX IF NOT EXISTS %I ON public.%I (tenant_id, %s)%s',
                               left(u.index_name, 52) || '_per_tenant', u.table_name, u.columns,
                               CASE WHEN u.predicate IS NULL THEN '' ELSE ' WHERE ' || u.predicate END);
            END LOOP;
        END $$
        """
    )


# Composite tenant keys are named <original name>_tenant; the downgrade restores the original single-column key.
COMPOSITE_FKS_QUERY = """
    SELECT con.conname, ch.relname AS child_name, par.relname AS parent, a.attname AS col
    FROM pg_constraint con
    JOIN pg_class ch ON ch.oid = con.conrelid
    JOIN pg_class par ON par.oid = con.confrelid
    JOIN pg_namespace ns ON ns.oid = ch.relnamespace AND ns.nspname = 'public'
    JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = con.conkey[2]
    WHERE con.contype = 'f' AND array_length(con.conkey, 1) = 2 AND con.conparentid = 0
      AND con.conname LIKE '%%\\_tenant' AND NOT ch.relispartition
    ORDER BY 1
"""


def downgrade() -> None:
    op.execute(
        f"""
        DO $$
        DECLARE t record; f record;
        BEGIN
            FOR t IN SELECT i.relname FROM pg_class i JOIN pg_namespace ns ON ns.oid = i.relnamespace
                     WHERE ns.nspname = 'public' AND i.relkind = 'i' AND i.relname LIKE '%%\\_per\\_tenant' LOOP
                EXECUTE format('DROP INDEX public.%I', t.relname);
            END LOOP;
            FOR f IN {COMPOSITE_FKS_QUERY} LOOP
                EXECUTE format('ALTER TABLE public.%I ADD CONSTRAINT %I FOREIGN KEY (%I) REFERENCES public.%I (id)',
                               f.child_name, left(f.conname, length(f.conname) - 7), f.col, f.parent);
                EXECUTE format('ALTER TABLE public.%I DROP CONSTRAINT %I', f.child_name, f.conname);
            END LOOP;
            FOR t IN SELECT con.conrelid::regclass::text AS tbl, con.conname FROM pg_constraint con
                     JOIN pg_namespace ns ON ns.oid = con.connamespace AND ns.nspname = 'public'
                     WHERE con.contype = 'u' AND con.conname LIKE 'uq\\_%%\\_tenant\\_id\\_id' LOOP
                EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', t.tbl, t.conname);
            END LOOP;
            FOR t IN {TENANT_TABLES_QUERY} LOOP
                EXECUTE format('ALTER TABLE public.%I ALTER COLUMN tenant_id DROP NOT NULL', t.relname);
            END LOOP;
        END $$
        """
    )
