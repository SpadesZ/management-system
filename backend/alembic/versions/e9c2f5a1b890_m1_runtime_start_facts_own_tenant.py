# File Path: backend/alembic/versions/e9c2f5a1b890_m1_runtime_start_facts_own_tenant.py
# Timestamp: 2026-12-22T23:00:00+08:00
# Version: v0.1

"""M1 audit Z-3 (MS-D146): the runtime start check answers only for the transaction's own tenant

SAI-MS v1.2.0-rc.3 appendix P P6.10 ("no global table an application role can read"; the pre-authentication
functions take the tenant from current_setting('app.tenant_id') and accept no tenant parameter) and MS-BE-031.
A new revision; no historical revision is edited.

Revision e6f9b2c7a456 added ms_runtime_start_facts(p_tenant uuid), SECURITY DEFINER, EXECUTE for ms_app, ms_worker
and ms_maintenance: it answered for ANY uuid whether that tenant exists (auditor Z: tenant A's ms_app login asked for
tenant B's id and got true, for a random id false).

1. ms_runtime_tenant_start_facts() takes no parameter. It returns the revision in alembic_version, whether the SI-3
   index tenants_si3_single_tenant is in place, and whether the tenant of the current transaction
   (current_setting('app.tenant_id'), the tenant row-level security already uses for that transaction) exists. The
   tenant answer is given only to a login that is a member of ms_app or ms_worker, whose transactions run as a
   tenant; for any other caller (ms_maintenance, which is cross-tenant and reads no tenant table) and for a
   transaction without a tenant it is NULL. EXECUTE for ms_app, ms_worker, ms_maintenance; revoked from PUBLIC.
2. ms_runtime_start_facts(uuid) stays (it is the schema marker of revision e6f9b2c7a456, app/db/init_db) but EXECUTE
   is revoked from ms_app, ms_worker and ms_maintenance: only its owner can still run it.

Residual (recorded in docs/Known_Defects.md MS-D146): app.tenant_id is set by the application, so SQL running as
ms_app or ms_worker can still choose the tenant it asks about, exactly as it can choose the tenant whose rows
row-level security shows it. Until MS-BE-031 resolves the tenant before authentication, the database cannot tell
which tenant the caller is entitled to.

Revision ID: e9c2f5a1b890
Revises: e8b1d4f0a789
Create Date: 2026-12-22 23:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

revision: str = "e9c2f5a1b890"
down_revision: Union[str, None] = "e8b1d4f0a789"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The platform tables as of this revision (app/db/tenancy.PLATFORM_TABLES): unchanged from e8b1d4f0a789. The new
# function reads two of them (alembic_version, tenants) for its owner, never granting them to a runtime role.
PLATFORM_TABLES_SQL = (
    "ARRAY['alembic_version', 'tenants', 'platform_audit_logs', 'tenant_migration_snapshots', "
    "'tenant_backfill_progress', 'resource_registry_entries']"
)

TENANT_START_FACTS = """
CREATE FUNCTION public.ms_runtime_tenant_start_facts()
RETURNS TABLE (schema_revision text, tenant_exists boolean, single_tenant_guard boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $fn$
    SELECT (SELECT string_agg(version_num::text, ',' ORDER BY version_num) FROM public.alembic_version),
           CASE
               WHEN nullif(current_setting('app.tenant_id', true), '') IS NULL THEN NULL
               WHEN NOT (pg_catalog.pg_has_role(session_user, 'ms_app', 'MEMBER')
                         OR pg_catalog.pg_has_role(session_user, 'ms_worker', 'MEMBER')) THEN NULL
               ELSE EXISTS (SELECT 1 FROM public.tenants
                            WHERE id = nullif(current_setting('app.tenant_id', true), '')::uuid)
           END,
           EXISTS (SELECT 1 FROM pg_catalog.pg_index ix JOIN pg_catalog.pg_class i ON i.oid = ix.indexrelid
                   WHERE i.relname = 'tenants_si3_single_tenant' AND ix.indrelid = 'public.tenants'::regclass
                     AND ix.indisunique AND ix.indisvalid)
$fn$;
COMMENT ON FUNCTION public.ms_runtime_tenant_start_facts() IS
    'M1 audit Z-3 (MS-D146): revision, SI-3 guard, and whether the transaction''s own tenant (app.tenant_id) exists';
REVOKE ALL ON FUNCTION public.ms_runtime_tenant_start_facts() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ms_runtime_tenant_start_facts() TO ms_app, ms_worker, ms_maintenance;
REVOKE EXECUTE ON FUNCTION public.ms_runtime_start_facts(uuid) FROM ms_app, ms_worker, ms_maintenance;
"""


def upgrade() -> None:
    op.execute(TENANT_START_FACTS)


def downgrade() -> None:
    # the grants of revision e6f9b2c7a456
    op.execute("GRANT EXECUTE ON FUNCTION public.ms_runtime_start_facts(uuid) TO ms_app, ms_worker, ms_maintenance")
    op.execute("DROP FUNCTION public.ms_runtime_tenant_start_facts()")
