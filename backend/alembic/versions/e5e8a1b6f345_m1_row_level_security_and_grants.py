# File Path: backend/alembic/versions/e5e8a1b6f345_m1_row_level_security_and_grants.py
# Timestamp: 2026-12-20T18:00:00+08:00
# Version: v0.1

"""M1 S4: row-level security on every tenant table, role privileges, maintenance functions (P6.10 step 7)

SAI-MS v1.2.0-rc.3 appendix P section P6.10 (MS-BE-010, MS-BE-027 database part, MS-BE-031 acceptance on roles),
SAI section 20.2 SI-3.

Row-level security: every tenant table gets ENABLE and FORCE ROW LEVEL SECURITY and the policy tenant_isolation,
USING and WITH CHECK (tenant_id = current_setting('app.tenant_id')::uuid). FORCE applies the policy to the table
owner too; only superusers and BYPASSRLS roles skip it, and no runtime role may be either (app/db/runtime_roles.py).
Without app.tenant_id the expression fails, so a transaction without a tenant reads and writes nothing (fail closed).
Each partition of usage_events also gets row-level security, without a policy (direct access returns nothing), and
no application role has a privilege on a partition (only through the parent and its policy).
The tenant_id default becomes the transaction's tenant (the default tenant only for a superuser or BYPASSRLS
writer without app.tenant_id), so every insert path, ORM or SQL, writes the tenant of its transaction.

Privileges (P6.10 table "database roles"):
  ms_app, ms_worker  SELECT, INSERT, UPDATE on the tenant tables; audit_logs INSERT only (MS-BE-024); USAGE on the
                     tenant tables' sequences; no privilege on platform tables. DELETE only where the M0 code
                     deletes: ms_app on lava_task_bindings and lava_connections, ms_worker on usage_daily_summary
                     (docs/M1_Plan.md, Owner question O15: the spec lists SELECT, INSERT, UPDATE).
                     ms_worker may EXECUTE worker_active_tenants() (tenant ids only).
  ms_maintenance     no table privilege; EXECUTE on maint_create_partition and maint_drop_expired_partitions
                     (SECURITY DEFINER, fixed search_path, one platform audit row per call with its affected rows).
  ms_platform        tenants SELECT, INSERT, UPDATE; platform_audit_logs SELECT, INSERT; nothing on tenant tables
                     (support sessions are MS-BE-027 in M5).
platform_audit_logs is append-only (a trigger refuses UPDATE, DELETE and TRUNCATE). CREATE on schema public is
revoked from PUBLIC.

Revision ID: e5e8a1b6f345
Revises: e4d7f0a5e234
Create Date: 2026-12-20 18:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

revision: str = "e5e8a1b6f345"
down_revision: Union[str, None] = "e4d7f0a5e234"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEFAULT_TENANT_ID = "6d5f1c0e-3a1b-4c8e-9f00-000000000001"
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
PARTITIONS_QUERY = """
    SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
    WHERE i.inhparent = 'public.usage_events'::regclass ORDER BY 1
"""
TENANT_EXPRESSION = "(tenant_id = (current_setting('app.tenant_id'))::uuid)"
DEFAULT_EXPRESSION = (
    f"COALESCE(NULLIF(current_setting('app.tenant_id', true), '')::uuid, '{DEFAULT_TENANT_ID}'::uuid)"
)
# The same expressions inside a PL/pgSQL string literal (quotes doubled).
TENANT_EXPRESSION_QUOTED = TENANT_EXPRESSION.replace("'", "''")
DEFAULT_EXPRESSION_QUOTED = DEFAULT_EXPRESSION.replace("'", "''")
APP_DELETE = ("lava_task_bindings", "lava_connections")
WORKER_DELETE = ("usage_daily_summary",)
INSERT_ONLY = ("audit_logs",)


def _in_list(names) -> str:
    return "ARRAY[" + ", ".join(f"'{name}'" for name in names) + "]::text[]"


FUNCTIONS = f"""
CREATE FUNCTION public.platform_audit_logs_append_only() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $fn$
BEGIN
    RAISE EXCEPTION 'platform_audit_logs is append-only';
END
$fn$;
CREATE TRIGGER trg_platform_audit_logs_append_only BEFORE UPDATE OR DELETE ON public.platform_audit_logs
    FOR EACH ROW EXECUTE FUNCTION public.platform_audit_logs_append_only();
CREATE TRIGGER trg_platform_audit_logs_no_truncate BEFORE TRUNCATE ON public.platform_audit_logs
    FOR EACH STATEMENT EXECUTE FUNCTION public.platform_audit_logs_append_only();

-- Creates the monthly partition of usage_events that contains p_month, with row-level security and no privilege
-- for any role but the owner. One platform audit row per call (affected_rows: 1 created, 0 already there).
CREATE FUNCTION public.maint_create_partition(p_month date) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $fn$
DECLARE
    month_start date := date_trunc('month', p_month)::date;
    part text := format('usage_events_%s', to_char(date_trunc('month', p_month), 'YYYY_MM'));
    created integer := 0;
BEGIN
    IF p_month IS NULL THEN
        RAISE EXCEPTION 'maint_create_partition: month is required';
    END IF;
    IF to_regclass('public.' || quote_ident(part)) IS NULL THEN
        EXECUTE format('CREATE TABLE public.%I PARTITION OF public.usage_events FOR VALUES FROM (%L) TO (%L)', part,
                       (month_start::timestamp AT TIME ZONE 'UTC'),
                       ((month_start + interval '1 month')::timestamp AT TIME ZONE 'UTC'));
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', part);
        EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY', part);
        EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC, ms_app, ms_worker, ms_maintenance, ms_platform', part);
        created := 1;
    END IF;
    INSERT INTO public.platform_audit_logs (function_name, parameters, affected_rows)
    VALUES ('maint_create_partition', jsonb_build_object('month', p_month, 'partition', part), created);
    RETURN created;
END
$fn$;

-- Drops the partitions of usage_events whose month is before (current month - p_retention_months).
CREATE FUNCTION public.maint_drop_expired_partitions(p_retention_months integer) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $fn$
DECLARE
    boundary date;
    t record;
    dropped integer := 0;
    names text[] := ARRAY[]::text[];
BEGIN
    IF p_retention_months IS NULL OR p_retention_months < 1 THEN
        RAISE EXCEPTION 'maint_drop_expired_partitions: retention must be at least 1 month';
    END IF;
    boundary := (date_trunc('month', now() AT TIME ZONE 'UTC') - make_interval(months => p_retention_months))::date;
    FOR t IN SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
             WHERE i.inhparent = 'public.usage_events'::regclass AND c.relname ~ '^usage_events_[0-9]{{4}}_[0-9]{{2}}$'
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

-- The worker finds the tenants that have work without reading any tenant table: tenant ids only, of tenants whose
-- data is kept (P1.7: not PURGING or PURGED).
CREATE FUNCTION public.worker_active_tenants() RETURNS SETOF uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $fn$
    SELECT id FROM public.tenants WHERE status NOT IN ('PURGING', 'PURGED') ORDER BY id
$fn$;

REVOKE ALL ON FUNCTION public.platform_audit_logs_append_only() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.maint_create_partition(date) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.maint_drop_expired_partitions(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.worker_active_tenants() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.maint_create_partition(date) TO ms_maintenance;
GRANT EXECUTE ON FUNCTION public.maint_drop_expired_partitions(integer) TO ms_maintenance;
GRANT EXECUTE ON FUNCTION public.worker_active_tenants() TO ms_worker;
"""


def upgrade() -> None:
    op.execute(
        f"""
        DO $$
        DECLARE t record; seq text;
        BEGIN
            FOR t IN {TENANT_TABLES_QUERY} LOOP
                EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t.relname);
                EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY', t.relname);
                EXECUTE format('CREATE POLICY tenant_isolation ON public.%I USING {TENANT_EXPRESSION_QUOTED} '
                               'WITH CHECK {TENANT_EXPRESSION_QUOTED}', t.relname);
                EXECUTE format('ALTER TABLE public.%I ALTER COLUMN tenant_id SET DEFAULT {DEFAULT_EXPRESSION_QUOTED}',
                               t.relname);
                EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC', t.relname);
                IF t.relname = ANY ({_in_list(INSERT_ONLY)}) THEN
                    EXECUTE format('GRANT INSERT ON public.%I TO ms_app, ms_worker', t.relname);
                ELSE
                    EXECUTE format('GRANT SELECT, INSERT, UPDATE ON public.%I TO ms_app, ms_worker', t.relname);
                END IF;
                IF t.relname = ANY ({_in_list(APP_DELETE)}) THEN
                    EXECUTE format('GRANT DELETE ON public.%I TO ms_app', t.relname);
                END IF;
                IF t.relname = ANY ({_in_list(WORKER_DELETE)}) THEN
                    EXECUTE format('GRANT DELETE ON public.%I TO ms_worker', t.relname);
                END IF;
                FOR seq IN SELECT pg_get_serial_sequence(format('public.%I', t.relname), a.attname)
                           FROM pg_attribute a WHERE a.attrelid = t.oid AND a.attnum > 0 AND NOT a.attisdropped
                LOOP
                    IF seq IS NOT NULL THEN
                        EXECUTE format('REVOKE ALL ON SEQUENCE %s FROM PUBLIC', seq);
                        EXECUTE format('GRANT USAGE ON SEQUENCE %s TO ms_app, ms_worker', seq);
                    END IF;
                END LOOP;
            END LOOP;
            FOR t IN {PARTITIONS_QUERY} LOOP
                EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t.relname);
                EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY', t.relname);
                EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC, ms_app, ms_worker, ms_maintenance, ms_platform',
                               t.relname);
            END LOOP;
        END $$
        """
    )
    # usage_events.id is filled by the gateway from usage_events_id_seq explicitly (revision 9c2b4d1a7f88); it is
    # not an owned serial sequence, so it is granted by name.
    op.execute("GRANT USAGE ON SEQUENCE public.usage_events_id_seq TO ms_app, ms_worker")
    op.execute(
        "REVOKE ALL ON public.tenants, public.platform_audit_logs, public.tenant_migration_snapshots, "
        "public.tenant_backfill_progress, public.alembic_version FROM PUBLIC"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON public.tenants TO ms_platform")
    op.execute("GRANT SELECT, INSERT ON public.platform_audit_logs TO ms_platform")
    op.execute("GRANT USAGE ON SEQUENCE public.platform_audit_logs_id_seq TO ms_platform")
    op.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    op.execute("GRANT USAGE ON SCHEMA public TO ms_app, ms_worker, ms_maintenance, ms_platform")
    op.execute(FUNCTIONS)


def downgrade() -> None:
    op.execute(
        "DROP FUNCTION public.worker_active_tenants(); DROP FUNCTION public.maint_drop_expired_partitions(integer); "
        "DROP FUNCTION public.maint_create_partition(date); "
        "DROP TRIGGER trg_platform_audit_logs_no_truncate ON public.platform_audit_logs; "
        "DROP TRIGGER trg_platform_audit_logs_append_only ON public.platform_audit_logs; "
        "DROP FUNCTION public.platform_audit_logs_append_only()"
    )
    op.execute(
        f"""
        DO $$
        DECLARE t record; r text;
        BEGIN
            FOR t IN {TENANT_TABLES_QUERY} LOOP
                EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON public.%I', t.relname);
                EXECUTE format('ALTER TABLE public.%I NO FORCE ROW LEVEL SECURITY', t.relname);
                EXECUTE format('ALTER TABLE public.%I DISABLE ROW LEVEL SECURITY', t.relname);
                EXECUTE format('ALTER TABLE public.%I ALTER COLUMN tenant_id SET DEFAULT %L::uuid', t.relname,
                               '{DEFAULT_TENANT_ID}');
            END LOOP;
            FOR t IN {PARTITIONS_QUERY} LOOP
                EXECUTE format('ALTER TABLE public.%I NO FORCE ROW LEVEL SECURITY', t.relname);
                EXECUTE format('ALTER TABLE public.%I DISABLE ROW LEVEL SECURITY', t.relname);
            END LOOP;
            FOREACH r IN ARRAY ARRAY['ms_app', 'ms_worker', 'ms_maintenance', 'ms_platform'] LOOP
                EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA public FROM %I', r);
                EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM %I', r);
                EXECUTE format('REVOKE ALL ON SCHEMA public FROM %I', r);
            END LOOP;
        END $$
        """
    )
    # PostgreSQL's own defaults before this revision: PUBLIC had no table privileges here and CREATE on public was
    # already revoked from PUBLIC by default since PostgreSQL 15 (the supported versions are 15 to 17).
