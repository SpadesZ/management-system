# File Path: backend/tests/test_m1_audit_aa_live.py
# Timestamp: 2026-12-23T12:00:00+08:00
# Version: v0.1
# M1 audit AA (auditor AA, review of 1ce9c28) on a real PostgreSQL, revision ea1d4b7c2f01:
# - F2 (MS-D149): with two tenants, the historical classification of e7a0c3d8b567 and its count report are
#   recounted per tenant with explicit predicates, migrated once as the superuser (row-level security bypassed: the
#   e7a0c3d8b567 report counts every tenant and an audit row of tenant B decides an event of tenant A) and once as a
#   non-superuser table owner (FORCE ROW LEVEL SECURITY: e7a0c3d8b567 was right): upgrade, downgrade and upgrade
#   again; the verified report equals the test's own count of each tenant; the event that the superuser got wrong is
#   corrected and put back by the downgrade; anything the defect does not explain is refused; the conservation check
#   fails when the amounts move; the count functions and the operator's command count one tenant.
# - F1 (MS-D150): ms_app and ms_worker cannot change the attribution of a recorded event, nor insert VERIFIED or
#   LEGACY_UNVERIFIED (column privileges and a trigger, each checked on its own).

import json
import os
import secrets
import uuid
from contextlib import contextmanager
from decimal import Decimal

import psycopg2
import pytest
from psycopg2 import sql
from sqlalchemy.engine import URL

from tests import m1_tenant_fixtures as fx

pytestmark = pytest.mark.live

REVISION = "ea1d4b7c2f01"
E7A0 = "e7a0c3d8b567"
BEFORE_E7A0 = "e6f9b2c7a456"
BEFORE = "e9c2f5a1b890"
STATES = ["LEGACY_UNVERIFIED", "REPORTED", "UNKNOWN", "VERIFIED"]
TENANT_A = fx.DEFAULT_TENANT_ID
TENANT_B = "6d5f1c0e-3a1b-4c8e-9f00-0000000000a9"
RUNTIME_ROLES = ["ms_app", "ms_worker", "ms_maintenance", "ms_platform"]

# (label, tenant, actor, audit rows as (tenant, actor), currency, amount, expected recorder, expected state)
# "A1"/"A2" are users of tenant A, "B1"/"B2" of tenant B. "a4" has an audit row of tenant B (no actor) with the
# event's id, written before its own: a superuser running e7a0c3d8b567 matched it (auditor AA).
EVENTS = [
    ("a1", "A", "A1", [("A", "A2")], "USD", "1.5", "A2", "REPORTED"),
    ("a2", "A", "A1", [("A", "A1")], "TWD", "30", "A1", "LEGACY_UNVERIFIED"),
    ("a3", "A", None, [], "USD", "0.000007", None, "UNKNOWN"),
    ("a4", "A", "A1", [("B", None), ("A", "A2")], "USD", "2", "A2", "REPORTED"),
    ("b1", "B", "B1", [("B", "B1")], "EUR", "5", "B1", "LEGACY_UNVERIFIED"),
    ("b2", "B", None, [("B", "B1")], "USD", "3", "B1", "UNKNOWN"),
    ("b3", "B", "B1", [], "USD", "4.25", None, "LEGACY_UNVERIFIED"),
]
TENANTS = {"A": TENANT_A, "B": TENANT_B}


def _superuser(dbname: str | None = None, **kw):
    return fx.connect(dbname or os.getenv("POSTGRES_DB", "llm_finops"), **kw)


@contextmanager
def _database(migrator: str):
    """An empty UTF8 database with the extensions, owned by a new non-superuser role ("table owner") or by the
    configured superuser; yields (dbname, migration URL); dropped afterwards."""
    suffix = uuid.uuid4().hex[:10]
    owner, owner_pw = f"m1aa_owner_{suffix}", f"Ow7-{secrets.token_hex(12)}-Qz"
    dbname = f"m1aa_{suffix}"
    base = _superuser()
    with base.cursor() as cur:
        cur.execute("""
            DO $$
            DECLARE r text;
            BEGIN
                FOREACH r IN ARRAY ARRAY['ms_app', 'ms_worker', 'ms_maintenance', 'ms_platform'] LOOP
                    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                        EXECUTE format('CREATE ROLE %I NOLOGIN NOSUPERUSER NOBYPASSRLS', r);
                    END IF;
                END LOOP;
            END $$""")
        if migrator == "table owner":
            cur.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s").format(sql.Identifier(owner)), (owner_pw,))
            cur.execute(sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8' TEMPLATE template0").format(
                sql.Identifier(dbname), sql.Identifier(owner)))
        else:
            cur.execute(sql.SQL("CREATE DATABASE {} ENCODING 'UTF8' TEMPLATE template0").format(sql.Identifier(dbname)))
    try:
        with _superuser(dbname).cursor() as cur:
            cur.execute(fx.EXTENSIONS_SQL.read_text(encoding="utf-8"))
            if migrator == "table owner":
                cur.execute(sql.SQL("ALTER SCHEMA public OWNER TO {}").format(sql.Identifier(owner)))
        if migrator == "table owner":
            p = fx.connection_params()
            url = URL.create("postgresql+psycopg2", username=owner, password=owner_pw, host=p["host"],
                             port=p["port"], database=dbname).render_as_string(hide_password=False)
        else:
            url = fx.superuser_url(dbname)
        yield dbname, url
    finally:
        with base.cursor() as cur:
            cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(dbname)))
            cur.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(owner)))
        base.close()


def _alembic(url: str, *args: str):
    return fx.run_python(["-m", "alembic", *args], fx.dev_env(url))


def _ok(url: str, *args: str) -> None:
    result = _alembic(url, *args)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]


def _version(dbname: str) -> str:
    with _superuser(dbname).cursor() as cur:
        cur.execute("SELECT version_num FROM alembic_version")
        return cur.fetchone()[0]


def _seed(dbname: str) -> dict:
    """At e6f9b2c7a456 (before M1 S7): the SI-3 guard lifted, tenant B, two users and an API key per tenant, the
    resource usage events of EVENTS and their audit rows, as the superuser (the M0 import path wrote such rows)."""
    with _superuser(dbname).cursor() as cur:
        cur.execute("DROP INDEX tenants_si3_single_tenant")
        cur.execute("INSERT INTO tenants (id, name, status) VALUES (%s, 'Tenant B', 'ACTIVE')", (TENANT_B,))
        for offset in (0, 1, 2):
            cur.execute("SELECT public.maint_create_partition((date_trunc('month', now()) - make_interval("
                        "months => %s))::date)", (offset,))
        fx.populate(cur, 2, tag="a", tenant_id=TENANT_A)
        fx.populate(cur, 2, tag="b", tenant_id=TENANT_B)
        cur.execute("DELETE FROM resource_usage_events")
        users, keys = {None: None}, {}
        for name, tenant in TENANTS.items():
            cur.execute("SELECT id FROM users WHERE tenant_id = %s ORDER BY id DESC LIMIT 2", (tenant,))
            first, second = [row[0] for row in cur.fetchall()]
            users[f"{name}1"], users[f"{name}2"] = first, second
            cur.execute("SELECT max(id) FROM api_keys WHERE tenant_id = %s", (tenant,))
            keys[name] = cur.fetchone()[0]
        ids = {}
        for label, tenant, actor, audits, currency, amount, _recorder, _state in EVENTS:
            cur.execute("INSERT INTO resource_usage_events (tenant_id, api_key_id, actor_user_id, event_source, "
                        "external_event_id, input_tokens, output_tokens, total_tokens, estimated_cost_usd, currency, "
                        "metadata_json) VALUES (%s, %s, %s, 'PROVIDER_IMPORT', %s, 3, 4, 7, %s, %s, '{}') "
                        "RETURNING id",
                        (TENANTS[tenant], keys[tenant], users[actor], f"aa-{uuid.uuid4().hex}", amount, currency))
            ids[label] = cur.fetchone()[0]
            for audit_tenant, audit_actor in audits:
                cur.execute("INSERT INTO audit_logs (tenant_id, actor_user_id, action, resource_type, resource_id, "
                            "source, metadata_json) VALUES (%s, %s, 'RESOURCE_USAGE_EVENT_CREATE', "
                            "'resource_usage_events', %s, 'API', '{}')",
                            (TENANTS[audit_tenant], users[audit_actor], str(ids[label])))
    return {"users": users, "ids": ids, "keys": keys}


def _expected(tenant: str | None, events=None) -> dict:
    """The test's own count of the events of tenant ("A", "B"; None: every tenant), as the count report holds it."""
    by_status = {state: {"rows": 0, "total_tokens": 0, "estimated_cost_by_currency": {}} for state in STATES}
    totals: dict[str, Decimal] = {}
    rows = recorder_known = 0
    for _label, event_tenant, _actor, _audits, currency, amount, recorder, state in events or EVENTS:
        if tenant is not None and event_tenant != tenant:
            continue
        rows += 1
        recorder_known += recorder is not None
        entry = by_status[state]
        entry["rows"] += 1
        entry["total_tokens"] += 7
        amounts = entry["estimated_cost_by_currency"]
        amounts[currency] = amounts.get(currency, Decimal("0")) + Decimal(amount)
        totals[currency] = totals.get(currency, Decimal("0")) + Decimal(amount)
    return {"rows": rows, "recorder_known": recorder_known, "estimated_cost_by_currency": totals,
            "by_status": by_status}


def _decimal(counted: dict) -> dict:
    """A count report entry with its amounts as Decimal (the report stores exact decimal strings)."""
    return {
        "rows": counted["rows"], "recorder_known": counted["recorder_known"],
        "estimated_cost_by_currency": {c: Decimal(v) for c, v in counted["estimated_cost_by_currency"].items()},
        "by_status": {state: {"rows": value["rows"], "total_tokens": value["total_tokens"],
                              "estimated_cost_by_currency": {c: Decimal(v) for c, v in
                                                             value["estimated_cost_by_currency"].items()}}
                      for state, value in counted["by_status"].items()},
    }


def _snapshots(dbname: str, revision: str):
    with _superuser(dbname).cursor() as cur:
        cur.execute("SELECT snapshot, sha256, encode(sha256(convert_to(snapshot::text, 'UTF8')), 'hex') "
                    "FROM tenant_migration_snapshots WHERE revision = %s ORDER BY id", (revision,))
        return cur.fetchall()


def _states(dbname: str) -> dict:
    with _superuser(dbname).cursor() as cur:
        cur.execute("SELECT id, actor_user_id, recording_actor_id, attribution_status FROM resource_usage_events")
        return {row[0]: row[1:] for row in cur.fetchall()}


def _whole_table(dbname: str) -> str:
    with _superuser(dbname).cursor() as cur:
        cur.execute("SELECT md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), '')) FROM resource_usage_events t")
        return cur.fetchone()[0]


def _acl(dbname: str):
    with _superuser(dbname).cursor() as cur:
        cur.execute("SELECT relacl::text FROM pg_class WHERE oid = 'public.resource_usage_events'::regclass")
        table = cur.fetchone()[0]
        cur.execute("SELECT attname, attacl::text FROM pg_attribute WHERE attrelid = "
                    "'public.resource_usage_events'::regclass AND attnum > 0 AND NOT attisdropped ORDER BY attnum")
        return table, cur.fetchall()


def _all_tenants() -> dict:
    """What e7a0c3d8b567 stores for every tenant when it runs as a superuser: the counts of all tenants, with the
    classification it gave (a4 without a recorder, LEGACY_UNVERIFIED)."""
    wrong = [(*e[:6], None, "LEGACY_UNVERIFIED") if e[0] == "a4" else e for e in EVENTS]
    return _expected(None, wrong)


@pytest.mark.parametrize("migrator", ["superuser", "table owner"])
def test_two_tenants_the_report_and_the_classification_are_per_tenant(migrator):
    with _database(migrator) as (dbname, url):
        _ok(url, "upgrade", BEFORE_E7A0)
        seeded = _seed(dbname)
        ids, users = seeded["ids"], seeded["users"]
        before_e7a0 = _whole_table(dbname)
        _ok(url, "upgrade", BEFORE)

        # e7a0c3d8b567 itself (pushed, unchanged): the auditor's reproduction, recorded as the starting point
        (old, old_sha, old_real), = _snapshots(dbname, E7A0)
        assert old_sha == old_real
        if migrator == "superuser":
            everything = _all_tenants()
            assert _decimal(old["tenants"][TENANT_A]) == everything == _decimal(old["tenants"][TENANT_B])
            assert _states(dbname)[ids["a4"]] == (users["A1"], None, "LEGACY_UNVERIFIED")
        else:
            assert _decimal(old["tenants"][TENANT_A]) == _expected("A")
            assert _decimal(old["tenants"][TENANT_B]) == _expected("B")
            assert _states(dbname)[ids["a4"]] == (users["A1"], users["A2"], "REPORTED")

        # a row recorded after e7a0c3d8b567 (as the application writes them): counted "now", not "at e7a0c3d8b567"
        with _superuser(dbname).cursor() as cur:
            cur.execute("INSERT INTO resource_usage_events (tenant_id, api_key_id, actor_user_id, recording_actor_id, "
                        "attribution_status, event_source, external_event_id, input_tokens, output_tokens, "
                        "total_tokens, estimated_cost_usd, currency, metadata_json) VALUES (%s, %s, NULL, %s, "
                        "'UNKNOWN', 'PROVIDER_IMPORT', %s, 1, 1, 2, 100, 'USD', '{}') RETURNING id",
                        (TENANT_A, seeded["keys"]["A"], users["A1"], f"aa-late-{uuid.uuid4().hex}"))
            late = cur.fetchone()[0]
        at_before, acl_before = _whole_table(dbname), _acl(dbname)

        _ok(url, "upgrade", REVISION)
        (report, sha, real), = _snapshots(dbname, REVISION)
        assert sha == real
        assert sorted(report["tenants"]) == sorted([TENANT_A, TENANT_B])
        assert report[E7A0]["sha256"] == old_sha
        expected_verdict = "COUNTED_ALL_TENANTS" if migrator == "superuser" else "MATCHES_THE_TENANT"
        for name, tenant in TENANTS.items():
            entry = report["tenants"][tenant]
            assert entry[f"{E7A0}_report"] == expected_verdict, name
            assert _decimal(entry[f"at_{E7A0}"]) == _expected(name), name
        reclassified = report["tenants"][TENANT_A]["reclassified"]
        if migrator == "superuser":
            assert reclassified == [{"id": ids["a4"], "from": [None, "LEGACY_UNVERIFIED"],
                                     "to": [users["A2"], "REPORTED"]}]
        else:
            assert reclassified == []
        assert report["tenants"][TENANT_B]["reclassified"] == []
        now_a = _decimal(report["tenants"][TENANT_A]["now"])
        assert now_a["rows"] == 5 and now_a["by_status"]["UNKNOWN"]["estimated_cost_by_currency"]["USD"] == \
            Decimal("100.000007")
        assert _decimal(report["tenants"][TENANT_B]["now"]) == _expected("B")
        # every row is in the state plan 25.4 step 2 gives with its own tenant's audit rows
        state = _states(dbname)
        for label, _tenant, actor, _audits, _currency, _amount, recorder, expected in EVENTS:
            assert state[ids[label]] == (users[actor], users[recorder], expected), label
        assert state[late] == (None, users["A1"], "UNKNOWN")

        # the operator's command counts the deployment tenant only, whoever runs it
        printed = fx.run_python(["-m", "app.cli", "attribution-report"], fx.dev_env(url))
        assert printed.returncode == 0, printed.stdout[-2000:] + printed.stderr[-2000:]
        shown = json.loads(printed.stdout)
        assert _decimal(shown["deployment_tenant_now"]) == now_a
        assert [(r["report"], r["sha256_matches"]) for r in shown["verified"]] == [(report, True)]

        # downgrade: the corrected row gets its e7a0c3d8b567 values back, the privileges are those of e5e8a1b6f345
        _ok(url, "downgrade", BEFORE)
        assert _whole_table(dbname) == at_before and _acl(dbname) == acl_before
        assert _snapshots(dbname, REVISION) == []
        # upgrade again: the same report
        _ok(url, "upgrade", REVISION)
        (again, again_sha, _real), = _snapshots(dbname, REVISION)
        assert again == report and again_sha == sha

        # and from before S7 again (the late row removed, so the table is the seeded one)
        with _superuser(dbname).cursor() as cur:
            cur.execute("DELETE FROM resource_usage_events WHERE id = %s", (late,))
        _ok(url, "downgrade", BEFORE_E7A0)
        assert _whole_table(dbname) == before_e7a0
        _ok(url, "upgrade", "head")
        (third, _sha, _real), = _snapshots(dbname, REVISION)
        for tenant in TENANTS.values():
            assert third["tenants"][tenant][f"at_{E7A0}"] == report["tenants"][tenant][f"at_{E7A0}"]
            assert third["tenants"][tenant]["reclassified"] == report["tenants"][tenant]["reclassified"]


@pytest.fixture(scope="module")
def before_world():
    """A superuser-migrated database at e9c2f5a1b890 with the two seeded tenants (e7a0c3d8b567 as the superuser
    ran it), kept as a template; each refusal test works on a copy."""
    with _database("superuser") as (dbname, url):
        _ok(url, "upgrade", BEFORE_E7A0)
        seeded = _seed(dbname)
        _ok(url, "upgrade", BEFORE)
        yield {"db": dbname, **seeded}


@contextmanager
def _copy(world):
    name = f"m1aac_{uuid.uuid4().hex[:10]}"
    base = _superuser()
    with base.cursor() as cur:
        # a template may have no other connection
        cur.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s "
                    "AND pid <> pg_backend_pid()", (world["db"],))
        cur.execute(sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(sql.Identifier(name), sql.Identifier(world["db"])))
    try:
        yield name, fx.superuser_url(name)
    finally:
        with base.cursor() as cur:
            cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
        base.close()


def _refused(url: str, dbname: str, message: str) -> None:
    before = _whole_table(dbname)
    result = _alembic(url, "upgrade", REVISION)
    assert result.returncode != 0
    assert message in result.stdout + result.stderr, (result.stdout + result.stderr)[-3000:]
    assert _version(dbname) == BEFORE and _whole_table(dbname) == before
    assert _snapshots(dbname, REVISION) == []


def test_an_amount_changed_after_the_classification_is_refused(before_world):
    with _copy(before_world) as (dbname, url):
        with _superuser(dbname).cursor() as cur:
            cur.execute("UPDATE resource_usage_events SET estimated_cost_usd = 99 WHERE id = %s",
                        (before_world["ids"]["b1"],))
        _refused(url, dbname, "matches neither the recount of that tenant")


def test_a_report_that_does_not_match_its_sha256_is_refused(before_world):
    with _copy(before_world) as (dbname, url):
        with _superuser(dbname).cursor() as cur:
            cur.execute("UPDATE tenant_migration_snapshots SET snapshot = jsonb_set(snapshot, '{rule}', '\"x\"') "
                        "WHERE revision = %s", (E7A0,))
        _refused(url, dbname, "does not match its SHA-256")


def test_a_recorder_the_defect_does_not_explain_is_refused(before_world):
    """b1's recorder replaced by the other user of tenant B: the counts (and so the report) still match, but plan
    25.4 step 2 with B's audit rows gives B1; only a missing recorder is the superuser defect's outcome."""
    with _copy(before_world) as (dbname, url):
        with _superuser(dbname).cursor() as cur:
            cur.execute("UPDATE resource_usage_events SET recording_actor_id = %s WHERE id = %s",
                        (before_world["users"]["B2"], before_world["ids"]["b1"]))
        _refused(url, dbname, "have a recorder or state that plan 25.4 step 2")


def test_the_conservation_check_can_fail(before_world):
    """A trigger that moves the amount of every updated row: the correction of a4 then changes the tenant's
    total, which the recount straight from the table finds."""
    with _copy(before_world) as (dbname, url):
        with _superuser(dbname).cursor() as cur:
            cur.execute("""
                CREATE FUNCTION public.aa_test_shift() RETURNS trigger LANGUAGE plpgsql AS $fn$
                BEGIN NEW.estimated_cost_usd := NEW.estimated_cost_usd + 1; RETURN NEW; END $fn$;
                CREATE TRIGGER aa_test_shift BEFORE UPDATE ON public.resource_usage_events
                    FOR EACH ROW EXECUTE FUNCTION public.aa_test_shift();""")
        _refused(url, dbname, "the states add up to")


@pytest.mark.parametrize("role", RUNTIME_ROLES)
def test_the_verified_report_is_never_written_where_a_runtime_role_can_read_it(before_world, role):
    with _copy(before_world) as (dbname, url):
        with _superuser(dbname).cursor() as cur:
            cur.execute(sql.SQL("GRANT SELECT ON public.tenant_migration_snapshots TO {}").format(sql.Identifier(role)))
        _refused(url, dbname, f"role {role} has a privilege on tenant_migration_snapshots")


# --- at head: the count functions and the runtime roles ----------------------------------------------------------
@pytest.fixture(scope="module")
def head_world(before_world):
    with _copy(before_world) as (dbname, url):
        _ok(url, "upgrade", REVISION)
        logins = {}
        managers = []
        for role in ("ms_app", "ms_worker"):
            manager = fx.runtime_login(role)
            logins[role] = manager.__enter__()
            managers.append(manager)
        try:
            yield {"db": dbname, "logins": logins, **{k: before_world[k] for k in ("users", "ids", "keys")}}
        finally:
            for manager in reversed(managers):
                manager.__exit__(None, None, None)


def _run(world, statement: str, params=(), role: str | None = None, tenant: str | None = TENANT_A,
         set_role: str | None = None):
    """statement in its own transaction (rolled back) as role's login, or as the superuser (optionally after SET
    ROLE); (SQLSTATE or None, first row or None)."""
    if role is None:
        conn = _superuser(world["db"], autocommit=False)
    else:
        login, password = world["logins"][role]
        conn = fx.connect(world["db"], autocommit=False, user=login, password=password)
    try:
        with conn.cursor() as cur:
            if tenant:
                cur.execute("SELECT set_config('app.tenant_id', %s, true)", (tenant,))
            if set_role:
                cur.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(set_role)))
            try:
                cur.execute(statement, params)
            except psycopg2.Error as exc:
                return exc.pgcode, None
            return None, (cur.fetchone() if cur.description else None)
    finally:
        conn.rollback()
        conn.close()


def test_the_count_functions_count_one_tenant_even_for_the_superuser(head_world):
    a, b = _expected("A"), _expected("B")
    for tenant, expected in ((TENANT_A, a), (TENANT_B, b)):
        # as the superuser in the other tenant's transaction: the parameter decides, not row-level security
        other = TENANT_B if tenant == TENANT_A else TENANT_A
        code, row = _run(head_world, "SELECT public.usage_attribution_counts(%s::uuid)", (tenant,), tenant=other)
        assert code is None and _decimal(row[0]) == expected
        code, row = _run(head_world, "SELECT public.usage_attribution_counts()", tenant=tenant)
        assert code is None and _decimal(row[0]) == expected
    assert _run(head_world, "SELECT public.usage_attribution_counts()", tenant=None)[0] == "22004"
    assert _run(head_world, "SELECT public.usage_attribution_counts(NULL::uuid)")[0] == "22004"
    for role in ("ms_app", "ms_worker"):
        for statement in ("SELECT public.usage_attribution_counts()",
                          "SELECT public.usage_attribution_counts(%s::uuid)",
                          "SELECT public.usage_attribution_counts_scope(%s::uuid, NULL)"):
            params = (TENANT_A,) if "%s" in statement else ()
            assert _run(head_world, statement, params, role=role)[0] == "42501", (role, statement)


INSERT = ("INSERT INTO resource_usage_events (tenant_id, api_key_id, actor_user_id, recording_actor_id, "
          "attribution_status, event_source, input_tokens, output_tokens, total_tokens, estimated_cost_usd, currency, "
          "metadata_json) VALUES (%s, %s, %s, %s, %s, 'M1AA', 0, 0, 0, 0, 'USD', '{}')")


@pytest.mark.parametrize("role", ["ms_app", "ms_worker"])
def test_a_runtime_role_cannot_claim_or_rewrite_an_attribution(head_world, role):
    users, key, event = head_world["users"], head_world["keys"]["A"], head_world["ids"]["a1"]  # a1: REPORTED
    # what the application writes still goes through
    assert _run(head_world, INSERT, (TENANT_A, key, None, users["A1"], "UNKNOWN"), role=role)[0] is None
    assert _run(head_world, INSERT, (TENANT_A, key, users["A2"], users["A1"], "REPORTED"), role=role)[0] is None
    assert _run(head_world, "UPDATE resource_usage_events SET metadata_json = '{\"n\": 1}' WHERE id = %s",
                (event,), role=role)[0] is None
    assert _run(head_world, "SELECT id FROM resource_usage_events WHERE id = %s FOR UPDATE", (event,),
                role=role) == (None, (event,))
    # the auditor's attacks A1-A4
    for statement, params in (
        ("UPDATE resource_usage_events SET attribution_status = 'VERIFIED' WHERE id = %s", (event,)),
        ("UPDATE resource_usage_events SET actor_user_id = %s, recording_actor_id = %s WHERE id = %s",
         (users["A2"], users["A2"], event)),
        ("UPDATE resource_usage_events SET recording_actor_id = %s WHERE id = %s", (users["A1"], event)),
        (INSERT, (TENANT_A, key, users["A1"], users["A1"], "VERIFIED")),
        (INSERT, (TENANT_A, key, users["A1"], users["A1"], "LEGACY_UNVERIFIED")),
    ):
        assert _run(head_world, statement, params, role=role)[0] == "42501", (role, statement, params)
    # the same login cannot reach the columns through another statement form either
    assert _run(head_world, "UPDATE resource_usage_events SET attribution_status = attribution_status WHERE id = %s",
                (event,), role=role)[0] == "42501"


def test_the_column_privileges_and_the_trigger_each_hold_on_their_own(head_world):
    with _superuser(head_world["db"]).cursor() as cur:
        for role in RUNTIME_ROLES:
            for column in ("actor_user_id", "recording_actor_id", "attribution_status"):
                cur.execute("SELECT has_column_privilege(%s, 'public.resource_usage_events', %s, 'UPDATE')",
                            (role, column))
                assert cur.fetchone()[0] is False, (role, column)
        for role in ("ms_app", "ms_worker"):
            cur.execute("SELECT has_column_privilege(%s, 'public.resource_usage_events', 'metadata_json', 'UPDATE')",
                        (role,))
            assert cur.fetchone()[0] is True, role
    # the trigger without the privilege change: grant the column back for a moment
    event, users = head_world["ids"]["a1"], head_world["users"]
    with _superuser(head_world["db"]).cursor() as cur:
        cur.execute("GRANT UPDATE (attribution_status, recording_actor_id) ON public.resource_usage_events TO ms_app")
    try:
        assert _run(head_world, "UPDATE resource_usage_events SET attribution_status = 'VERIFIED' WHERE id = %s",
                    (event,), role="ms_app")[0] == "42501"
        assert _run(head_world, "UPDATE resource_usage_events SET recording_actor_id = %s WHERE id = %s",
                    (users["A1"], event), role="ms_app")[0] == "42501"
    finally:
        with _superuser(head_world["db"]).cursor() as cur:
            cur.execute("REVOKE UPDATE (attribution_status, recording_actor_id) ON public.resource_usage_events "
                        "FROM ms_app")
    # SET ROLE ms_app (the operator command's connection, O28) is restricted like a runtime login; the superuser and
    # the table owner keep the path for a later measured writer
    key = head_world["keys"]["A"]
    assert _run(head_world, INSERT, (TENANT_A, key, users["A1"], users["A1"], "VERIFIED"),
                set_role="ms_app")[0] == "42501"
    assert _run(head_world, INSERT, (TENANT_A, key, users["A1"], users["A1"], "VERIFIED"))[0] is None
