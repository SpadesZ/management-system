# File Path: backend/alembic/versions/e1a4c7d2b901_m1_tenants_and_database_roles.py
# Timestamp: 2026-12-20T18:00:00+08:00
# Version: v0.1

"""M1 S3: tenants, the default tenant, database roles, pre-migration snapshot (P6.10 steps 0 and 1)

SAI-MS v1.2.0-rc.3 appendix P section P6.10 (MS-BE-010, MS-BE-020), Owner decision 2 (tenant isolation first).

Step 0: the pre-migration snapshot (row count of every tenant table, cost_ledger totals per currency, usage_events
rows per month) is stored with its SHA-256 in tenant_migration_snapshots; step 5 (revision e3c6e9f4d123) compares
the data with it. The PITR restore point and full backup of step 0 are an operator step (docs/Runbook_Backup_Restore.md).
Step 1: table tenants with one default tenant (fixed UUID, name from DEFAULT_TENANT_NAME) and the database roles
ms_app, ms_worker, ms_maintenance, ms_platform (NOLOGIN, NOSUPERUSER, NOBYPASSRLS). Roles belong to the cluster, so
an existing role is kept and checked; a migrator that may not create roles gets a refusal that names the role.
Platform tables (no tenant_id, never granted to ms_app or ms_worker): tenants, platform_audit_logs,
tenant_migration_snapshots, tenant_backfill_progress.

Everything is SQL (DO blocks), so `alembic upgrade --sql` produces the same result as an online upgrade.

Revision ID: e1a4c7d2b901
Revises: b5e7d2c4a961
Create Date: 2026-12-20 18:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e1a4c7d2b901"
down_revision: Union[str, None] = "b5e7d2c4a961"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEFAULT_TENANT_ID = "6d5f1c0e-3a1b-4c8e-9f00-000000000001"
PLATFORM_TABLES_SQL = (
    "ARRAY['alembic_version', 'tenants', 'platform_audit_logs', 'tenant_migration_snapshots', "
    "'tenant_backfill_progress']"
)
ROLES_SQL = "ARRAY['ms_app', 'ms_worker', 'ms_maintenance', 'ms_platform']"


def _tenant_name() -> str:
    from app.core.config import get_settings

    name = (get_settings().default_tenant_name or "").strip() or "Default tenant"
    return name.replace("'", "''")


SNAPSHOT_FUNCTION = f"""
CREATE OR REPLACE FUNCTION public.tenant_migration_snapshot() RETURNS jsonb
LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, public
AS $fn$
DECLARE
    t record;
    n bigint;
    tables jsonb := '{{}}'::jsonb;
    ledger jsonb := '{{}}'::jsonb;
    months jsonb := '{{}}'::jsonb;
BEGIN
    -- every tenant table: base and partitioned tables of schema public, without partitions (their rows are counted
    -- through the parent) and without the platform tables
    FOR t IN
        SELECT c.relname FROM pg_class c JOIN pg_namespace ns ON ns.oid = c.relnamespace
        WHERE ns.nspname = 'public' AND c.relkind IN ('r', 'p') AND NOT c.relispartition
          AND c.relname <> ALL ({PLATFORM_TABLES_SQL})
        ORDER BY c.relname
    LOOP
        EXECUTE format('SELECT count(*) FROM public.%I', t.relname) INTO n;
        tables := tables || jsonb_build_object(t.relname, n);
    END LOOP;
    IF to_regclass('public.cost_ledger') IS NOT NULL THEN
        SELECT coalesce(jsonb_object_agg(cur, totals), '{{}}'::jsonb) INTO ledger FROM (
            SELECT coalesce(currency, '') AS cur,
                   jsonb_build_object('rows', count(*), 'estimated_cost', coalesce(sum(estimated_cost), 0)::text,
                                      'settled_cost', coalesce(sum(settled_cost), 0)::text) AS totals
            FROM public.cost_ledger GROUP BY 1
        ) s;
    END IF;
    IF to_regclass('public.usage_events') IS NOT NULL THEN
        SELECT coalesce(jsonb_object_agg(m, cnt), '{{}}'::jsonb) INTO months FROM (
            SELECT to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM') AS m, count(*) AS cnt
            FROM public.usage_events GROUP BY 1
        ) s;
    END IF;
    RETURN jsonb_build_object('tables', tables, 'cost_ledger_by_currency', ledger, 'usage_events_by_month', months);
END
$fn$;
REVOKE ALL ON FUNCTION public.tenant_migration_snapshot() FROM PUBLIC;
"""


def upgrade() -> None:
    # Step 0: the snapshot is taken before anything else changes.
    op.execute(
        """
        CREATE TABLE tenant_migration_snapshots (
            id bigserial PRIMARY KEY,
            taken_at timestamptz NOT NULL DEFAULT now(),
            revision varchar(32) NOT NULL,
            snapshot jsonb NOT NULL,
            sha256 char(64) NOT NULL
        )
        """
    )
    op.execute(SNAPSHOT_FUNCTION)
    op.execute(
        """
        INSERT INTO tenant_migration_snapshots (revision, snapshot, sha256)
        SELECT 'e1a4c7d2b901', s, encode(sha256(convert_to(s::text, 'UTF8')), 'hex')
        FROM (SELECT public.tenant_migration_snapshot() AS s) x
        """
    )

    # Step 1: roles. NOLOGIN group roles; a deployment logs in with members of ms_app / ms_worker.
    op.execute(
        f"""
        DO $$
        DECLARE r text; may_create boolean;
        BEGIN
            SELECT rolsuper OR rolcreaterole INTO may_create FROM pg_roles WHERE rolname = current_user;
            FOREACH r IN ARRAY {ROLES_SQL} LOOP
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                    IF NOT may_create THEN
                        RAISE EXCEPTION 'Refusing to migrate: database role % does not exist and % may not create '
                            'roles. Nothing was changed. Have the database administrator run: CREATE ROLE % NOLOGIN '
                            'NOSUPERUSER NOBYPASSRLS; for each of ms_app, ms_worker, ms_maintenance, ms_platform '
                            '(SAI P6.10), then start again.', r, current_user, r;
                    END IF;
                    EXECUTE format('CREATE ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION '
                                   'NOBYPASSRLS', r);
                END IF;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r
                           AND (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication)) THEN
                    RAISE EXCEPTION 'Refusing to migrate: database role % has SUPERUSER, BYPASSRLS, CREATEROLE, '
                        'CREATEDB or REPLICATION; SAI P6.10 requires none of them. Nothing was changed.', r;
                END IF;
            END LOOP;
        END $$
        """
    )

    op.execute(
        f"""
        CREATE TABLE tenants (
            id uuid PRIMARY KEY,
            name varchar(200) NOT NULL,
            status varchar(20) NOT NULL DEFAULT 'ACTIVE',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_tenants_status CHECK (status IN ('TRIAL', 'TRIAL_EXPIRED', 'ACTIVE', 'SUSPENDED',
                                                           'TERMINATED', 'PURGING', 'PURGED'))
        );
        INSERT INTO tenants (id, name, status) VALUES ('{DEFAULT_TENANT_ID}', '{_tenant_name()}', 'ACTIVE');
        CREATE TABLE platform_audit_logs (
            id bigserial PRIMARY KEY,
            occurred_at timestamptz NOT NULL DEFAULT now(),
            actor varchar(128) NOT NULL DEFAULT session_user,
            function_name varchar(128) NOT NULL,
            parameters jsonb NOT NULL DEFAULT '{{}}'::jsonb,
            affected_rows bigint NOT NULL
        );
        CREATE TABLE tenant_backfill_progress (
            table_name varchar(128) PRIMARY KEY,
            last_key text,
            updated_rows bigint NOT NULL DEFAULT 0,
            finished boolean NOT NULL DEFAULT false,
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        """
    )


def downgrade() -> None:
    # Roles are cluster objects shared by every database of the cluster; they are kept (their privileges in this
    # database are removed by the downgrade of e5e8a1b6f345).
    op.execute(
        "DROP TABLE tenant_backfill_progress; DROP TABLE platform_audit_logs; DROP TABLE tenants; "
        "DROP FUNCTION public.tenant_migration_snapshot(); DROP TABLE tenant_migration_snapshots"
    )
