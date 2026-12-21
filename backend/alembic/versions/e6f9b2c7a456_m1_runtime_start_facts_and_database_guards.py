# File Path: backend/alembic/versions/e6f9b2c7a456_m1_runtime_start_facts_and_database_guards.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.1

"""M1 follow-up (auditor W L-1, L-3, L-5; MS-D131 M-2): database guards and the runtime start check

SAI-MS v1.2.0-rc.3. A new revision; no historical revision is edited.

1. SAI 20.2 SI-3 in the database (W L-1, MS-D134): no second tenant may exist until MS-BE-031 and the cross-tenant
   tests pass. The start check (app/db/runtime_roles.verify_single_tenant) only ran at start, and ms_platform could
   INSERT a second tenant at run time. A unique index on a constant (tenants_si3_single_tenant) now refuses a second
   row in table tenants for every role, the owner and superusers included, also under concurrent inserts. A database
   that already has more than one tenant is refused ("Refusing to migrate"), nothing is changed. MS-BE-031 removes
   the index in its own revision.
2. Retention floor of maint_drop_expired_partitions (W L-3, MS-D136): appendix P P7.2, usage_events lower bound 12
   months (the default of plan section 10, which K12 says the floor never goes below). The caller chose the
   retention with a floor of 1 month; a call below 12 months is now refused.
3. Self-check of the tenant-scoped unique keys (W L-5, MS-D138): revision e4d7f0a5e234 created each twin with
   CREATE UNIQUE INDEX IF NOT EXISTS, which silently keeps an existing index of the same name even when it is not
   unique, covers other columns or another predicate, or is invalid (a failed CREATE INDEX CONCURRENTLY). Every
   unique key of a tenant table without tenant_id must have its twin <name, 52 characters>_per_tenant on the same
   table: unique, valid, ready, columns exactly (tenant_id, the key's columns) in order, no expression, the same
   predicate. Otherwise the migration refuses and names the index; nothing is changed.
4. ms_runtime_start_facts(tenant) (MS-D131, P6.10 "ms_migrator only connects for migrations"): the API, the worker
   and the maintenance job no longer run migrations; at start they check, with their own runtime login, that the
   schema is at the revision of their code. They cannot read alembic_version or tenants (P6.10: no global table an
   application role can read), so this SECURITY DEFINER function returns only: the revision in alembic_version,
   whether the given tenant exists, and whether the SI-3 index of point 1 is in place. EXECUTE for ms_app,
   ms_worker and ms_maintenance only.

Revision ID: e6f9b2c7a456
Revises: e5e8a1b6f345
Create Date: 2026-12-21 12:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

revision: str = "e6f9b2c7a456"
down_revision: Union[str, None] = "e5e8a1b6f345"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RETENTION_FLOOR_MONTHS = 12  # appendix P P7.2: usage_events lower bound

PLATFORM_TABLES_SQL = (
    "ARRAY['alembic_version', 'tenants', 'platform_audit_logs', 'tenant_migration_snapshots', "
    "'tenant_backfill_progress']"
)
# The same selection of the original (global) unique keys as revision e4d7f0a5e234.
GLOBAL_UNIQUE_QUERY = f"""
    SELECT c.oid AS table_oid, c.relname AS table_name, i.relname AS index_name,
           ARRAY(SELECT a.attname::text FROM unnest(ix.indkey::int2[]) WITH ORDINALITY k(attnum, ord)
                 JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.attnum ORDER BY k.ord) AS columns,
           pg_get_expr(ix.indpred, ix.indrelid) AS predicate
    FROM pg_index ix
    JOIN pg_class i ON i.oid = ix.indexrelid
    JOIN pg_class c ON c.oid = ix.indrelid
    JOIN pg_namespace ns ON ns.oid = c.relnamespace AND ns.nspname = 'public'
    WHERE ix.indisunique AND NOT ix.indisprimary AND c.relkind = 'r' AND NOT c.relispartition
      AND c.relname <> ALL ({PLATFORM_TABLES_SQL})
      AND NOT EXISTS (SELECT 1 FROM pg_attribute ta WHERE ta.attrelid = c.oid AND ta.attname = 'tenant_id'
                                                   AND ta.attnum = ANY (ix.indkey::int2[]))
    ORDER BY 2, 3
"""

UNIQUE_TWIN_SELF_CHECK = f"""
DO $$
DECLARE u record; twin record; name text; bad text[] := ARRAY[]::text[];
BEGIN
    FOR u IN {GLOBAL_UNIQUE_QUERY} LOOP
        name := left(u.index_name, 52) || '_per_tenant';
        SELECT ix.indisunique AS is_unique, ix.indisvalid AS is_valid, ix.indisready AS is_ready,
               ix.indrelid = u.table_oid AS same_table, 0 = ANY (ix.indkey::int2[]) AS has_expression,
               ix.indexprs IS NOT NULL AS has_expressions,
               ARRAY(SELECT a.attname::text FROM unnest(ix.indkey::int2[]) WITH ORDINALITY k(attnum, ord)
                     JOIN pg_attribute a ON a.attrelid = ix.indrelid AND a.attnum = k.attnum ORDER BY k.ord) AS columns,
               pg_get_expr(ix.indpred, ix.indrelid) AS predicate
          INTO twin
          FROM pg_class i JOIN pg_namespace ns ON ns.oid = i.relnamespace AND ns.nspname = 'public'
          JOIN pg_index ix ON ix.indexrelid = i.oid
         WHERE i.relname = name AND i.relkind = 'i';
        IF NOT FOUND THEN
            bad := bad || format('%s (missing; required: CREATE UNIQUE INDEX %I ON public.%I (tenant_id, %s)%s)', name,
                                 name, u.table_name, array_to_string(u.columns, ', '),
                                 CASE WHEN u.predicate IS NULL THEN '' ELSE ' WHERE ' || u.predicate END);
        ELSIF NOT twin.is_unique OR NOT twin.is_valid OR NOT twin.is_ready OR NOT twin.same_table
              OR twin.has_expression OR twin.has_expressions
              OR twin.columns IS DISTINCT FROM (ARRAY['tenant_id'] || u.columns)
              OR twin.predicate IS DISTINCT FROM u.predicate THEN
            bad := bad || format('%s (required: CREATE UNIQUE INDEX %I ON public.%I (tenant_id, %s)%s)', name, name,
                                 u.table_name, array_to_string(u.columns, ', '),
                                 CASE WHEN u.predicate IS NULL THEN '' ELSE ' WHERE ' || u.predicate END);
        END IF;
    END LOOP;
    IF array_length(bad, 1) > 0 THEN
        RAISE EXCEPTION 'Refusing to migrate: these tenant-scoped unique indexes are not what revision e4d7f0a5e234 '
            'requires (an index of the same name that existed before was kept by IF NOT EXISTS): %. Nothing was '
            'changed. Drop each named index, create it as shown (CONCURRENTLY may be added), and start again.',
            array_to_string(bad, '; ');
    END IF;
END $$
"""

SINGLE_TENANT_GUARD = """
DO $$
DECLARE n bigint;
BEGIN
    SELECT count(*) INTO n FROM public.tenants;
    IF n > 1 THEN
        RAISE EXCEPTION 'Refusing to migrate: % tenants exist; SAI 20.2 SI-3 allows one until MS-BE-031 and the '
            'cross-tenant tests pass. Nothing was changed.', n;
    END IF;
END $$;
CREATE UNIQUE INDEX tenants_si3_single_tenant ON public.tenants ((true));
COMMENT ON INDEX public.tenants_si3_single_tenant IS
    'SAI 20.2 SI-3: one tenant until MS-BE-031 passes (removed by the revision that implements MS-BE-031)';
"""

DROP_EXPIRED = """
CREATE OR REPLACE FUNCTION public.maint_drop_expired_partitions(p_retention_months integer) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $fn$
DECLARE
    boundary date;
    t record;
    dropped integer := 0;
    names text[] := ARRAY[]::text[];
BEGIN
    IF p_retention_months IS NULL OR p_retention_months < __FLOOR__ THEN
        RAISE EXCEPTION 'maint_drop_expired_partitions: retention must be at least __FLOOR__ months (SAI appendix P P7.2)';
    END IF;
    boundary := (date_trunc('month', now() AT TIME ZONE 'UTC') - make_interval(months => p_retention_months))::date;
    FOR t IN SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
             WHERE i.inhparent = 'public.usage_events'::regclass AND c.relname ~ '^usage_events_[0-9]{4}_[0-9]{2}$'
    LOOP
        IF to_date(substr(t.relname, 14), 'YYYY_MM') < boundary THEN
            EXECUTE format('DROP TABLE public.%I', t.relname);
            dropped := dropped + 1;
            names := names || t.relname::text;
        END IF;
    END LOOP;
    INSERT INTO public.platform_audit_logs (function_name, parameters, affected_rows)
    VALUES ('maint_drop_expired_partitions',
            jsonb_build_object('retention_months', p_retention_months, 'before', boundary, 'dropped', names), dropped);
    RETURN dropped;
END
$fn$;
"""

START_FACTS = """
CREATE FUNCTION public.ms_runtime_start_facts(p_tenant uuid)
RETURNS TABLE (schema_revision text, tenant_exists boolean, single_tenant_guard boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $fn$
    SELECT (SELECT string_agg(version_num::text, ',' ORDER BY version_num) FROM public.alembic_version),
           EXISTS (SELECT 1 FROM public.tenants WHERE id = p_tenant),
           EXISTS (SELECT 1 FROM pg_catalog.pg_index ix JOIN pg_catalog.pg_class i ON i.oid = ix.indexrelid
                   WHERE i.relname = 'tenants_si3_single_tenant' AND ix.indrelid = 'public.tenants'::regclass
                     AND ix.indisunique AND ix.indisvalid)
$fn$;
REVOKE ALL ON FUNCTION public.ms_runtime_start_facts(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ms_runtime_start_facts(uuid) TO ms_app, ms_worker, ms_maintenance;
"""


def upgrade() -> None:
    op.execute(UNIQUE_TWIN_SELF_CHECK)
    op.execute(SINGLE_TENANT_GUARD)
    op.execute(DROP_EXPIRED.replace("__FLOOR__", str(RETENTION_FLOOR_MONTHS)))
    op.execute(START_FACTS)


def downgrade() -> None:
    op.execute("DROP FUNCTION public.ms_runtime_start_facts(uuid)")
    op.execute("DROP INDEX public.tenants_si3_single_tenant")
    # the definition of revision e5e8a1b6f345 (floor 1 month)
    op.execute(
        DROP_EXPIRED.replace("__FLOOR__ months (SAI appendix P P7.2)", "1 month").replace("__FLOOR__", "1")
    )
