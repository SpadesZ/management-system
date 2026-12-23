# File Path: backend/alembic/versions/eb2e5c8d3a12_m1_audit_aa_registry_and_subjects.py
# Timestamp: 2026-12-23T14:00:00+08:00
# Version: v0.1

r"""M1 audit AA F3, F4, F5 and F7 (MS-D151..MS-D154): registry verification, Unicode-aware blank and identity
checks, approval times, subjects of the tenant's own

SAI-MS v1.2.0-rc.3 plan section 25.3 "受控登記" (提出者不可核准自己的項目; 語意改變就發新 version_no，舊版本不改;
implementation_ref for pricing strategies), 25.2 / 25.3 "擴充既有表" (ai_accounts owner_subject, payer_subject;
ai_account_access_grants subject_type), appendix P P6.10 (no cross-tenant reference). A new revision; no
historical revision is edited (e8b1d4f0a789 is pushed).

1. F4 (auditor AA): the blank checks of e8b1d4f0a789 used btrim(), which removes ASCII spaces only: an approver
   "alice" followed by a tab, a no-break space or a zero-width space approved alice's own entry, and a tab alone was
   accepted as implementation_ref, as a meter dimension's unit and as owner_subject.
   ms_text_normalized(text): Default_Ignorable_Code_Point characters removed, every run of White_Space characters
   (Unicode PropList) made one ASCII space, leading and trailing space removed, lower case. ms_text_is_blank(text):
   nothing is left. Both IMMUTABLE (used in CHECK constraints); the database must be UTF8 (refused otherwise).
   New CHECK constraints (validated, the existing rows included): proposer and approver not blank; approver and
   proposer differ after the same normalisation; implementation_ref, a meter dimension's unit, owner_subject and
   payer_subject not blank. Two textual names of one person remain possible (docs/M1_Plan.md O38, platform
   identity MS-BE-027).
2. F5 (auditor AA, mutants MA and MB): approved_at >= proposed_at (CHECK). The trigger of e8b1d4f0a789 already
   sets proposed_at and approved_at to now(); the CHECK also holds where that trigger does not run.
3. F3 (auditor AA): the registry's "never changes, never removed" rules are a trigger, which a superuser with
   session_replication_role = replica, or the owner with ALTER TABLE ... DISABLE TRIGGER, can switch off (the
   documents claimed they held for the superuser as well; corrected in docs/M1_Plan.md 4g). Nothing recomputed
   definition_hash afterwards. resource_registry_verify() (SECURITY DEFINER, read only, EXECUTE for ms_maintenance;
   python -m app.maintenance calls it and exits 1 on a finding) reports entries whose definition_hash is not the
   SHA-256 of definition_json, entries that break an approval rule, and initial resource kinds of e8b1d4f0a789
   that are missing or no longer as seeded. It detects, it cannot prevent: whoever can disable the trigger can
   also change the function (separating the registry owner from the migrator is MS-BE-027).
4. F7 (auditor AA): owner_subject and payer_subject took "TENANT:<another tenant>" and "USER:<a user of another
   tenant>". Their format is open (O37); as far as the spec allows: a subject of the form TENANT[:<uuid>],
   USER:<id> or DEPARTMENT:<id> (any case, after ms_text_normalized) must be the row's own tenant, or a user or a
   department of the row's tenant (23503, the same answer for another tenant's id and for no such id). Any other
   form is left to O37. A grant with subject_type SERVICE_ACCOUNT may not name a user (CHECK); user_id is NOT NULL
   (M0 schema), so no SERVICE_ACCOUNT grant can be written until O37 gives the service account its subject.

Revision ID: eb2e5c8d3a12
Revises: ea1d4b7c2f01
Create Date: 2026-12-23 14:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

revision: str = "eb2e5c8d3a12"
down_revision: Union[str, None] = "ea1d4b7c2f01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The platform tables as of this revision (app/db/tenancy.PLATFORM_TABLES): unchanged from e9c2f5a1b890.
PLATFORM_TABLES_SQL = (
    "ARRAY['alembic_version', 'tenants', 'platform_audit_logs', 'tenant_migration_snapshots', "
    "'tenant_backfill_progress', 'resource_registry_entries']"
)

# Unicode PropList White_Space and DerivedCoreProperties Default_Ignorable_Code_Point (Unicode 15.1), as regular
# expression bracket contents (PostgreSQL ARE \u / \U escapes).
WHITE_SPACE = r"\u0009-\u000D\u0020\u0085\u00A0\u1680\u2000-\u200A\u2028\u2029\u202F\u205F\u3000"
DEFAULT_IGNORABLE = (
    r"\u00AD\u034F\u061C\u115F\u1160\u17B4\u17B5\u180B-\u180F\u200B-\u200F\u202A-\u202E\u2060-\u206F\u3164"
    r"\uFE00-\uFE0F\uFEFF\uFFA0\uFFF0-\uFFF8\U0001BCA0-\U0001BCA3\U0001D173-\U0001D17A\U000E0000-\U000E0FFF"
)

ENCODING_GUARD = """
DO $$
BEGIN
    IF pg_catalog.getdatabaseencoding() <> 'UTF8' THEN
        RAISE EXCEPTION 'Refusing to migrate: the database encoding is %, the Unicode checks of revision '
            'eb2e5c8d3a12 need UTF8. Nothing was changed.', pg_catalog.getdatabaseencoding();
    END IF;
END $$;
"""

TEXT_FUNCTIONS = f"""
CREATE FUNCTION public.ms_text_normalized(p text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $fn$
    SELECT lower(btrim(regexp_replace(regexp_replace(p, '[{DEFAULT_IGNORABLE}]', '', 'g'),
                                      '[{WHITE_SPACE}]+', ' ', 'g'), ' '))
$fn$;
COMMENT ON FUNCTION public.ms_text_normalized(text) IS
    'M1 audit AA F4: Default_Ignorable removed, White_Space runs to one space, trimmed, lower case';
CREATE FUNCTION public.ms_text_is_blank(p text) RETURNS boolean
LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $fn$
    SELECT public.ms_text_normalized(p) = ''
$fn$;
COMMENT ON FUNCTION public.ms_text_is_blank(text) IS
    'M1 audit AA F4: true when nothing but White_Space and Default_Ignorable characters is left';
"""

CONSTRAINTS = """
ALTER TABLE public.resource_registry_entries
    ADD CONSTRAINT ck_registry_proposer_not_blank_unicode CHECK (NOT public.ms_text_is_blank(proposed_by)),
    ADD CONSTRAINT ck_registry_approver_not_blank_unicode
        CHECK (approved_by IS NULL OR NOT public.ms_text_is_blank(approved_by)),
    ADD CONSTRAINT ck_registry_not_self_approved_normalized
        CHECK (approved_by IS NULL OR public.ms_text_normalized(approved_by) <> public.ms_text_normalized(proposed_by)),
    ADD CONSTRAINT ck_registry_implementation_ref_not_blank_unicode
        CHECK (implementation_ref IS NULL OR NOT public.ms_text_is_blank(implementation_ref)),
    ADD CONSTRAINT ck_registry_meter_unit_not_blank_unicode
        CHECK (registry_kind <> 'METER_DIMENSION'
               OR coalesce(NOT public.ms_text_is_blank(definition_json->>'unit'), false)),
    ADD CONSTRAINT ck_registry_approved_after_proposed CHECK (approved_at IS NULL OR approved_at >= proposed_at);
ALTER TABLE public.ai_accounts
    ADD CONSTRAINT ck_ai_accounts_subjects_not_blank_unicode
        CHECK ((owner_subject IS NULL OR NOT public.ms_text_is_blank(owner_subject))
               AND (payer_subject IS NULL OR NOT public.ms_text_is_blank(payer_subject)));
ALTER TABLE public.ai_account_access_grants
    ADD CONSTRAINT ck_ai_account_access_grants_service_account_subject
        CHECK (subject_type <> 'SERVICE_ACCOUNT' OR user_id IS NULL);
"""

# Not SECURITY DEFINER: the lookups run as the writer, with an explicit tenant predicate (a superuser) and under the
# tenant policy (a runtime role, whose row must be of its transaction's tenant anyway).
SUBJECT_CHECK = r"""
CREATE FUNCTION public.ai_account_subject_check() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $fn$
DECLARE
    column_name text;
    subject text;
    n text;
    ref text;
    ok boolean;
BEGIN
    FOREACH column_name IN ARRAY ARRAY['owner_subject', 'payer_subject'] LOOP
        subject := CASE column_name WHEN 'owner_subject' THEN NEW.owner_subject ELSE NEW.payer_subject END;
        CONTINUE WHEN subject IS NULL;
        n := public.ms_text_normalized(subject);
        IF n ~ '^tenant( ?:|$)' THEN
            ref := btrim(regexp_replace(n, '^tenant ?:?', ''));
            ok := ref = '' OR ref = NEW.tenant_id::text;
        ELSIF n ~ '^user ?:' THEN
            ref := btrim(regexp_replace(n, '^user ?:', ''));
            ok := ref ~ '^[0-9]{1,18}$' AND EXISTS (SELECT 1 FROM public.users u
                                                   WHERE u.tenant_id = NEW.tenant_id AND u.id = ref::bigint);
        ELSIF n ~ '^department ?:' THEN
            ref := btrim(regexp_replace(n, '^department ?:', ''));
            ok := ref ~ '^[0-9]{1,18}$' AND EXISTS (SELECT 1 FROM public.departments d
                                                   WHERE d.tenant_id = NEW.tenant_id AND d.id = ref::bigint);
        ELSE
            ok := true;  -- another form: docs/M1_Plan.md O37
        END IF;
        IF NOT ok THEN
            RAISE EXCEPTION 'ai_accounts.%: % is not a subject of this tenant (M1 audit AA F7)', column_name, subject
                USING ERRCODE = 'foreign_key_violation';
        END IF;
    END LOOP;
    RETURN NEW;
END
$fn$;
REVOKE ALL ON FUNCTION public.ai_account_subject_check() FROM PUBLIC;
CREATE TRIGGER trg_ai_accounts_subjects BEFORE INSERT OR UPDATE OF owner_subject, payer_subject, tenant_id
    ON public.ai_accounts FOR EACH ROW EXECUTE FUNCTION public.ai_account_subject_check();
"""

# The six initial resource kinds as e8b1d4f0a789 seeded them (its INITIAL_RESOURCE_KINDS, proposer and approver).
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


def _initial_values_sql() -> str:
    return ", ".join(
        f"('{code}', jsonb_build_object('description', '{description}', 'source', "
        "'SAI-MS v1.2.0-rc.3 plan section 25.2 initial resource kinds'))"
        for code, description in INITIAL_RESOURCE_KINDS
    )


VERIFY_FUNCTION = f"""
CREATE FUNCTION public.resource_registry_verify() RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $fn$
    WITH initial(code, definition_json) AS (VALUES {_initial_values_sql()}),
    hash AS (
        SELECT coalesce(jsonb_agg(id ORDER BY id), '[]'::jsonb) AS ids FROM public.resource_registry_entries
        WHERE definition_hash IS DISTINCT FROM encode(sha256(convert_to(definition_json::text, 'UTF8')), 'hex')
    ), rules AS (
        SELECT coalesce(jsonb_agg(id ORDER BY id), '[]'::jsonb) AS ids FROM public.resource_registry_entries
        WHERE (status = 'PROPOSED') IS DISTINCT FROM (approved_by IS NULL)
           OR (approved_by IS NULL) IS DISTINCT FROM (approved_at IS NULL)
           OR public.ms_text_normalized(approved_by) = public.ms_text_normalized(proposed_by)
           OR approved_at < proposed_at
           OR status NOT IN ('PROPOSED', 'ACTIVE', 'DEPRECATED')
    ), seeded AS (
        SELECT coalesce(jsonb_agg(i.code ORDER BY i.code), '[]'::jsonb) AS codes FROM initial i
        WHERE NOT EXISTS (
            SELECT 1 FROM public.resource_registry_entries r
            WHERE r.registry_kind = 'RESOURCE_KIND' AND r.code = i.code AND r.version_no = 1
              AND r.status IN ('ACTIVE', 'DEPRECATED') AND r.definition_json = i.definition_json
              AND r.proposed_by = '{INITIAL_PROPOSER}' AND r.approved_by = '{INITIAL_APPROVER}'
              AND r.implementation_ref IS NULL)
    )
    SELECT jsonb_build_object(
        'entries', (SELECT count(*) FROM public.resource_registry_entries),
        'hash_mismatch', hash.ids, 'rule_violations', rules.ids, 'initial_missing_or_changed', seeded.codes,
        'ok', hash.ids = '[]'::jsonb AND rules.ids = '[]'::jsonb AND seeded.codes = '[]'::jsonb)
    FROM hash, rules, seeded
$fn$;
COMMENT ON FUNCTION public.resource_registry_verify() IS
    'M1 audit AA F3: recomputes definition_hash of every registry entry, checks the approval rules and the initial '
    'resource kinds; read only';
REVOKE ALL ON FUNCTION public.resource_registry_verify() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.resource_registry_verify() TO ms_maintenance;
"""


def upgrade() -> None:
    op.execute(ENCODING_GUARD)
    op.execute(TEXT_FUNCTIONS)
    op.execute(CONSTRAINTS)
    op.execute(SUBJECT_CHECK)
    op.execute(VERIFY_FUNCTION)


def downgrade() -> None:
    op.execute("DROP FUNCTION public.resource_registry_verify()")
    op.execute("DROP TRIGGER trg_ai_accounts_subjects ON public.ai_accounts")
    op.execute("DROP FUNCTION public.ai_account_subject_check()")
    op.execute("ALTER TABLE public.ai_account_access_grants "
               "DROP CONSTRAINT ck_ai_account_access_grants_service_account_subject")
    op.execute("ALTER TABLE public.ai_accounts DROP CONSTRAINT ck_ai_accounts_subjects_not_blank_unicode")
    op.execute(
        "ALTER TABLE public.resource_registry_entries "
        "DROP CONSTRAINT ck_registry_approved_after_proposed, "
        "DROP CONSTRAINT ck_registry_meter_unit_not_blank_unicode, "
        "DROP CONSTRAINT ck_registry_implementation_ref_not_blank_unicode, "
        "DROP CONSTRAINT ck_registry_not_self_approved_normalized, "
        "DROP CONSTRAINT ck_registry_approver_not_blank_unicode, "
        "DROP CONSTRAINT ck_registry_proposer_not_blank_unicode"
    )
    op.execute("DROP FUNCTION public.ms_text_is_blank(text)")
    op.execute("DROP FUNCTION public.ms_text_normalized(text)")
