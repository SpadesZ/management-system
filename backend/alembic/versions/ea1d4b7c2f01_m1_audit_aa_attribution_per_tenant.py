# File Path: backend/alembic/versions/ea1d4b7c2f01_m1_audit_aa_attribution_per_tenant.py
# Timestamp: 2026-12-23T12:00:00+08:00
# Version: v0.1

"""M1 audit AA F2 and F1 (MS-D149, MS-D150): the MS-D30 report per tenant explicitly; runtime roles cannot claim
or rewrite an attribution

SAI-MS v1.2.0-rc.3 plan section 25.4 ("MS-D30 修正與歷史資料遷移" steps 2 and 4: classification by the event's own
audit row; a count report for the Owner), invariant 25.1-4 (unknown attribution stays unknown), appendix P P6.10
(tenant isolation in the database). A new revision; no historical revision is edited (e7a0c3d8b567 is pushed).

F2 (auditor AA): revision e7a0c3d8b567 relies on row-level security alone to keep its per-tenant work apart. A
superuser migrator (docker compose's POSTGRES_USER, the native CI) bypasses row-level security, so with two tenants
its two UPDATEs and its audit-row subquery run over every tenant (an audit row of tenant B with resource_id = an
event id of tenant A is matched to A's event), and usage_attribution_counts() and therefore every tenant's entry
in the stored report count all tenants. A non-superuser table owner (FORCE ROW LEVEL SECURITY) got it right.

1. usage_attribution_counts_scope(p_tenant, p_as_of) counts with explicit predicates (tenant_id = p_tenant, and
   created_at <= p_as_of when given); NULL p_tenant means every tenant the caller can read and is only used below to
   recognise the report of a superuser migrator. usage_attribution_counts(p_tenant uuid) is the operator's function:
   tenant required, explicit predicate, and it sets app.tenant_id to that tenant for its query so that a
   non-superuser owner under FORCE ROW LEVEL SECURITY counts the same rows. The parameterless function of
   e7a0c3d8b567 now counts only the transaction's tenant (app.tenant_id), explicitly, and refuses without one.
   All three: owner only (REVOKE FROM PUBLIC).
2. Re-verification of e7a0c3d8b567, per tenant, every statement tenant-explicit:
   - the stored report must exist once and match its SHA-256;
   - for each tenant, the rows that e7a0c3d8b567 classified (created_at <= the report's taken_at) are recounted.
     The stored entry must equal that tenant's recount (a correct run: owner, or one tenant) or the recount of
     all tenants (the F2 defect: a superuser migrator with several tenants). Anything else (a row, amount or state
     changed since, a forged report) -> "Refusing to migrate", nothing committed. A tenant missing from the report
     must have no such rows;
   - each of those rows is classified again by plan 25.4 step 2 with the tenant's own audit rows only (written up
     to taken_at). A row the F2 defect got wrong (no recorder because the earliest matching audit row was another
     tenant's row without an actor) is corrected; any other difference -> "Refusing to migrate";
   - the rows and the exact per-currency totals of each tenant are recounted straight from the table before and
     after, and must equal each other and the states' sums of the new report (a check that can fail).
   The new report (revision ea1d4b7c2f01, with its SHA-256) holds per tenant the corrected figures at e7a0c3d8b567,
   the figures now, which of the two the stored e7a0c3d8b567 entry matched, and every corrected row (id, from, to),
   so that the downgrade can put them back. The e7a0c3d8b567 report stays as it was (evidence).
   Before writing it, the same guard as e7a0c3d8b567: no runtime role may have a privilege on the report table.
3. F1 (auditor AA): ms_app and ms_worker had UPDATE on every column of resource_usage_events (e5e8a1b6f345), so a
   runtime process could turn REPORTED into VERIFIED, rename the user or recorder, and insert VERIFIED or
   LEGACY_UNVERIFIED rows. The application never updates this table and writes only UNKNOWN or REPORTED.
   - UPDATE on actor_user_id, recording_actor_id and attribution_status is revoked from ms_app and ms_worker (table
     UPDATE revoked, UPDATE granted again on every other column, so SELECT ... FOR UPDATE keeps working);
   - trigger resource_usage_attribution_guard: for every role except the table owner and superusers, an INSERT may
     only carry UNKNOWN or REPORTED (VERIFIED / LEGACY_UNVERIFIED -> 42501; a value outside the four states is left
     to the CHECK constraint, 23514) and an UPDATE may not change the three columns (42501). The owner keeps the
     path for a later, measured VERIFIED writer (M2, a SECURITY DEFINER function it owns).
   Forging the recorder at insert time needs the session identity and stays with the application (auditor AA).

Downgrade: the corrected rows get back their e7a0c3d8b567 values (from the report; refused if a row changed
since), the report row of this revision is deleted, the grants of e5e8a1b6f345 and the functions of e7a0c3d8b567
are restored, the new functions and the trigger are dropped.

Revision ID: ea1d4b7c2f01
Revises: e9c2f5a1b890
Create Date: 2026-12-23 12:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

revision: str = "ea1d4b7c2f01"
down_revision: Union[str, None] = "e9c2f5a1b890"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The platform tables as of this revision (app/db/tenancy.PLATFORM_TABLES): unchanged from e9c2f5a1b890.
PLATFORM_TABLES_SQL = (
    "ARRAY['alembic_version', 'tenants', 'platform_audit_logs', 'tenant_migration_snapshots', "
    "'tenant_backfill_progress', 'resource_registry_entries']"
)
RUNTIME_ROLES_SQL = "ARRAY['ms_app', 'ms_worker', 'ms_maintenance', 'ms_platform']"
STATUSES_SQL = "ARRAY['VERIFIED', 'REPORTED', 'UNKNOWN', 'LEGACY_UNVERIFIED']"
PREVIOUS = "e7a0c3d8b567"
ATTRIBUTION_COLUMNS_SQL = "ARRAY['actor_user_id', 'recording_actor_id', 'attribution_status']"

REPORT_TABLE_GUARD = f"""
DO $$
DECLARE r text;
BEGIN
    IF NOT ('tenant_migration_snapshots' = ANY ({PLATFORM_TABLES_SQL})) THEN
        RAISE EXCEPTION 'Refusing to migrate: tenant_migration_snapshots is not a platform table';
    END IF;
    FOREACH r IN ARRAY {RUNTIME_ROLES_SQL} LOOP
        IF has_table_privilege(r, 'public.tenant_migration_snapshots', 'SELECT, INSERT, UPDATE, DELETE') THEN
            RAISE EXCEPTION 'Refusing to migrate: role % has a privilege on tenant_migration_snapshots, where the '
                'verified MS-D30 report (per-tenant figures) would be written. Nothing was changed.', r;
        END IF;
    END LOOP;
END $$;
"""

# The same figures as e7a0c3d8b567's usage_attribution_counts(), so that its stored report can be compared with a
# recount value for value; every FROM is restricted by explicit predicates.
COUNT_FUNCTIONS = f"""
CREATE FUNCTION public.usage_attribution_counts_scope(p_tenant uuid, p_as_of timestamptz) RETURNS jsonb
LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $fn$
    WITH ev AS (
        SELECT attribution_status, currency, total_tokens, estimated_cost_usd, recording_actor_id
        FROM public.resource_usage_events
        WHERE (p_tenant IS NULL OR tenant_id = p_tenant) AND (p_as_of IS NULL OR created_at <= p_as_of)
    ), per AS (
        SELECT attribution_status AS status, currency, count(*) AS n, sum(total_tokens) AS tokens,
               sum(estimated_cost_usd) AS amount
        FROM ev GROUP BY 1, 2
    ), by_status AS (
        SELECT status, sum(n) AS n, sum(tokens) AS tokens,
               jsonb_object_agg(currency, amount::text ORDER BY currency) AS amounts
        FROM per GROUP BY 1
    ), totals AS (
        SELECT currency, sum(amount) AS amount FROM per GROUP BY 1
    )
    SELECT jsonb_build_object(
        'rows', (SELECT count(*) FROM ev),
        'estimated_cost_by_currency',
            (SELECT coalesce(jsonb_object_agg(currency, amount::text ORDER BY currency), '{{}}'::jsonb) FROM totals),
        'recorder_known', (SELECT count(*) FROM ev WHERE recording_actor_id IS NOT NULL),
        'unclassified', (SELECT count(*) FROM ev WHERE attribution_status IS NULL),
        'by_status', (
            SELECT jsonb_object_agg(s.status, jsonb_build_object(
                       'rows', coalesce(b.n, 0), 'total_tokens', coalesce(b.tokens, 0),
                       'estimated_cost_by_currency', coalesce(b.amounts, '{{}}'::jsonb)) ORDER BY s.status)
            FROM unnest({STATUSES_SQL}) s(status) LEFT JOIN by_status b ON b.status = s.status)
    )
$fn$;
REVOKE ALL ON FUNCTION public.usage_attribution_counts_scope(uuid, timestamptz) FROM PUBLIC;
COMMENT ON FUNCTION public.usage_attribution_counts_scope(uuid, timestamptz) IS
    'M1 audit AA F2: MS-D30 counts with explicit tenant (NULL: every readable tenant) and created_at predicates';

CREATE FUNCTION public.usage_attribution_counts(p_tenant uuid) RETURNS jsonb
LANGUAGE plpgsql VOLATILE SET search_path = pg_catalog, public, pg_temp AS $fn$
DECLARE
    prior text := current_setting('app.tenant_id', true);
    result jsonb;
BEGIN
    IF p_tenant IS NULL THEN
        RAISE EXCEPTION 'usage_attribution_counts: a tenant is required' USING ERRCODE = 'null_value_not_allowed';
    END IF;
    -- explicit predicate for a superuser; the same tenant for row-level security for a non-superuser owner
    PERFORM set_config('app.tenant_id', p_tenant::text, true);
    result := public.usage_attribution_counts_scope(p_tenant, NULL);
    PERFORM set_config('app.tenant_id', coalesce(prior, ''), true);
    RETURN result;
END
$fn$;
REVOKE ALL ON FUNCTION public.usage_attribution_counts(uuid) FROM PUBLIC;
COMMENT ON FUNCTION public.usage_attribution_counts(uuid) IS
    'Plan 25.4 step 4: MS-D30 counts of one tenant (M1 audit AA F2: explicit tenant)';

-- e7a0c3d8b567's function counted whatever row-level security showed (every tenant for a superuser); it keeps its
-- name and privileges (owner only) and counts the transaction's tenant explicitly.
CREATE OR REPLACE FUNCTION public.usage_attribution_counts() RETURNS jsonb
LANGUAGE sql VOLATILE SET search_path = pg_catalog, public, pg_temp AS $fn$
    SELECT public.usage_attribution_counts(nullif(current_setting('app.tenant_id', true), '')::uuid)
$fn$;
"""

# The classification of plan 25.4 step 2 for one tenant (t.id) and the rows e7a0c3d8b567 classified (created_at
# <= e7a0.taken_at), with the tenant's own audit rows only. "fixable": the F2 defect's only silent outcome (the
# earliest matching audit row was another tenant's row without an actor, so no recorder was stored; a row of another
# tenant with an actor made e7a0c3d8b567 fail on the recorder's tenant foreign key, auditor AA).
DERIVED_CTE = """
    WITH rec AS (
        SELECT DISTINCT ON (a.resource_id) a.resource_id, a.actor_user_id
          FROM public.audit_logs a
         WHERE a.tenant_id = t.id AND a.action = 'RESOURCE_USAGE_EVENT_CREATE'
           AND a.resource_type = 'resource_usage_events' AND a.created_at <= e7a0.taken_at
         ORDER BY a.resource_id, a.id
    ), derived AS (
        SELECT e.id, e.recording_actor_id AS stored_recorder, e.attribution_status AS stored_status,
               rec.actor_user_id AS recorder,
               CASE WHEN e.actor_user_id IS NULL THEN 'UNKNOWN'
                    WHEN rec.actor_user_id IS NOT NULL AND rec.actor_user_id <> e.actor_user_id THEN 'REPORTED'
                    ELSE 'LEGACY_UNVERIFIED' END AS status,
               CASE WHEN e.actor_user_id IS NULL THEN 'UNKNOWN' ELSE 'LEGACY_UNVERIFIED' END AS status_without_recorder
          FROM public.resource_usage_events e LEFT JOIN rec ON rec.resource_id = e.id::text
         WHERE e.tenant_id = t.id AND e.created_at <= e7a0.taken_at
    ), judged AS (
        SELECT d.*, (d.stored_recorder, d.stored_status) IS DISTINCT FROM (d.recorder, d.status) AS differs,
               (d.stored_recorder IS NULL AND d.recorder IS NOT NULL
                AND d.stored_status = d.status_without_recorder) AS fixable
          FROM derived d
    )
"""

VERIFY = f"""
DO $$
DECLARE
    prior text := current_setting('app.tenant_id', true);
    e7a0 record;
    n_reports bigint;
    stored jsonb;
    all_before jsonb;
    own_before jsonb;
    own_after jsonb;
    now_counts jsonb;
    verdict text;
    fixed jsonb;
    unexplained bigint;
    t record;
    k text;
    c record;
    direct_before_rows bigint;
    direct_before_totals jsonb;
    direct_after_rows bigint;
    direct_after_totals jsonb;
    summed numeric;
    report jsonb := '{{}}'::jsonb;
BEGIN
    SELECT count(*) INTO n_reports FROM public.tenant_migration_snapshots WHERE revision = '{PREVIOUS}';
    IF n_reports <> 1 THEN
        RAISE EXCEPTION 'Refusing to migrate: expected one MS-D30 report of revision {PREVIOUS}, found %. Nothing '
            'was changed.', n_reports;
    END IF;
    SELECT id, taken_at, snapshot, sha256 INTO e7a0 FROM public.tenant_migration_snapshots
     WHERE revision = '{PREVIOUS}';
    IF e7a0.sha256 IS DISTINCT FROM encode(sha256(convert_to(e7a0.snapshot::text, 'UTF8')), 'hex') THEN
        RAISE EXCEPTION 'Refusing to migrate: the MS-D30 report of revision {PREVIOUS} does not match its SHA-256. '
            'Nothing was changed.';
    END IF;
    stored := coalesce(e7a0.snapshot->'tenants', '{{}}'::jsonb);
    FOR k IN SELECT jsonb_object_keys(stored) LOOP
        IF NOT EXISTS (SELECT 1 FROM public.tenants WHERE id::text = k) THEN
            RAISE EXCEPTION 'Refusing to migrate: the MS-D30 report of revision {PREVIOUS} names tenant %, which '
                'does not exist. Nothing was changed.', k;
        END IF;
    END LOOP;

    -- what a superuser migrator's e7a0c3d8b567 stored for every tenant: the counts of all tenants (a non-superuser
    -- owner reads no row in the nil tenant, so this is all zero for it)
    PERFORM set_config('app.tenant_id', '00000000-0000-0000-0000-000000000000', true);
    all_before := public.usage_attribution_counts_scope(NULL, e7a0.taken_at) - 'unclassified';

    FOR t IN SELECT id FROM public.tenants ORDER BY id LOOP
        PERFORM set_config('app.tenant_id', t.id::text, true);
        own_before := public.usage_attribution_counts_scope(t.id, e7a0.taken_at) - 'unclassified';
        IF stored ? t.id::text THEN
            IF stored->(t.id::text) = own_before THEN
                verdict := 'MATCHES_THE_TENANT';
            ELSIF stored->(t.id::text) = all_before THEN
                verdict := 'COUNTED_ALL_TENANTS';
            ELSE
                RAISE EXCEPTION 'Refusing to migrate: the MS-D30 report of revision {PREVIOUS} for tenant % matches '
                    'neither the recount of that tenant (%) nor of all tenants; a row, amount or state changed '
                    'after the classification, or the report did. Nothing was changed.', t.id, own_before;
            END IF;
        ELSE
            IF (own_before->>'rows')::bigint <> 0 THEN
                RAISE EXCEPTION 'Refusing to migrate: tenant % has % resource usage events from before revision '
                    '{PREVIOUS} but no entry in its MS-D30 report. Nothing was changed.', t.id, own_before->>'rows';
            END IF;
            verdict := 'NOT_IN_THE_REPORT';
        END IF;

        SELECT coalesce(sum(n), 0), coalesce(jsonb_object_agg(currency, amount::text), '{{}}'::jsonb)
          INTO direct_before_rows, direct_before_totals
          FROM (SELECT currency, count(*) AS n, sum(estimated_cost_usd) AS amount FROM public.resource_usage_events
                 WHERE tenant_id = t.id AND created_at <= e7a0.taken_at GROUP BY 1) x;

        {DERIVED_CTE}
        SELECT count(*) FILTER (WHERE differs AND NOT fixable),
               coalesce(jsonb_agg(jsonb_build_object('id', id, 'from', jsonb_build_array(stored_recorder, stored_status),
                                                     'to', jsonb_build_array(recorder, status)) ORDER BY id)
                        FILTER (WHERE differs AND fixable), '[]'::jsonb)
          INTO unexplained, fixed FROM judged;
        IF unexplained <> 0 THEN
            RAISE EXCEPTION 'Refusing to migrate: tenant %: % resource usage events from before revision {PREVIOUS} '
                'have a recorder or state that plan 25.4 step 2 with the tenant''s own audit rows does not give. '
                'Nothing was changed.', t.id, unexplained;
        END IF;
        UPDATE public.resource_usage_events e
           SET recording_actor_id = (f->'to'->>0)::bigint, attribution_status = f->'to'->>1
          FROM jsonb_array_elements(fixed) f
         WHERE e.tenant_id = t.id AND e.id = (f->>'id')::bigint;

        own_after := public.usage_attribution_counts_scope(t.id, e7a0.taken_at) - 'unclassified';
        SELECT coalesce(sum(n), 0), coalesce(jsonb_object_agg(currency, amount::text), '{{}}'::jsonb)
          INTO direct_after_rows, direct_after_totals
          FROM (SELECT currency, count(*) AS n, sum(estimated_cost_usd) AS amount FROM public.resource_usage_events
                 WHERE tenant_id = t.id AND created_at <= e7a0.taken_at GROUP BY 1) x;
        -- conservation, against figures computed straight from the table (not by the count function)
        IF direct_after_rows <> direct_before_rows OR (own_after->>'rows')::bigint <> direct_after_rows
           OR (SELECT coalesce(sum((s.value->>'rows')::bigint), 0) FROM jsonb_each(own_after->'by_status') s)
              <> direct_after_rows THEN
            RAISE EXCEPTION 'Refusing to migrate: tenant %: the rows of resource_usage_events do not add up (table '
                'before %, after %, report %). Nothing was changed.', t.id, direct_before_rows, direct_after_rows,
                own_after->>'rows';
        END IF;
        FOR c IN SELECT coalesce(b.key, a.key) AS currency, b.value AS before_total, a.value AS after_total
                   FROM jsonb_each_text(direct_before_totals) b FULL JOIN jsonb_each_text(direct_after_totals) a
                     ON a.key = b.key LOOP
            SELECT coalesce(sum((s.value->'estimated_cost_by_currency'->>c.currency)::numeric), 0) INTO summed
              FROM jsonb_each(own_after->'by_status') s;
            IF c.before_total IS NULL OR c.after_total IS NULL OR c.before_total::numeric <> c.after_total::numeric
               OR summed <> c.after_total::numeric
               OR (own_after->'estimated_cost_by_currency'->>c.currency)::numeric IS DISTINCT FROM
                  c.after_total::numeric THEN
                RAISE EXCEPTION 'Refusing to migrate: tenant %, currency %: table before %, after %, the states add '
                    'up to %. Nothing was changed.', t.id, c.currency, c.before_total, c.after_total, summed;
            END IF;
        END LOOP;

        now_counts := public.usage_attribution_counts_scope(t.id, NULL) - 'unclassified';
        report := report || jsonb_build_object(t.id::text, jsonb_build_object(
            'at_{PREVIOUS}', own_after, 'now', now_counts, '{PREVIOUS}_report', verdict, 'reclassified', fixed));
    END LOOP;
    PERFORM set_config('app.tenant_id', coalesce(prior, ''), true);

    INSERT INTO public.tenant_migration_snapshots (revision, snapshot, sha256)
    SELECT 'ea1d4b7c2f01', s, encode(sha256(convert_to(s::text, 'UTF8')), 'hex')
      FROM (SELECT jsonb_build_object(
                'report', 'MS-D30 attribution report verified per tenant (plan 25.4 step 4; M1 audit AA F2)',
                'rule', 'per tenant, its own audit rows: actor NULL: UNKNOWN; actor differs from the recorder: '
                        'REPORTED; otherwise LEGACY_UNVERIFIED',
                '{PREVIOUS}', jsonb_build_object('snapshot_id', e7a0.id, 'taken_at', e7a0.taken_at,
                                                  'sha256', e7a0.sha256),
                'tenants', report) AS s) x;
END $$;
"""

ATTRIBUTION_GUARD = f"""
DO $$
DECLARE cols text;
BEGIN
    -- table UPDATE also revokes the column privileges of that kind; then UPDATE on every other column again
    REVOKE UPDATE ON public.resource_usage_events FROM ms_app, ms_worker;
    SELECT string_agg(quote_ident(attname), ', ' ORDER BY attnum) INTO cols
      FROM pg_catalog.pg_attribute
     WHERE attrelid = 'public.resource_usage_events'::regclass AND attnum > 0 AND NOT attisdropped
       AND attname <> ALL ({ATTRIBUTION_COLUMNS_SQL});
    EXECUTE format('GRANT UPDATE (%s) ON public.resource_usage_events TO ms_app, ms_worker', cols);
END $$;

CREATE FUNCTION public.resource_usage_attribution_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $fn$
BEGIN
    -- the table owner (migrations; a later measured writer it owns) and superusers are not restricted
    IF current_user = (SELECT r.rolname FROM pg_catalog.pg_class c JOIN pg_catalog.pg_roles r ON r.oid = c.relowner
                        WHERE c.oid = TG_RELID)
       OR coalesce((SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = current_user), false) THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.attribution_status IN ('VERIFIED', 'LEGACY_UNVERIFIED') THEN
            RAISE EXCEPTION 'resource_usage_events: % may only record UNKNOWN or REPORTED attribution, not % '
                '(plan 25.4; M1 audit AA F1)', current_user, NEW.attribution_status
                USING ERRCODE = 'insufficient_privilege';
        END IF;
    ELSIF (NEW.actor_user_id, NEW.recording_actor_id, NEW.attribution_status)
          IS DISTINCT FROM (OLD.actor_user_id, OLD.recording_actor_id, OLD.attribution_status) THEN
        RAISE EXCEPTION 'resource_usage_events: % may not change the attribution of a recorded event '
            '(plan 25.4; M1 audit AA F1)', current_user USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END
$fn$;
REVOKE ALL ON FUNCTION public.resource_usage_attribution_guard() FROM PUBLIC;
CREATE TRIGGER trg_resource_usage_attribution_guard BEFORE INSERT OR UPDATE ON public.resource_usage_events
    FOR EACH ROW EXECUTE FUNCTION public.resource_usage_attribution_guard();
"""

# e7a0c3d8b567's usage_attribution_counts(), restored by the downgrade (the same text as that revision's).
E7A0_COUNTS_FUNCTION = f"""
CREATE OR REPLACE FUNCTION public.usage_attribution_counts() RETURNS jsonb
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
"""

# The rows this revision corrected get back their e7a0c3d8b567 values (no recorder): the "recorder required" CHECK
# (NOT VALID, e7a0c3d8b567) checks updated rows, so it is dropped and added again NOT VALID around that update.
RESTORE_RECLASSIFIED = """
DO $$
DECLARE
    prior text := current_setting('app.tenant_id', true);
    rep jsonb;
    t record;
    f jsonb;
    n bigint;
    total bigint := 0;
BEGIN
    SELECT snapshot INTO rep FROM public.tenant_migration_snapshots WHERE revision = 'ea1d4b7c2f01'
     ORDER BY id DESC LIMIT 1;
    IF rep IS NULL THEN
        RETURN;
    END IF;
    SELECT coalesce(sum(jsonb_array_length(value->'reclassified')), 0) INTO total FROM jsonb_each(rep->'tenants');
    IF total = 0 THEN
        RETURN;
    END IF;
    ALTER TABLE public.resource_usage_events DROP CONSTRAINT ck_resource_usage_events_recorder_required;
    FOR t IN SELECT key AS id, value FROM jsonb_each(rep->'tenants') LOOP
        PERFORM set_config('app.tenant_id', t.id, true);
        FOR f IN SELECT * FROM jsonb_array_elements(t.value->'reclassified') LOOP
            UPDATE public.resource_usage_events
               SET recording_actor_id = (f->'from'->>0)::bigint, attribution_status = f->'from'->>1
             WHERE tenant_id = t.id::uuid AND id = (f->>'id')::bigint
               AND recording_actor_id IS NOT DISTINCT FROM (f->'to'->>0)::bigint
               AND attribution_status = f->'to'->>1;
            GET DIAGNOSTICS n = ROW_COUNT;
            IF n <> 1 THEN
                RAISE EXCEPTION 'Refusing to downgrade: resource usage event % of tenant % changed after revision '
                    'ea1d4b7c2f01 corrected it. Nothing was changed.', f->>'id', t.id;
            END IF;
        END LOOP;
    END LOOP;
    PERFORM set_config('app.tenant_id', coalesce(prior, ''), true);
    ALTER TABLE public.resource_usage_events ADD CONSTRAINT ck_resource_usage_events_recorder_required
        CHECK (recording_actor_id IS NOT NULL) NOT VALID;
END $$;
"""


def upgrade() -> None:
    op.execute(REPORT_TABLE_GUARD)
    op.execute(COUNT_FUNCTIONS)
    op.execute(VERIFY)
    op.execute(ATTRIBUTION_GUARD)


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_resource_usage_attribution_guard ON public.resource_usage_events")
    op.execute("DROP FUNCTION public.resource_usage_attribution_guard()")
    # the grants of e5e8a1b6f345 (table UPDATE also revokes the column privileges granted above)
    op.execute("REVOKE UPDATE ON public.resource_usage_events FROM ms_app, ms_worker")
    op.execute("GRANT UPDATE ON public.resource_usage_events TO ms_app, ms_worker")
    op.execute(RESTORE_RECLASSIFIED)
    op.execute("DELETE FROM public.tenant_migration_snapshots WHERE revision = 'ea1d4b7c2f01'")
    op.execute(E7A0_COUNTS_FUNCTION)
    op.execute("DROP FUNCTION public.usage_attribution_counts(uuid)")
    op.execute("DROP FUNCTION public.usage_attribution_counts_scope(uuid, timestamptz)")
