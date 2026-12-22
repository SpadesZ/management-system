# File Path: backend/alembic/versions/e7a0c3d8b567_m1_usage_attribution_status.py
# Timestamp: 2026-12-22T20:00:00+08:00
# Version: v0.1

"""M1 S7: usage attribution (MS-D30), recording actor and the historical classification (plan section 25.4)

SAI-MS v1.2.0-rc.3, plan section 25.3 "擴充既有表" (resource_usage_events: recording_actor_id, attribution_status
VERIFIED / REPORTED / UNKNOWN / LEGACY_UNVERIFIED; actor_user_id no longer defaults to the importer) and section 25.4
"MS-D30 修正與歷史資料遷移" steps 1-4. Invariant 25.1-4: unknown attribution stays unknown. A new revision; no
historical revision is edited.

1. Columns: recording_actor_id (who recorded the event; composite tenant foreign key to users, like every other
   reference between tenant tables, revision e4d7f0a5e234) and attribution_status (NOT NULL after step 2).
2. Historical classification (25.4 step 2), per tenant (the owner is under FORCE ROW LEVEL SECURITY, so each tenant
   is classified in its own app.tenant_id; the earlier value of the setting is restored afterwards):
   - the recorder is the actor of the event's audit row RESOURCE_USAGE_EVENT_CREATE (audit_logs.resource_id = the
     event id; the earliest row if there were several);
   - actor_user_id NULL -> UNKNOWN (no attribution information);
   - actor_user_id differs from the recorder -> REPORTED (an ADMIN / FINANCE named the user: before this revision
     only those two roles could set actor_user_id, every other caller got 403);
   - actor_user_id equals the recorder -> LEGACY_UNVERIFIED (named or defaulted cannot be told apart);
   - no audit row, or an audit row without an actor -> LEGACY_UNVERIFIED and recording_actor_id NULL. The spec
     names only the two cases with an audit row; this is the stricter reading (the row never counts as reported),
     docs/M1_Plan.md Owner question O32.
   No row is deleted and actor_user_id keeps its value (25.4 step 3: kept for audit).
3. Constraints (invariant 25.1-4 in the database): attribution_status is one of the four values; UNKNOWN exactly
   when actor_user_id is NULL (a row without a user cannot claim an attribution, a row with one cannot hide it as
   unknown); REPORTED needs its recorder. recording_actor_id is required for every row written or updated from now
   on (CHECK ... NOT VALID: PostgreSQL applies it to new and updated rows and leaves the rows classified in step 2
   unchecked, whose recorder the audit log may not show).
4. Count report (25.4 step 4, "交 Owner 檢查"): public.usage_attribution_counts() counts, for the transaction's
   tenant, rows, total_tokens and exact estimated_cost_usd sums per currency for each of the four states (zero
   included). Before and after the classification the rows and the per-currency totals of each tenant must be equal
   (nothing lost, nothing double counted), otherwise "Refusing to migrate" and nothing is committed. The report of
   every tenant is stored with its SHA-256 in tenant_migration_snapshots (revision e7a0c3d8b567), a platform table
   no runtime role can read; `python -m app.cli attribution-report` prints it next to a recount.

Everything is SQL, so `alembic upgrade --sql` gives the same result as an online upgrade.

Revision ID: e7a0c3d8b567
Revises: e6f9b2c7a456
Create Date: 2026-12-22 20:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

revision: str = "e7a0c3d8b567"
down_revision: Union[str, None] = "e6f9b2c7a456"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STATUSES_SQL = "ARRAY['VERIFIED', 'REPORTED', 'UNKNOWN', 'LEGACY_UNVERIFIED']"
# The same platform tables as app/db/tenancy.PLATFORM_TABLES and the earlier M1 revisions. The count report holds
# per-tenant figures, so it may only go to a platform table that no runtime role can read (checked before writing).
PLATFORM_TABLES_SQL = (
    "ARRAY['alembic_version', 'tenants', 'platform_audit_logs', 'tenant_migration_snapshots', "
    "'tenant_backfill_progress']"
)
REPORT_TABLE_GUARD = f"""
DO $$
DECLARE r text;
BEGIN
    IF NOT ('tenant_migration_snapshots' = ANY ({PLATFORM_TABLES_SQL})) THEN
        RAISE EXCEPTION 'Refusing to migrate: tenant_migration_snapshots is not a platform table';
    END IF;
    FOREACH r IN ARRAY ARRAY['ms_app', 'ms_worker', 'ms_maintenance', 'ms_platform'] LOOP
        IF has_table_privilege(r, 'public.tenant_migration_snapshots', 'SELECT, INSERT, UPDATE, DELETE') THEN
            RAISE EXCEPTION 'Refusing to migrate: role % has a privilege on tenant_migration_snapshots, where the '
                'MS-D30 count report (per-tenant figures) would be written. Nothing was changed.', r;
        END IF;
    END LOOP;
END $$;
"""

# The new foreign key is validated by a query that a non-superuser table owner runs under FORCE ROW LEVEL SECURITY,
# where the policy needs app.tenant_id. The column was added NULL in every row a moment before, so there is nothing
# to validate whatever the tenant: the setting is the nil UUID (no tenant) for that statement only, then restored.
COLUMNS = """
ALTER TABLE public.resource_usage_events ADD COLUMN recording_actor_id bigint;
ALTER TABLE public.resource_usage_events ADD COLUMN attribution_status varchar(32);
DO $$
DECLARE prior text := current_setting('app.tenant_id', true);
BEGIN
    PERFORM set_config('app.tenant_id', '00000000-0000-0000-0000-000000000000', true);
    ALTER TABLE public.resource_usage_events ADD CONSTRAINT resource_usage_events_recording_actor_id_fkey_tenant
        FOREIGN KEY (tenant_id, recording_actor_id) REFERENCES public.users (tenant_id, id);
    PERFORM set_config('app.tenant_id', coalesce(prior, ''), true);
END $$;
CREATE INDEX ix_resource_usage_events_tenant_recording_actor
    ON public.resource_usage_events (tenant_id, recording_actor_id);
COMMENT ON COLUMN public.resource_usage_events.recording_actor_id IS
    'Who recorded the event (plan 25.4: recorder, not the user of the resource)';
COMMENT ON COLUMN public.resource_usage_events.attribution_status IS
    'Plan 25.4: VERIFIED, REPORTED, UNKNOWN, LEGACY_UNVERIFIED; only VERIFIED rows are personal measured usage';
"""

COUNTS_FUNCTION = f"""
CREATE FUNCTION public.usage_attribution_counts() RETURNS jsonb
LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $fn$
    WITH per AS (
        SELECT attribution_status AS status, currency, count(*) AS n, sum(total_tokens) AS tokens,
               sum(estimated_cost_usd) AS amount
        FROM public.resource_usage_events GROUP BY 1, 2
    ), by_status AS (
        SELECT status, sum(n) AS n, sum(tokens) AS tokens,
               jsonb_object_agg(currency, amount::text ORDER BY currency) AS amounts
        FROM per GROUP BY 1
    ), totals AS (
        SELECT currency, sum(amount) AS amount FROM per GROUP BY 1
    )
    SELECT jsonb_build_object(
        'rows', (SELECT count(*) FROM public.resource_usage_events),
        'estimated_cost_by_currency',
            (SELECT coalesce(jsonb_object_agg(currency, amount::text ORDER BY currency), '{{}}'::jsonb) FROM totals),
        'recorder_known', (SELECT count(*) FROM public.resource_usage_events WHERE recording_actor_id IS NOT NULL),
        'unclassified', (SELECT count(*) FROM public.resource_usage_events WHERE attribution_status IS NULL),
        'by_status', (
            SELECT jsonb_object_agg(s.status, jsonb_build_object(
                       'rows', coalesce(b.n, 0), 'total_tokens', coalesce(b.tokens, 0),
                       'estimated_cost_by_currency', coalesce(b.amounts, '{{}}'::jsonb)) ORDER BY s.status)
            FROM unnest({STATUSES_SQL}) s(status) LEFT JOIN by_status b ON b.status = s.status)
    )
$fn$;
REVOKE ALL ON FUNCTION public.usage_attribution_counts() FROM PUBLIC;
"""

CLASSIFY = f"""
DO $$
DECLARE
    t record;
    prior text := current_setting('app.tenant_id', true);
    before_rows bigint;
    before_totals jsonb;
    after jsonb;
    summed numeric;
    c record;
    report jsonb := '{{}}'::jsonb;
BEGIN
    FOR t IN SELECT id FROM public.tenants ORDER BY id LOOP
        PERFORM set_config('app.tenant_id', t.id::text, true);
        SELECT count(*) INTO before_rows FROM public.resource_usage_events;
        SELECT coalesce(jsonb_object_agg(currency, amount::text), '{{}}'::jsonb) INTO before_totals
          FROM (SELECT currency, sum(estimated_cost_usd) AS amount FROM public.resource_usage_events GROUP BY 1) x;

        UPDATE public.resource_usage_events e SET recording_actor_id = rec.actor_user_id
          FROM (SELECT DISTINCT ON (a.resource_id) a.resource_id, a.actor_user_id
                  FROM public.audit_logs a
                 WHERE a.action = 'RESOURCE_USAGE_EVENT_CREATE' AND a.resource_type = 'resource_usage_events'
                 ORDER BY a.resource_id, a.id) rec
         WHERE rec.resource_id = e.id::text;
        UPDATE public.resource_usage_events SET attribution_status = CASE
            WHEN actor_user_id IS NULL THEN 'UNKNOWN'
            WHEN recording_actor_id IS NOT NULL AND recording_actor_id <> actor_user_id THEN 'REPORTED'
            ELSE 'LEGACY_UNVERIFIED' END;

        after := public.usage_attribution_counts();
        IF (after->>'rows')::bigint <> before_rows OR (after->>'unclassified')::bigint <> 0
           OR after->'estimated_cost_by_currency' IS DISTINCT FROM before_totals THEN
            RAISE EXCEPTION 'Refusing to migrate: the attribution classification of tenant % changed the rows or '
                'totals of resource_usage_events (before % rows %, after %). Nothing was changed.',
                t.id, before_rows, before_totals, after;
        END IF;
        FOR c IN SELECT key AS currency, value AS total FROM jsonb_each_text(before_totals) LOOP
            SELECT coalesce(sum((s.value->'estimated_cost_by_currency'->>c.currency)::numeric), 0) INTO summed
              FROM jsonb_each(after->'by_status') s;
            IF summed <> c.total::numeric THEN
                RAISE EXCEPTION 'Refusing to migrate: tenant %, currency %: the states add up to %, the table to %. '
                    'Nothing was changed.', t.id, c.currency, summed, c.total;
            END IF;
        END LOOP;
        IF (SELECT sum((s.value->>'rows')::bigint) FROM jsonb_each(after->'by_status') s) <> before_rows THEN
            RAISE EXCEPTION 'Refusing to migrate: tenant %: the states do not add up to % rows. Nothing was changed.',
                t.id, before_rows;
        END IF;
        report := report || jsonb_build_object(t.id::text, after - 'unclassified');
    END LOOP;
    PERFORM set_config('app.tenant_id', coalesce(prior, ''), true);

    INSERT INTO public.tenant_migration_snapshots (revision, snapshot, sha256)
    SELECT 'e7a0c3d8b567', s, encode(sha256(convert_to(s::text, 'UTF8')), 'hex')
      FROM (SELECT jsonb_build_object(
                'report', 'MS-D30 attribution classification (plan 25.4 step 4)',
                'rule', 'actor NULL: UNKNOWN; actor differs from the audit log recorder: REPORTED; otherwise '
                        'LEGACY_UNVERIFIED',
                'tenants', report) AS s) x;
END $$;
"""

CONSTRAINTS = f"""
ALTER TABLE public.resource_usage_events ALTER COLUMN attribution_status SET NOT NULL;
ALTER TABLE public.resource_usage_events ADD CONSTRAINT ck_resource_usage_events_attribution_status
    CHECK (attribution_status = ANY ({STATUSES_SQL}));
ALTER TABLE public.resource_usage_events ADD CONSTRAINT ck_resource_usage_events_unknown_iff_no_user
    CHECK ((attribution_status = 'UNKNOWN') = (actor_user_id IS NULL));
ALTER TABLE public.resource_usage_events ADD CONSTRAINT ck_resource_usage_events_reported_has_recorder
    CHECK (attribution_status <> 'REPORTED' OR recording_actor_id IS NOT NULL);
ALTER TABLE public.resource_usage_events ADD CONSTRAINT ck_resource_usage_events_recorder_required
    CHECK (recording_actor_id IS NOT NULL) NOT VALID;
"""


def upgrade() -> None:
    op.execute(REPORT_TABLE_GUARD)
    op.execute(COLUMNS)
    op.execute(COUNTS_FUNCTION)
    op.execute(CLASSIFY)
    op.execute(CONSTRAINTS)


def downgrade() -> None:
    op.execute("DELETE FROM public.tenant_migration_snapshots WHERE revision = 'e7a0c3d8b567'")
    op.execute("DROP FUNCTION public.usage_attribution_counts()")
    op.execute(
        "ALTER TABLE public.resource_usage_events "
        "DROP CONSTRAINT ck_resource_usage_events_recorder_required, "
        "DROP CONSTRAINT ck_resource_usage_events_reported_has_recorder, "
        "DROP CONSTRAINT ck_resource_usage_events_unknown_iff_no_user, "
        "DROP CONSTRAINT ck_resource_usage_events_attribution_status, "
        "DROP CONSTRAINT resource_usage_events_recording_actor_id_fkey_tenant"
    )
    op.execute("DROP INDEX public.ix_resource_usage_events_tenant_recording_actor")
    op.execute(
        "ALTER TABLE public.resource_usage_events DROP COLUMN attribution_status, DROP COLUMN recording_actor_id"
    )
