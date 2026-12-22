# File Path: backend/alembic/versions/e8b1d4f0a789_m1_resource_registry_and_contract.py
# Timestamp: 2026-12-22T22:00:00+08:00
# Version: v0.1

"""M1 S8: controlled registry and the minimal stable resource contract (plan sections 25.2, 25.3)

SAI-MS v1.2.0-rc.3 plan section 25.2 (契約 → 承載位置) and 25.3 "受控登記" and "擴充既有表" for ai_accounts,
ai_account_access_grants and api_keys; section 25.9 M1 "最小且穩定的資源契約（受控登記、ai_accounts／grants／api_keys
擴充）". The database contract only: no endpoint registers or approves entries (the platform roles and identity
that propose and approve are MS-BE-027, a later slice), and no endpoint writes the new columns yet. A new revision;
no historical revision is edited.

1. resource_registry_entries, a platform table (no tenant_id; P6.10: no runtime role may read it), one table for
   the three registry kinds (25.3 leaves "one shared table or one each" to the phase that builds it):
   registry_kind (RESOURCE_KIND / METER_DIMENSION / PRICING_STRATEGY), code, version_no, status (PROPOSED / ACTIVE /
   DEPRECATED), definition_json, definition_hash, implementation_ref (pricing strategies only, and required there:
   "程式實作加登記項目才能使用"), proposed_by, approved_by, approved_at; UNIQUE (registry_kind, code, version_no).
   A METER_DIMENSION definition carries unit, value_kind (COUNT / DURATION / CREDIT / MONEY / CONCURRENCY / SEAT)
   and aggregation (SUM / MAX / LATEST / NON_AGGREGATABLE) (25.3 meter_dimensions).
   Rules enforced by constraints and a trigger, for every role, the owner included:
   - an entry is inserted PROPOSED, never approved; definition_hash is the SHA-256 of definition_json (filled when
     omitted, a different value is refused);
   - PROPOSED -> ACTIVE needs an approver other than the proposer ("提出者不可核准自己的項目"); ACTIVE ->
     DEPRECATED; nothing else (no way back, no skipping the approval);
   - kind, code, version, definition, hash, implementation_ref and proposer never change ("語意改變就發新
     version_no，舊版本不改"); entries are never deleted or truncated (DEPRECATED instead).
   Runtime roles read ACTIVE entries only through registry_active_entries(kind) (SECURITY DEFINER); "租戶只能選用
   ACTIVE 項目，不能自行登記".
2. The six initial RESOURCE_KIND entries of 25.2 (API, SUBSCRIPTION, SEAT_PLAN, CREDIT_PACK, COMPUTE, MEDIA), version
   1, proposed by the spec text and approved by the Owner's approval of section 25 on 2026-12-12 (docs/M1_Plan.md
   O35). No meter dimension or pricing strategy is seeded (25.2 names none).
3. Extensions (25.3 擴充既有表; 25.2 resource_kind_code + resource_kind_version on ai_accounts and api_keys):
   - ai_accounts: resource_kind_code / resource_kind_version, pool_kind (INDIVIDUAL / SHARED), owner_subject,
     payer_subject, attribution_capability (PER_USER / PER_KEY / AGGREGATE_ONLY);
   - ai_account_access_grants: subject_type (USER / SERVICE_ACCOUNT; every existing grant is to a user:
     user_id is NOT NULL), is_named_seat, valid_from / valid_to;
   - api_keys: ai_account_id (the resource pool of the key; tenant-scoped foreign key), attribution_capability,
     resource_kind_code / resource_kind_version.
   Existing rows get NULL (unknown) except subject_type: nothing in the M0 data says which kind, pool, payer or
   capability a row has, and invariant 25.1-12 forbids inventing it. A new reference to a resource kind must name
   an ACTIVE RESOURCE_KIND entry (DEPRECATED "只禁止新引用", rows that already reference it keep it).

Revision ID: e8b1d4f0a789
Revises: e7a0c3d8b567
Create Date: 2026-12-22 22:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

revision: str = "e8b1d4f0a789"
down_revision: Union[str, None] = "e7a0c3d8b567"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The platform tables as of this revision (app/db/tenancy.PLATFORM_TABLES): the earlier ones and the registry.
PLATFORM_TABLES_SQL = (
    "ARRAY['alembic_version', 'tenants', 'platform_audit_logs', 'tenant_migration_snapshots', "
    "'tenant_backfill_progress', 'resource_registry_entries']"
)
RUNTIME_ROLES_SQL = "ARRAY['ms_app', 'ms_worker', 'ms_maintenance', 'ms_platform']"
INITIAL_RESOURCE_KINDS = (
    ("API", "Provider API usage billed per request or per unit"),
    ("SUBSCRIPTION", "A subscription to a provider product"),
    ("SEAT_PLAN", "A plan of named seats"),
    ("CREDIT_PACK", "Prepaid credits"),
    ("COMPUTE", "Compute capacity"),
    ("MEDIA", "Media generation or processing"),
)
INITIAL_PROPOSER = "spec:SAI-MS v1.2.0-rc.3 plan 25.2"
INITIAL_APPROVER = "owner:plan section 25 approval 2026-12-12"

REGISTRY = """
CREATE TABLE public.resource_registry_entries (
    id bigserial PRIMARY KEY,
    registry_kind varchar(32) NOT NULL
        CONSTRAINT ck_registry_kind CHECK (registry_kind IN ('RESOURCE_KIND', 'METER_DIMENSION', 'PRICING_STRATEGY')),
    code varchar(64) NOT NULL CONSTRAINT ck_registry_code CHECK (code <> '' AND code !~ '\\s'),
    version_no integer NOT NULL CONSTRAINT ck_registry_version CHECK (version_no >= 1),
    status varchar(16) NOT NULL CONSTRAINT ck_registry_status CHECK (status IN ('PROPOSED', 'ACTIVE', 'DEPRECATED')),
    definition_json jsonb NOT NULL CONSTRAINT ck_registry_definition CHECK (jsonb_typeof(definition_json) = 'object'),
    definition_hash char(64) NOT NULL,
    implementation_ref text,
    proposed_by varchar(200) NOT NULL CONSTRAINT ck_registry_proposer CHECK (btrim(proposed_by) <> ''),
    proposed_at timestamptz NOT NULL DEFAULT now(),
    approved_by varchar(200),
    approved_at timestamptz,
    CONSTRAINT uq_registry_kind_code_version UNIQUE (registry_kind, code, version_no),
    -- only pricing strategies name their program module and algorithm version, and they must
    CONSTRAINT ck_registry_implementation_ref CHECK (
        (registry_kind = 'PRICING_STRATEGY') = (implementation_ref IS NOT NULL AND btrim(implementation_ref) <> '')),
    CONSTRAINT ck_registry_approval CHECK ((status = 'PROPOSED') = (approved_by IS NULL)
                                          AND (approved_by IS NULL) = (approved_at IS NULL)),
    CONSTRAINT ck_registry_not_self_approved CHECK (approved_by IS NULL OR btrim(lower(approved_by))
                                                    <> btrim(lower(proposed_by))),
    -- coalesce: a missing key gives NULL, and a CHECK that is NULL passes
    CONSTRAINT ck_registry_meter_dimension CHECK (registry_kind <> 'METER_DIMENSION' OR coalesce(
        jsonb_typeof(definition_json->'unit') = 'string' AND btrim(definition_json->>'unit') <> ''
        AND definition_json->>'value_kind' IN ('COUNT', 'DURATION', 'CREDIT', 'MONEY', 'CONCURRENCY', 'SEAT')
        AND definition_json->>'aggregation' IN ('SUM', 'MAX', 'LATEST', 'NON_AGGREGATABLE'), false))
);
COMMENT ON TABLE public.resource_registry_entries IS
    'Plan 25.3 controlled registry (platform table): resource kinds, meter dimensions, pricing strategies';

CREATE FUNCTION public.resource_registry_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $fn$
DECLARE computed text;
BEGIN
    IF TG_OP = 'DELETE' OR TG_OP = 'TRUNCATE' THEN
        RAISE EXCEPTION 'resource_registry_entries: entries are never removed; deprecate them (plan 25.3)'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    computed := encode(sha256(convert_to(NEW.definition_json::text, 'UTF8')), 'hex');
    IF TG_OP = 'INSERT' THEN
        IF NEW.status IS DISTINCT FROM 'PROPOSED' OR NEW.approved_by IS NOT NULL OR NEW.approved_at IS NOT NULL THEN
            RAISE EXCEPTION 'resource_registry_entries: an entry is inserted PROPOSED and approved afterwards'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.definition_hash IS NULL THEN
            NEW.definition_hash := computed;
        ELSIF NEW.definition_hash <> computed THEN
            RAISE EXCEPTION 'resource_registry_entries: definition_hash is not the SHA-256 of definition_json'
                USING ERRCODE = 'check_violation';
        END IF;
        NEW.proposed_at := now();
        RETURN NEW;
    END IF;
    IF (NEW.registry_kind, NEW.code, NEW.version_no, NEW.definition_json, NEW.definition_hash, NEW.proposed_by,
        NEW.proposed_at) IS DISTINCT FROM (OLD.registry_kind, OLD.code, OLD.version_no, OLD.definition_json,
        OLD.definition_hash, OLD.proposed_by, OLD.proposed_at)
       OR NEW.implementation_ref IS DISTINCT FROM OLD.implementation_ref THEN
        RAISE EXCEPTION 'resource_registry_entries: an entry never changes; publish a new version_no (plan 25.3)'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status = OLD.status THEN
        IF (NEW.approved_by, NEW.approved_at) IS DISTINCT FROM (OLD.approved_by, OLD.approved_at) THEN
            RAISE EXCEPTION 'resource_registry_entries: the approval of an entry never changes'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.status = 'PROPOSED' AND NEW.status = 'ACTIVE' THEN
        IF NEW.approved_by IS NULL THEN
            RAISE EXCEPTION 'resource_registry_entries: activation needs an approver' USING ERRCODE = 'check_violation';
        END IF;
        NEW.approved_at := now();
        RETURN NEW;
    END IF;
    IF OLD.status = 'ACTIVE' AND NEW.status = 'DEPRECATED' THEN
        IF (NEW.approved_by, NEW.approved_at) IS DISTINCT FROM (OLD.approved_by, OLD.approved_at) THEN
            RAISE EXCEPTION 'resource_registry_entries: the approval of an entry never changes'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'resource_registry_entries: % -> % is not allowed (PROPOSED -> ACTIVE -> DEPRECATED only)',
        OLD.status, NEW.status USING ERRCODE = 'check_violation';
END
$fn$;
CREATE TRIGGER trg_resource_registry_guard BEFORE INSERT OR UPDATE OR DELETE ON public.resource_registry_entries
    FOR EACH ROW EXECUTE FUNCTION public.resource_registry_guard();
CREATE TRIGGER trg_resource_registry_no_truncate BEFORE TRUNCATE ON public.resource_registry_entries
    FOR EACH STATEMENT EXECUTE FUNCTION public.resource_registry_guard();
REVOKE ALL ON FUNCTION public.resource_registry_guard() FROM PUBLIC;

-- Tenants choose ACTIVE entries only (plan 25.2); runtime roles have no privilege on the table itself.
CREATE FUNCTION public.registry_active_entries(p_kind text)
RETURNS TABLE (code text, version_no integer, definition_json jsonb, definition_hash text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $fn$
    SELECT code::text, version_no, definition_json, definition_hash::text FROM public.resource_registry_entries
    WHERE registry_kind = p_kind AND status = 'ACTIVE' ORDER BY code, version_no
$fn$;
REVOKE ALL ON FUNCTION public.registry_active_entries(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.registry_active_entries(text) TO ms_app, ms_worker;
"""

# A new or changed reference from a tenant row to a resource kind must name an ACTIVE RESOURCE_KIND entry; rows that
# keep a reference to an entry deprecated since are not re-checked (DEPRECATED "只禁止新引用"). SECURITY DEFINER: the
# runtime roles cannot read the registry table.
REFERENCE_CHECK = """
CREATE FUNCTION public.resource_kind_reference_check() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $fn$
BEGIN
    IF NEW.resource_kind_code IS NULL OR NEW.resource_kind_version IS NULL THEN
        RETURN NEW;  -- no reference; half a reference is refused by the CHECK constraint of the table
    END IF;
    IF TG_OP = 'UPDATE' AND (NEW.resource_kind_code, NEW.resource_kind_version)
                             IS NOT DISTINCT FROM (OLD.resource_kind_code, OLD.resource_kind_version) THEN
        RETURN NEW;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.resource_registry_entries
                   WHERE registry_kind = 'RESOURCE_KIND' AND code = NEW.resource_kind_code
                     AND version_no = NEW.resource_kind_version AND status = 'ACTIVE') THEN
        RAISE EXCEPTION 'resource kind % version % is not an ACTIVE registry entry', NEW.resource_kind_code,
            NEW.resource_kind_version USING ERRCODE = 'foreign_key_violation';
    END IF;
    RETURN NEW;
END
$fn$;
REVOKE ALL ON FUNCTION public.resource_kind_reference_check() FROM PUBLIC;
"""

EXTENSIONS = """
ALTER TABLE public.ai_accounts
    ADD COLUMN resource_kind_code varchar(64),
    ADD COLUMN resource_kind_version integer,
    ADD COLUMN pool_kind varchar(16),
    ADD COLUMN owner_subject varchar(128),
    ADD COLUMN payer_subject varchar(128),
    ADD COLUMN attribution_capability varchar(32),
    ADD CONSTRAINT ck_ai_accounts_resource_kind_pair CHECK ((resource_kind_code IS NULL) = (resource_kind_version IS NULL)),
    ADD CONSTRAINT ck_ai_accounts_pool_kind CHECK (pool_kind IN ('INDIVIDUAL', 'SHARED')),
    ADD CONSTRAINT ck_ai_accounts_subjects CHECK (btrim(owner_subject) <> '' AND btrim(payer_subject) <> ''),
    ADD CONSTRAINT ck_ai_accounts_attribution_capability
        CHECK (attribution_capability IN ('PER_USER', 'PER_KEY', 'AGGREGATE_ONLY'));
ALTER TABLE public.ai_account_access_grants
    ADD COLUMN subject_type varchar(32) NOT NULL DEFAULT 'USER',
    ADD COLUMN is_named_seat boolean,
    ADD COLUMN valid_from timestamptz,
    ADD COLUMN valid_to timestamptz,
    ADD CONSTRAINT ck_ai_account_access_grants_subject_type CHECK (subject_type IN ('USER', 'SERVICE_ACCOUNT')),
    ADD CONSTRAINT ck_ai_account_access_grants_validity CHECK (valid_to > valid_from);
ALTER TABLE public.api_keys
    ADD COLUMN ai_account_id bigint,
    ADD COLUMN attribution_capability varchar(32),
    ADD COLUMN resource_kind_code varchar(64),
    ADD COLUMN resource_kind_version integer,
    ADD CONSTRAINT ck_api_keys_resource_kind_pair CHECK ((resource_kind_code IS NULL) = (resource_kind_version IS NULL)),
    ADD CONSTRAINT ck_api_keys_attribution_capability
        CHECK (attribution_capability IN ('PER_USER', 'PER_KEY', 'AGGREGATE_ONLY'));
CREATE INDEX ix_api_keys_tenant_ai_account ON public.api_keys (tenant_id, ai_account_id);
-- The new tenant-scoped foreign key is validated by a query that a non-superuser table owner runs under FORCE ROW
-- LEVEL SECURITY; the column was added NULL in every row just above, so there is nothing to validate whatever the
-- tenant: the setting is the nil UUID (no tenant) for that statement only, then restored (as in e7a0c3d8b567).
DO $$
DECLARE prior text := current_setting('app.tenant_id', true);
BEGIN
    PERFORM set_config('app.tenant_id', '00000000-0000-0000-0000-000000000000', true);
    ALTER TABLE public.api_keys ADD CONSTRAINT api_keys_ai_account_id_fkey_tenant
        FOREIGN KEY (tenant_id, ai_account_id) REFERENCES public.ai_accounts (tenant_id, id);
    PERFORM set_config('app.tenant_id', coalesce(prior, ''), true);
END $$;
CREATE TRIGGER trg_ai_accounts_resource_kind BEFORE INSERT OR UPDATE OF resource_kind_code, resource_kind_version
    ON public.ai_accounts FOR EACH ROW EXECUTE FUNCTION public.resource_kind_reference_check();
CREATE TRIGGER trg_api_keys_resource_kind BEFORE INSERT OR UPDATE OF resource_kind_code, resource_kind_version
    ON public.api_keys FOR EACH ROW EXECUTE FUNCTION public.resource_kind_reference_check();
"""

PRIVILEGE_GUARD = f"""
DO $$
DECLARE r text;
BEGIN
    IF NOT ('resource_registry_entries' = ANY ({PLATFORM_TABLES_SQL})) THEN
        RAISE EXCEPTION 'resource_registry_entries must be a platform table';
    END IF;
    REVOKE ALL ON public.resource_registry_entries FROM PUBLIC;
    FOREACH r IN ARRAY {RUNTIME_ROLES_SQL} LOOP
        IF has_table_privilege(r, 'public.resource_registry_entries', 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE') THEN
            RAISE EXCEPTION 'Refusing to migrate: role % has a privilege on the registry (P6.10). Nothing was changed.', r;
        END IF;
    END LOOP;
END $$;
"""


# tenant_migration_snapshot() (revision e1a4c7d2b901, P6.10 step 0) counts every table of schema public that is not a
# platform table, by the list of its revision; called after this revision (tenant_migration_verify(), the migration
# tests) it would count the registry as a tenant table and differ from the stored step-0 snapshot. The same function
# with this revision's list of platform tables; the downgrade puts back the definition of e1a4c7d2b901.
PREVIOUS_PLATFORM_TABLES_SQL = (
    "ARRAY['alembic_version', 'tenants', 'platform_audit_logs', 'tenant_migration_snapshots', "
    "'tenant_backfill_progress']"
)
SNAPSHOT_FUNCTION_TEMPLATE = """
CREATE OR REPLACE FUNCTION public.tenant_migration_snapshot() RETURNS jsonb
LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, public
AS $fn$
DECLARE
    t record;
    n bigint;
    tables jsonb := '{}'::jsonb;
    ledger jsonb := '{}'::jsonb;
    months jsonb := '{}'::jsonb;
BEGIN
    -- every tenant table: base and partitioned tables of schema public, without partitions (their rows are counted
    -- through the parent) and without the platform tables
    FOR t IN
        SELECT c.relname FROM pg_class c JOIN pg_namespace ns ON ns.oid = c.relnamespace
        WHERE ns.nspname = 'public' AND c.relkind IN ('r', 'p') AND NOT c.relispartition
          AND c.relname <> ALL (__PLATFORM_TABLES__)
        ORDER BY c.relname
    LOOP
        EXECUTE format('SELECT count(*) FROM public.%I', t.relname) INTO n;
        tables := tables || jsonb_build_object(t.relname, n);
    END LOOP;
    IF to_regclass('public.cost_ledger') IS NOT NULL THEN
        SELECT coalesce(jsonb_object_agg(cur, totals), '{}'::jsonb) INTO ledger FROM (
            SELECT coalesce(currency, '') AS cur,
                   jsonb_build_object('rows', count(*), 'estimated_cost', coalesce(sum(estimated_cost), 0)::text,
                                      'settled_cost', coalesce(sum(settled_cost), 0)::text) AS totals
            FROM public.cost_ledger GROUP BY 1
        ) s;
    END IF;
    IF to_regclass('public.usage_events') IS NOT NULL THEN
        SELECT coalesce(jsonb_object_agg(m, cnt), '{}'::jsonb) INTO months FROM (
            SELECT to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM') AS m, count(*) AS cnt
            FROM public.usage_events GROUP BY 1
        ) s;
    END IF;
    RETURN jsonb_build_object('tables', tables, 'cost_ledger_by_currency', ledger, 'usage_events_by_month', months);
END
$fn$;
"""

def _seed_sql() -> str:
    rows = []
    for code, description in INITIAL_RESOURCE_KINDS:
        definition = (
            "jsonb_build_object('description', '" + description + "', 'source', "
            "'SAI-MS v1.2.0-rc.3 plan section 25.2 initial resource kinds')"
        )
        rows.append(f"('RESOURCE_KIND', '{code}', 1, 'PROPOSED', {definition}, '{INITIAL_PROPOSER}')")
    return (
        "INSERT INTO public.resource_registry_entries (registry_kind, code, version_no, status, definition_json, "
        "proposed_by) VALUES " + ", ".join(rows) + ";\n"
        f"UPDATE public.resource_registry_entries SET status = 'ACTIVE', approved_by = '{INITIAL_APPROVER}' "
        f"WHERE registry_kind = 'RESOURCE_KIND' AND version_no = 1 AND proposed_by = '{INITIAL_PROPOSER}';\n"
    )


def upgrade() -> None:
    op.execute(SNAPSHOT_FUNCTION_TEMPLATE.replace("__PLATFORM_TABLES__", PLATFORM_TABLES_SQL))
    op.execute(REGISTRY)
    op.execute(PRIVILEGE_GUARD)
    op.execute(_seed_sql())
    op.execute(REFERENCE_CHECK)
    op.execute(EXTENSIONS)


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_api_keys_resource_kind ON public.api_keys")
    op.execute("DROP TRIGGER trg_ai_accounts_resource_kind ON public.ai_accounts")
    op.execute(
        "ALTER TABLE public.api_keys DROP CONSTRAINT api_keys_ai_account_id_fkey_tenant, "
        "DROP COLUMN resource_kind_version, DROP COLUMN resource_kind_code, DROP COLUMN attribution_capability, "
        "DROP COLUMN ai_account_id"
    )
    op.execute(
        "ALTER TABLE public.ai_account_access_grants DROP COLUMN valid_to, DROP COLUMN valid_from, "
        "DROP COLUMN is_named_seat, DROP COLUMN subject_type"
    )
    op.execute(
        "ALTER TABLE public.ai_accounts DROP COLUMN attribution_capability, DROP COLUMN payer_subject, "
        "DROP COLUMN owner_subject, DROP COLUMN pool_kind, DROP COLUMN resource_kind_version, "
        "DROP COLUMN resource_kind_code"
    )
    op.execute("DROP FUNCTION public.resource_kind_reference_check()")
    op.execute("DROP FUNCTION public.registry_active_entries(text)")
    # the guard refuses TRUNCATE and DELETE; dropping the table is the downgrade's own step
    op.execute("DROP TABLE public.resource_registry_entries")
    op.execute("DROP FUNCTION public.resource_registry_guard()")
    op.execute(SNAPSHOT_FUNCTION_TEMPLATE.replace("__PLATFORM_TABLES__", PREVIOUS_PLATFORM_TABLES_SQL))
