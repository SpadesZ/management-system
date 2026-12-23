# File Path: backend/tests/test_m1_registry_live.py
# Timestamp: 2026-12-23T14:00:00+08:00
# Version: v0.2
# M1 S8 on a real PostgreSQL: the controlled registry and the minimal stable resource contract (revision
# e8b1d4f0a789), SAI-MS v1.2.0-rc.3 plan section 25.2 and 25.3 "受控登記", "擴充既有表" (ai_accounts,
# ai_account_access_grants, api_keys), section 25.9 M1.
# - Registry rules hold for every role in ordinary statements, the owner and the superuser included (a superuser with
#   session_replication_role = replica, or the owner after DISABLE TRIGGER, can switch the trigger off: audit AA F3,
#   detected by resource_registry_verify(), tests/test_m1_audit_aa_registry_live.py): inserted PROPOSED only; approved by
#   someone other than the proposer; PROPOSED -> ACTIVE -> DEPRECATED only; an entry never changes and is never
#   removed; the hash is the definition's; meter dimensions carry unit, value_kind and aggregation of the spec;
#   implementation_ref exactly for pricing strategies; one entry per (kind, code, version).
# - Platform table: no runtime role reads or writes it; ms_app and ms_worker see ACTIVE entries only, through
#   registry_active_entries().
# - Tenant rows: a new reference to a resource kind must be an ACTIVE entry; deprecating keeps existing references;
#   the new columns keep their CHECKs; the API key's resource pool is a tenant-scoped reference.
# A scratch database with two tenants (the SI-3 guard lifted, as in the isolation tests), built by the migration job.

import psycopg2
import pytest

from tests import m1_tenant_fixtures as fx

pytestmark = pytest.mark.live

REVISION = "e8b1d4f0a789"
TENANT_B = "6d5f1c0e-3a1b-4c8e-9f00-0000000000b8"
INITIAL = ["API", "COMPUTE", "CREDIT_PACK", "MEDIA", "SEAT_PLAN", "SUBSCRIPTION"]
METER = '{"unit": "image", "value_kind": "COUNT", "aggregation": "SUM"}'


@pytest.fixture(scope="module")
def world():
    with fx.scratch_database("m1s8") as dbname:
        init = fx.run_python(["-m", "app.migrate"],
                             fx.dev_env(fx.superuser_url(dbname), DEFAULT_ADMIN_PASSWORD="ChangeThisPassword!"))
        assert init.returncode == 0, init.stdout[-3000:] + init.stderr[-3000:]
        conn = fx.connect(dbname)
        with conn.cursor() as cur:
            cur.execute("DROP INDEX tenants_si3_single_tenant")
            cur.execute("INSERT INTO tenants (id, name, status) VALUES (%s, 'Tenant B', 'ACTIVE')", (TENANT_B,))
            for offset in (0, 1, 2):
                cur.execute("SELECT public.maint_create_partition((date_trunc('month', now()) - make_interval("
                            "months => %s))::date)", (offset,))
            fx.populate(cur, 2, tag="a", tenant_id=fx.DEFAULT_TENANT_ID)
            fx.populate(cur, 2, tag="b", tenant_id=TENANT_B)
        logins = {}
        managers = []
        for role in ("ms_app", "ms_worker", "ms_maintenance", "ms_platform"):
            manager = fx.runtime_login(role)
            logins[role] = manager.__enter__()
            managers.append(manager)
        try:
            yield {"db": dbname, "conn": conn, "logins": logins}
        finally:
            conn.close()
            for manager in reversed(managers):
                manager.__exit__(None, None, None)


def _sqlstate(world, statement: str, params=(), role: str | None = None, tenant: str | None = fx.DEFAULT_TENANT_ID):
    """Run statement in its own transaction (rolled back); the SQLSTATE of the refusal, or None."""
    if role is None:
        conn = fx.connect(world["db"], autocommit=False)
    else:
        login, password = world["logins"][role]
        conn = fx.connect(world["db"], autocommit=False, user=login, password=password)
    try:
        with conn.cursor() as cur:
            if tenant:
                cur.execute("SELECT set_config('app.tenant_id', %s, true)", (tenant,))
            try:
                cur.execute(statement, params)
            except psycopg2.Error as exc:
                return exc.pgcode
        return None
    finally:
        conn.rollback()
        conn.close()


def _one(world, query: str, params=()):
    with world["conn"].cursor() as cur:
        cur.execute(query, params)
        return cur.fetchall()


def _propose(world, kind: str, code: str, definition: str = "{}", implementation: str | None = None,
             proposer: str = "platform:alice") -> int:
    return _one(world, "INSERT INTO resource_registry_entries (registry_kind, code, version_no, status, definition_json, "
                       "implementation_ref, proposed_by) VALUES (%s, %s, 1, 'PROPOSED', %s::jsonb, %s, %s) RETURNING id",
                (kind, code, definition, implementation, proposer))[0][0]


def test_existing_rows_keep_unknown_values(world):
    """Invariant 25.1-12: nothing in the M0 data says which kind, pool, payer or capability a row has, so the
    migration leaves them NULL; every existing grant is to a user (user_id is NOT NULL), so subject_type is USER.
    Runs first in this module, before the other tests write to these rows."""
    assert _one(world, "SELECT count(*) FROM ai_accounts WHERE resource_kind_code IS NOT NULL OR resource_kind_version "
                       "IS NOT NULL OR pool_kind IS NOT NULL OR owner_subject IS NOT NULL OR payer_subject IS NOT NULL "
                       "OR attribution_capability IS NOT NULL") == [(0,)]
    assert _one(world, "SELECT count(*) FROM api_keys WHERE ai_account_id IS NULL AND (attribution_capability IS NOT "
                       "NULL OR resource_kind_code IS NOT NULL)") == [(0,)]
    assert _one(world, "SELECT count(*), count(*) FILTER (WHERE subject_type = 'USER' AND is_named_seat IS NULL AND "
                       "valid_from IS NULL AND valid_to IS NULL) FROM ai_account_access_grants")[0] == (4, 4)


# --- registry entries -----------------------------------------------------------------------------------------------
def test_the_initial_resource_kinds(world):
    rows = _one(world, "SELECT code, version_no, status, proposed_by, approved_by, approved_at IS NOT NULL, "
                       "definition_hash = encode(sha256(convert_to(definition_json::text, 'UTF8')), 'hex') "
                       "FROM resource_registry_entries WHERE registry_kind = 'RESOURCE_KIND' ORDER BY code")
    assert [row[0] for row in rows] == INITIAL
    for code, version, status, proposer, approver, approved, hashed in rows:
        assert (version, status, approved, hashed) == (1, "ACTIVE", True, True), code
        assert proposer == "spec:SAI-MS v1.2.0-rc.3 plan 25.2" and approver == "owner:plan section 25 approval 2026-12-12"
    assert _one(world, "SELECT count(*) FROM resource_registry_entries WHERE registry_kind <> 'RESOURCE_KIND'") == [(0,)]


@pytest.mark.parametrize("label,statement,params,code", [
    ("inserted active", "INSERT INTO resource_registry_entries (registry_kind, code, version_no, status, definition_json, "
     "proposed_by) VALUES ('RESOURCE_KIND', 'X1', 1, 'ACTIVE', '{}', 'platform:alice')", (), "23514"),
    ("inserted active with an approval of its own", "INSERT INTO resource_registry_entries (registry_kind, code, "
     "version_no, status, definition_json, proposed_by, approved_by, approved_at) VALUES ('RESOURCE_KIND', 'X13', 1, "
     "'ACTIVE', '{}', 'platform:alice', 'platform:bob', now())", (), "23514"),
    ("inserted approved", "INSERT INTO resource_registry_entries (registry_kind, code, version_no, status, definition_json, "
     "proposed_by, approved_by, approved_at) VALUES ('RESOURCE_KIND', 'X2', 1, 'PROPOSED', '{}', 'platform:alice', "
     "'platform:bob', now())", (), "23514"),
    ("a hash that is not the definition's", "INSERT INTO resource_registry_entries (registry_kind, code, version_no, "
     "status, definition_json, definition_hash, proposed_by) VALUES ('RESOURCE_KIND', 'X3', 1, 'PROPOSED', '{}', "
     "repeat('0', 64), 'platform:alice')", (), "23514"),
    ("a duplicate kind, code and version", "INSERT INTO resource_registry_entries (registry_kind, code, version_no, "
     "status, definition_json, proposed_by) VALUES ('RESOURCE_KIND', 'API', 1, 'PROPOSED', '{}', 'platform:alice')",
     (), "23505"),
    ("a kind outside the spec", "INSERT INTO resource_registry_entries (registry_kind, code, version_no, status, "
     "definition_json, proposed_by) VALUES ('ROLE', 'X4', 1, 'PROPOSED', '{}', 'platform:alice')", (), "23514"),
    ("version 0", "INSERT INTO resource_registry_entries (registry_kind, code, version_no, status, definition_json, "
     "proposed_by) VALUES ('RESOURCE_KIND', 'X5', 0, 'PROPOSED', '{}', 'platform:alice')", (), "23514"),
    ("a code with a space", "INSERT INTO resource_registry_entries (registry_kind, code, version_no, status, "
     "definition_json, proposed_by) VALUES ('RESOURCE_KIND', 'X 6', 1, 'PROPOSED', '{}', 'platform:alice')", (), "23514"),
    ("an implementation_ref outside pricing", "INSERT INTO resource_registry_entries (registry_kind, code, version_no, "
     "status, definition_json, implementation_ref, proposed_by) VALUES ('RESOURCE_KIND', 'X7', 1, 'PROPOSED', '{}', "
     "'app.pricing:v1', 'platform:alice')", (), "23514"),
    ("a pricing strategy without its program", "INSERT INTO resource_registry_entries (registry_kind, code, version_no, "
     "status, definition_json, proposed_by) VALUES ('PRICING_STRATEGY', 'X8', 1, 'PROPOSED', '{}', 'platform:alice')",
     (), "23514"),
    ("a meter dimension without a unit", "INSERT INTO resource_registry_entries (registry_kind, code, version_no, "
     "status, definition_json, proposed_by) VALUES ('METER_DIMENSION', 'X9', 1, 'PROPOSED', "
     "'{\"value_kind\": \"COUNT\", \"aggregation\": \"SUM\"}', 'platform:alice')", (), "23514"),
    ("a meter dimension with another aggregation", "INSERT INTO resource_registry_entries (registry_kind, code, "
     "version_no, status, definition_json, proposed_by) VALUES ('METER_DIMENSION', 'X10', 1, 'PROPOSED', "
     "'{\"unit\": \"s\", \"value_kind\": \"DURATION\", \"aggregation\": \"AVG\"}', 'platform:alice')", (), "23514"),
    ("a meter dimension with another value kind", "INSERT INTO resource_registry_entries (registry_kind, code, "
     "version_no, status, definition_json, proposed_by) VALUES ('METER_DIMENSION', 'X11', 1, 'PROPOSED', "
     "'{\"unit\": \"s\", \"value_kind\": \"PERCENT\", \"aggregation\": \"MAX\"}', 'platform:alice')", (), "23514"),
    ("a definition that is not an object", "INSERT INTO resource_registry_entries (registry_kind, code, version_no, "
     "status, definition_json, proposed_by) VALUES ('RESOURCE_KIND', 'X12', 1, 'PROPOSED', '[]', 'platform:alice')",
     (), "23514"),
])
def test_invalid_entries_are_refused_for_the_superuser_too(world, label, statement, params, code):
    assert _sqlstate(world, statement, params, tenant=None) == code, label


def test_the_approval_and_life_cycle_rules(world):
    entry = _propose(world, "METER_DIMENSION", "m1s8_images", METER)
    hashed = _one(world, "SELECT definition_hash = encode(sha256(convert_to(definition_json::text, 'UTF8')), 'hex'), "
                         "status FROM resource_registry_entries WHERE id = %s", (entry,))
    assert hashed == [(True, "PROPOSED")]
    refused = {
        "the proposer approves": "UPDATE resource_registry_entries SET status = 'ACTIVE', approved_by = 'platform:alice' "
                                 "WHERE id = %s",
        "the proposer approves in other letters": "UPDATE resource_registry_entries SET status = 'ACTIVE', "
                                                  "approved_by = ' Platform:Alice ' WHERE id = %s",
        "activated without an approver": "UPDATE resource_registry_entries SET status = 'ACTIVE' WHERE id = %s",
        "deprecated before approval": "UPDATE resource_registry_entries SET status = 'DEPRECATED' WHERE id = %s",
        "approved but left proposed": "UPDATE resource_registry_entries SET approved_by = 'platform:bob', "
                                      "approved_at = now() WHERE id = %s",
    }
    for label, statement in refused.items():
        assert _sqlstate(world, statement, (entry,), tenant=None) == "23514", label
    _one(world, "UPDATE resource_registry_entries SET status = 'ACTIVE', approved_by = 'platform:bob' WHERE id = %s "
                "RETURNING id", (entry,))
    changed = {
        "the definition": "UPDATE resource_registry_entries SET definition_json = "
                          "'{\"unit\": \"image\", \"value_kind\": \"COUNT\", \"aggregation\": \"MAX\"}' WHERE id = %s",
        "the hash": "UPDATE resource_registry_entries SET definition_hash = repeat('1', 64) WHERE id = %s",
        "the version": "UPDATE resource_registry_entries SET version_no = 2 WHERE id = %s",
        "the code": "UPDATE resource_registry_entries SET code = 'm1s8_other' WHERE id = %s",
        "the kind": "UPDATE resource_registry_entries SET registry_kind = 'RESOURCE_KIND' WHERE id = %s",
        "the proposer": "UPDATE resource_registry_entries SET proposed_by = 'platform:carol' WHERE id = %s",
        "the approver": "UPDATE resource_registry_entries SET approved_by = 'platform:carol' WHERE id = %s",
        "back to proposed": "UPDATE resource_registry_entries SET status = 'PROPOSED', approved_by = NULL, "
                            "approved_at = NULL WHERE id = %s",
    }
    for label, statement in changed.items():
        assert _sqlstate(world, statement, (entry,), tenant=None) == "23514", label
    assert _sqlstate(world, "DELETE FROM resource_registry_entries WHERE id = %s", (entry,), tenant=None) == "23000"
    assert _sqlstate(world, "TRUNCATE resource_registry_entries", tenant=None) == "23000"
    _one(world, "UPDATE resource_registry_entries SET status = 'DEPRECATED' WHERE id = %s RETURNING id", (entry,))
    assert _sqlstate(world, "UPDATE resource_registry_entries SET status = 'ACTIVE' WHERE id = %s", (entry,),
                     tenant=None) == "23514"
    # semantics change -> a new version, the old one unchanged
    newer = _one(world, "INSERT INTO resource_registry_entries (registry_kind, code, version_no, status, definition_json, "
                        "proposed_by) VALUES ('METER_DIMENSION', 'm1s8_images', 2, 'PROPOSED', "
                        "'{\"unit\": \"image\", \"value_kind\": \"COUNT\", \"aggregation\": \"MAX\"}', 'platform:alice') "
                        "RETURNING id")[0][0]
    assert newer != entry


def test_runtime_roles_cannot_touch_the_registry_and_see_only_active_entries(world):
    proposed = _propose(world, "RESOURCE_KIND", "M1S8_PROPOSED")
    for role in ("ms_app", "ms_worker", "ms_maintenance", "ms_platform"):
        for statement in (
            "SELECT count(*) FROM resource_registry_entries",
            "INSERT INTO resource_registry_entries (registry_kind, code, version_no, status, definition_json, "
            "proposed_by) VALUES ('RESOURCE_KIND', 'M1S8_ROLE', 1, 'PROPOSED', '{}', 'tenant:admin')",
            "UPDATE resource_registry_entries SET status = 'ACTIVE', approved_by = 'tenant:admin'",
            "DELETE FROM resource_registry_entries",
        ):
            assert _sqlstate(world, statement, role=role) == "42501", (role, statement)
        selectable = _sqlstate(world, "SELECT * FROM public.registry_active_entries('RESOURCE_KIND')", role=role)
        assert selectable == (None if role in ("ms_app", "ms_worker") else "42501"), role
    login, password = world["logins"]["ms_app"]
    conn = fx.connect(world["db"], user=login, password=password)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT code, version_no FROM public.registry_active_entries('RESOURCE_KIND')")
            seen = cur.fetchall()
    finally:
        conn.close()
    assert ("M1S8_PROPOSED", 1) not in seen
    assert {code for code, _version in seen} >= set(INITIAL)
    assert _one(world, "SELECT status FROM resource_registry_entries WHERE id = %s", (proposed,)) == [("PROPOSED",)]


# --- tenant rows referencing the registry ---------------------------------------------------------------------------
def test_a_new_reference_needs_an_active_resource_kind_and_deprecation_keeps_old_ones(world):
    account = _one(world, "SELECT min(id) FROM ai_accounts WHERE tenant_id = %s", (fx.DEFAULT_TENANT_ID,))[0][0]
    key = _one(world, "SELECT min(id) FROM api_keys WHERE tenant_id = %s", (fx.DEFAULT_TENANT_ID,))[0][0]
    set_kind = "UPDATE {} SET resource_kind_code = %s, resource_kind_version = %s WHERE id = %s"
    for table, row in (("ai_accounts", account), ("api_keys", key)):
        assert _sqlstate(world, set_kind.format(table), ("SUBSCRIPTION", 1, row), role="ms_app") is None, table
        assert _sqlstate(world, set_kind.format(table), ("SUBSCRIPTION", 2, row), role="ms_app") == "23503", table
        assert _sqlstate(world, set_kind.format(table), ("NO_SUCH_KIND", 1, row), role="ms_app") == "23503", table
        assert _sqlstate(world, set_kind.format(table), ("SUBSCRIPTION", None, row), role="ms_app") == "23514", table
    proposed = _propose(world, "RESOURCE_KIND", "M1S8_LATER")
    assert _sqlstate(world, set_kind.format("ai_accounts"), ("M1S8_LATER", 1, account), role="ms_app") == "23503"
    # a meter dimension is not a resource kind, even when ACTIVE
    meter = _propose(world, "METER_DIMENSION", "M1S8_AS_KIND", METER)
    _one(world, "UPDATE resource_registry_entries SET status = 'ACTIVE', approved_by = 'platform:bob' WHERE id = %s "
                "RETURNING id", (meter,))
    assert _sqlstate(world, set_kind.format("ai_accounts"), ("M1S8_AS_KIND", 1, account), role="ms_app") == "23503"
    # reference an ACTIVE kind, deprecate it: the row keeps it and other updates of the row still work; a new
    # reference to it is refused
    kind = _propose(world, "RESOURCE_KIND", "M1S8_OLD")
    _one(world, "UPDATE resource_registry_entries SET status = 'ACTIVE', approved_by = 'platform:bob' WHERE id = %s "
                "RETURNING id", (kind,))
    _one(world, "UPDATE ai_accounts SET resource_kind_code = 'M1S8_OLD', resource_kind_version = 1 WHERE id = %s "
                "RETURNING id", (account,))
    _one(world, "UPDATE resource_registry_entries SET status = 'DEPRECATED' WHERE id = %s RETURNING id", (kind,))
    assert _sqlstate(world, "UPDATE ai_accounts SET plan = plan || '-x', resource_kind_code = resource_kind_code "
                            "WHERE id = %s", (account,), role="ms_app") is None
    assert _sqlstate(world, set_kind.format("api_keys"), ("M1S8_OLD", 1, key), role="ms_app") == "23503"
    assert _one(world, "SELECT resource_kind_code FROM ai_accounts WHERE id = %s", (account,)) == [("M1S8_OLD",)]
    assert proposed


def test_the_new_columns_keep_the_spec_values_and_the_pool_reference_stays_in_the_tenant(world):
    account = _one(world, "SELECT min(id) FROM ai_accounts WHERE tenant_id = %s", (fx.DEFAULT_TENANT_ID,))[0][0]
    other_account = _one(world, "SELECT min(id) FROM ai_accounts WHERE tenant_id = %s", (TENANT_B,))[0][0]
    key = _one(world, "SELECT min(id) FROM api_keys WHERE tenant_id = %s", (fx.DEFAULT_TENANT_ID,))[0][0]
    grant = _one(world, "SELECT min(id) FROM ai_account_access_grants WHERE tenant_id = %s", (fx.DEFAULT_TENANT_ID,))[0][0]
    # audit AA F7 (MS-D154, eb2e5c8d3a12): a DEPARTMENT subject must be a department of the row's tenant (was the
    # literal 'DEPARTMENT:1'), and a SERVICE_ACCOUNT grant may not name a user (user_id is NOT NULL, so the grant
    # stays USER here; the SERVICE_ACCOUNT case moved to the refused list)
    department = _one(world, "SELECT min(id) FROM departments WHERE tenant_id = %s", (fx.DEFAULT_TENANT_ID,))[0][0]
    ok = {
        "pool kind": ("UPDATE ai_accounts SET pool_kind = 'SHARED', attribution_capability = 'AGGREGATE_ONLY', "
                      "owner_subject = %s, payer_subject = 'TENANT' WHERE id = %s", (f"DEPARTMENT:{department}",
                                                                                   account)),
        "key pool": ("UPDATE api_keys SET ai_account_id = %s, attribution_capability = 'PER_KEY' WHERE id = %s",
                     (account, key)),
        "grant": ("UPDATE ai_account_access_grants SET subject_type = 'USER', is_named_seat = true, "
                  "valid_from = now(), valid_to = now() + interval '30 days' WHERE id = %s", grant),
    }
    for label, (statement, params) in ok.items():
        params = params if isinstance(params, tuple) else (params,)
        assert _sqlstate(world, statement, params, role="ms_app") is None, label
    refused = {
        "pool kind": ("UPDATE ai_accounts SET pool_kind = 'FAMILY' WHERE id = %s", (account,), "23514"),
        "account capability": ("UPDATE ai_accounts SET attribution_capability = 'PER_TEAM' WHERE id = %s", (account,),
                               "23514"),
        "blank owner": ("UPDATE ai_accounts SET owner_subject = ' ' WHERE id = %s", (account,), "23514"),
        "key capability": ("UPDATE api_keys SET attribution_capability = 'GUESSED' WHERE id = %s", (key,), "23514"),
        "grant subject": ("UPDATE ai_account_access_grants SET subject_type = 'GROUP' WHERE id = %s", (grant,), "23514"),
        "a service account grant naming a user": ("UPDATE ai_account_access_grants SET subject_type = 'SERVICE_ACCOUNT' "
                                                  "WHERE id = %s", (grant,), "23514"),
        "grant window": ("UPDATE ai_account_access_grants SET valid_from = now(), valid_to = now() - interval '1 day' "
                         "WHERE id = %s", (grant,), "23514"),
        "grant subject NULL": ("UPDATE ai_account_access_grants SET subject_type = NULL WHERE id = %s", (grant,),
                               "23502"),
        "a pool of tenant B": ("UPDATE api_keys SET ai_account_id = %s WHERE id = %s", (other_account, key), "23503"),
        "a pool that does not exist": ("UPDATE api_keys SET ai_account_id = 2000000000 WHERE id = %s", (key,), "23503"),
    }
    for label, (statement, params, code) in refused.items():
        assert _sqlstate(world, statement, params, role="ms_app") == code, label
