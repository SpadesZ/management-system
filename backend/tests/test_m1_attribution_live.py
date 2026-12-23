# File Path: backend/tests/test_m1_attribution_live.py
# Timestamp: 2026-12-23T12:00:00+08:00
# Version: v0.2
# M1 S7 on a real PostgreSQL: usage attribution (MS-D30), SAI-MS v1.2.0-rc.3 plan section 25.3 (resource_usage_events:
# recording_actor_id, attribution_status) and 25.4 "MS-D30 修正與歷史資料遷移" steps 1-4, invariant 25.1-4.
# - API (running stack, like the other tests/test_*_live.py): no user named -> actor_user_id NULL, UNKNOWN, recorder
#   = caller; ADMIN / FINANCE naming a user -> REPORTED; MANAGER naming one -> 403 and nothing written; a client
#   cannot set the recorder or the status; the audit row carries all three.
# - Database (revision e7a0c3d8b567), as a member of ms_app: the constraints refuse every combination that would
#   fabricate or hide an attribution, and a recorder of another tenant.
# - Historical classification and the count report, on a scratch database at e6f9b2c7a456 with crafted rows and
#   audit rows, migrated once as the superuser and once as a non-superuser table owner (FORCE ROW LEVEL SECURITY
#   applies to the owner): each case lands in the state of 25.4 step 2, no row or amount changes, the report equals
#   the test's own count, downgrade restores the table byte for byte, upgrade again gives the same report.

import json
import os
import secrets
import uuid
from decimal import Decimal

import psycopg2
import pytest
from psycopg2 import sql

from tests import m1_tenant_fixtures as fx
from tests.test_m1_approval_scope_live import ADMIN_EMAIL, ADMIN_PASSWORD, _login, _request, _user

pytestmark = pytest.mark.live

REVISION = "e7a0c3d8b567"
PREVIOUS = "e6f9b2c7a456"
STATES = ["LEGACY_UNVERIFIED", "REPORTED", "UNKNOWN", "VERIFIED"]


def _superuser(dbname: str | None = None):
    return fx.connect(dbname or os.getenv("POSTGRES_DB", "llm_finops"))


# --- API ------------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def stack():
    admin = _login(ADMIN_EMAIL, ADMIN_PASSWORD)
    status, me = _request("GET", "/me", headers=admin)
    assert status == 200, me
    conn = _superuser()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM providers WHERE code = 'openai'")
            provider_id = cur.fetchone()[0]
    finally:
        conn.close()
    tag = uuid.uuid4().hex[:8]
    status, api_key = _request(
        "POST", "/api-keys",
        {"provider_id": provider_id, "name": f"m1 s7 {tag}", "plain_secret": f"m1-s7-ref-{tag}",
         "owner_user_id": int(me["id"]), "department_id": int(me["department_id"])},
        headers=admin,
    )
    assert status == 200, api_key
    finance, finance_headers = _user(admin, "m1s7fin", "FINANCE")
    manager, manager_headers = _user(admin, "m1s7mgr", "MANAGER")
    employee, _employee_headers = _user(admin, "m1s7emp", "EMPLOYEE")
    return {"admin": admin, "me": int(me["id"]), "api_key": int(api_key["id"]), "finance": (finance, finance_headers),
            "manager": (manager, manager_headers), "employee": employee}


def _post(headers: dict, api_key: int, **extra):
    payload = {"api_key_id": api_key, "event_source": "PROVIDER_IMPORT", "input_tokens": 10, "output_tokens": 5,
               "estimated_cost_usd": "0.125", "external_event_id": f"m1-s7-{uuid.uuid4().hex}", **extra}
    return _request("POST", "/resource-usage-events", payload, headers=headers), payload["external_event_id"]


def _row(external_id: str):
    conn = _superuser()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, actor_user_id, recording_actor_id, attribution_status FROM resource_usage_events "
                        "WHERE external_event_id = %s", (external_id,))
            rows = cur.fetchall()
            if not rows:
                return None, None
            event_id = rows[0][0]
            cur.execute("SELECT actor_user_id, after_json FROM audit_logs WHERE action = 'RESOURCE_USAGE_EVENT_CREATE' "
                        "AND resource_type = 'resource_usage_events' AND resource_id = %s", (str(event_id),))
            audits = cur.fetchall()
        assert len(rows) == 1
        return rows[0], audits
    finally:
        conn.close()


def test_ms_d30_usage_without_a_user_is_unknown_and_names_the_recorder(stack):
    for name, headers, recorder in (
        ("admin", stack["admin"], stack["me"]),
        ("finance", stack["finance"][1], int(stack["finance"][0]["id"])),
        ("manager", stack["manager"][1], int(stack["manager"][0]["id"])),
    ):
        (status, body), external = _post(headers, stack["api_key"])
        assert status == 200, (name, body)
        assert (body["actor_user_id"], body["recording_actor_id"], body["attribution_status"]) == (
            None, recorder, "UNKNOWN"), name
        row, audits = _row(external)
        assert row[1:] == (None, recorder, "UNKNOWN"), name
        assert len(audits) == 1 and audits[0][0] == recorder, name
        assert audits[0][1]["actor_user_id"] is None and audits[0][1]["attribution_status"] == "UNKNOWN", name


def test_a_user_named_by_admin_or_finance_is_reported_and_manager_may_not_name_one(stack):
    employee = int(stack["employee"]["id"])
    for name, headers, recorder in (
        ("admin", stack["admin"], stack["me"]),
        ("finance", stack["finance"][1], int(stack["finance"][0]["id"])),
    ):
        (status, body), external = _post(headers, stack["api_key"], actor_user_id=employee)
        assert status == 200, (name, body)
        assert (body["actor_user_id"], body["recording_actor_id"], body["attribution_status"]) == (
            employee, recorder, "REPORTED"), name
        row, audits = _row(external)
        assert row[1:] == (employee, recorder, "REPORTED") and audits[0][0] == recorder, name
    (status, body), external = _post(stack["manager"][1], stack["api_key"], actor_user_id=employee)
    assert (status, body) == (403, {"detail": "Only ADMIN/FINANCE can override actor_user_id"})
    assert _row(external) == (None, None)


@pytest.mark.parametrize("field,value", [("attribution_status", "VERIFIED"), ("recording_actor_id", 1),
                                         ("attribution_status", "REPORTED")])
def test_a_client_cannot_claim_a_status_or_a_recorder(stack, field, value):
    (status, body), external = _post(stack["admin"], stack["api_key"], **{field: value})
    assert status == 422, body
    assert f"{field} is set by the server" in json.dumps(body)
    assert _row(external) == (None, None)


# --- database constraints -------------------------------------------------------------------------------------------
TENANT_B = "6d5f1c0e-3a1b-4c8e-9f00-0000000000b7"


@pytest.fixture(scope="module")
def migrated():
    """A scratch database at head with two tenants (the SI-3 guard lifted, as in the isolation tests), a few rows of
    every table per tenant, and an ms_app login."""
    with fx.scratch_database("m1s7c") as dbname:
        init = fx.run_python(["-m", "app.migrate"],
                             fx.dev_env(fx.superuser_url(dbname), DEFAULT_ADMIN_PASSWORD=ADMIN_PASSWORD))
        assert init.returncode == 0, init.stdout[-3000:] + init.stderr[-3000:]
        conn = fx.connect(dbname)
        with conn.cursor() as cur:
            cur.execute("DROP INDEX tenants_si3_single_tenant")
            cur.execute("INSERT INTO tenants (id, name, status) VALUES (%s, 'Tenant B', 'ACTIVE')", (TENANT_B,))
            _partitions(cur)
            fx.populate(cur, 2, tag="a", tenant_id=fx.DEFAULT_TENANT_ID)
            fx.populate(cur, 2, tag="b", tenant_id=TENANT_B)
            cur.execute("SELECT max(id) FROM users WHERE tenant_id = %s", (fx.DEFAULT_TENANT_ID,))
            user_a = cur.fetchone()[0]
            cur.execute("SELECT max(id) FROM users WHERE tenant_id = %s", (TENANT_B,))
            user_b = cur.fetchone()[0]
            cur.execute("SELECT max(id) FROM api_keys WHERE tenant_id = %s", (fx.DEFAULT_TENANT_ID,))
            key_a = cur.fetchone()[0]
            cur.execute("SELECT max(id) FROM resource_usage_events WHERE tenant_id = %s", (fx.DEFAULT_TENANT_ID,))
            event_a = cur.fetchone()[0]
        with fx.runtime_login("ms_app") as login:
            yield {"db": dbname, "login": login, "user_a": user_a, "user_b": user_b, "key_a": key_a,
                   "event_a": event_a}
        conn.close()


def _partitions(cur) -> None:
    for offset in (0, 1, 2):  # fx.populate spreads usage_events over this month and the two before
        cur.execute("SELECT public.maint_create_partition((date_trunc('month', now()) - make_interval("
                    "months => %s))::date)", (offset,))


def _as_app(world, statement: str, params=()) -> str | None:
    """Run statement as ms_app in tenant A; returns the SQLSTATE of the refusal, or None if it succeeded."""
    login, password = world["login"]
    conn = fx.connect(world["db"], autocommit=False, user=login, password=password)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('app.tenant_id', %s, true)", (fx.DEFAULT_TENANT_ID,))
            try:
                cur.execute(statement, params)
            except psycopg2.Error as exc:
                return exc.pgcode
        return None
    finally:
        conn.rollback()
        conn.close()


INSERT = ("INSERT INTO resource_usage_events (api_key_id, actor_user_id, recording_actor_id, attribution_status, "
          "event_source, input_tokens, output_tokens, total_tokens, estimated_cost_usd, currency, metadata_json) "
          "VALUES (%s, %s, %s, %s, 'M1S7', 0, 0, 0, 0, 'USD', '{}')")


def _as_superuser(world, statement: str, params=()) -> str | None:
    """Run statement as the superuser in tenant A (rolled back); the SQLSTATE of the refusal, or None."""
    conn = fx.connect(world["db"], autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('app.tenant_id', %s, true)", (fx.DEFAULT_TENANT_ID,))
            try:
                cur.execute(statement, params)
            except psycopg2.Error as exc:
                return exc.pgcode
        return None
    finally:
        conn.rollback()
        conn.close()


def test_the_database_refuses_fabricated_or_hidden_attribution(migrated):
    """Audit AA F1 (MS-D150, revision ea1d4b7c2f01) changed two things in this test: ms_app may no longer insert
    VERIFIED (or LEGACY_UNVERIFIED) rows (42501, trigger), and may not update the three attribution columns at all
    (42501, column privilege), so the CHECK constraints those statements used to reach are checked as the
    superuser, which neither restriction applies to."""
    key, user, other = migrated["key_a"], migrated["user_a"], migrated["user_b"]
    # the valid combinations go through
    assert _as_app(migrated, INSERT, (key, None, user, "UNKNOWN")) is None
    assert _as_app(migrated, INSERT, (key, user, user, "REPORTED")) is None
    assert _as_superuser(migrated, INSERT, (key, user, user, "VERIFIED")) is None
    refused = {
        "a user hidden as unknown": (key, user, user, "UNKNOWN"),
        "reported without a user": (key, None, user, "REPORTED"),
        "verified without a user": (key, None, user, "VERIFIED"),
        "legacy for a new row without a user": (key, None, user, "LEGACY_UNVERIFIED"),
        "a state outside the spec": (key, user, user, "SELF_REPORTED"),
        "no recorder": (key, None, None, "UNKNOWN"),
        "reported without a recorder": (key, user, None, "REPORTED"),
    }
    runtime_may_not_claim = {"verified without a user", "legacy for a new row without a user"}
    for label, params in refused.items():
        assert _as_superuser(migrated, INSERT, params) == "23514", label
        assert _as_app(migrated, INSERT, params) == ("42501" if label in runtime_may_not_claim else "23514"), label
    assert _as_app(migrated, INSERT, (key, user, user, None)) == "23502"  # NOT NULL
    # a recorder of tenant B: the tenant-scoped foreign key refuses it (and does not tell whether the id exists)
    assert _as_app(migrated, INSERT, (key, user, other, "REPORTED")) == "23503"
    assert _as_app(migrated, INSERT, (key, user, 2_000_000_000, "REPORTED")) == "23503"
    # an existing row cannot be turned into an unattributed REPORTED / an attributed UNKNOWN either
    event = migrated["event_a"]
    for statement in ("UPDATE resource_usage_events SET actor_user_id = NULL WHERE id = %s",
                      "UPDATE resource_usage_events SET attribution_status = 'UNKNOWN' WHERE id = %s",
                      "UPDATE resource_usage_events SET recording_actor_id = NULL WHERE id = %s"):
        assert _as_superuser(migrated, statement, (event,)) == "23514", statement
        assert _as_app(migrated, statement, (event,)) == "42501", statement


def test_the_count_function_and_the_report_are_not_for_runtime_roles(migrated):
    assert _as_app(migrated, "SELECT public.usage_attribution_counts()") == "42501"
    assert _as_app(migrated, "SELECT count(*) FROM tenant_migration_snapshots") == "42501"


# --- historical classification (25.4 step 2) and the count report (step 4) ---------------------------------------
# (label, actor, audit rows as (actor, action, resource_type), currency, amount, expected recorder, expected state)
# "U1"/"U2" are two users of the tenant; None is no user.
CASES = [
    ("named by another recorder", "U1", [("U2", None, None)], "USD", "1.000001", "U2", "REPORTED"),
    ("recorded by the user itself", "U1", [("U1", None, None)], "USD", "2.5", "U1", "LEGACY_UNVERIFIED"),
    ("no user at all", None, [("U1", None, None)], "TWD", "30", "U1", "UNKNOWN"),
    ("no audit row", "U1", [], "TWD", "4.25", None, "LEGACY_UNVERIFIED"),
    ("audit row without an actor", "U1", [(None, None, None)], "USD", "0.000007", None, "LEGACY_UNVERIFIED"),
    ("no user and no audit row", None, [], "USD", "6", None, "UNKNOWN"),
    ("two audit rows: the earliest counts", "U1", [("U2", None, None), ("U1", None, None)], "USD", "7", "U2",
     "REPORTED"),
    ("an audit row of another action", "U1", [("U2", "RESOURCE_USAGE_EVENT_UPDATE", None)], "TWD", "8", None,
     "LEGACY_UNVERIFIED"),
    ("an audit row of another resource type", "U1", [("U2", None, "api_keys")], "USD", "9", None,
     "LEGACY_UNVERIFIED"),
    ("an unrelated audit row with the same id text", "U1", [("U2", "USER_UPDATE", "users")], "USD", "10", None,
     "LEGACY_UNVERIFIED"),
]
CONTENT = ("id, tenant_id, api_key_id, ai_account_id, department_id, project_id, actor_user_id, request_id, "
           "event_source, external_event_id, input_tokens, output_tokens, total_tokens, estimated_cost_usd, currency, "
           "occurred_at, metadata_json, created_at")


def _seed_history(cur) -> dict:
    """Two users and an API key of the default tenant, then one resource usage event per case with its audit rows,
    written as the superuser at revision e6f9b2c7a456 (the M0 import code path wrote these rows)."""
    _partitions(cur)
    fx.populate(cur, 2, tag="h", tenant_id=fx.DEFAULT_TENANT_ID)
    cur.execute("DELETE FROM resource_usage_events")  # only the crafted rows below
    cur.execute("SELECT id FROM users WHERE tenant_id = %s ORDER BY id DESC LIMIT 2", (fx.DEFAULT_TENANT_ID,))
    u1, u2 = [row[0] for row in cur.fetchall()]
    users = {"U1": u1, "U2": u2, None: None}
    cur.execute("SELECT max(id) FROM api_keys")
    key = cur.fetchone()[0]
    ids = {}
    for label, actor, audits, currency, amount, _recorder, _state in CASES:
        cur.execute("INSERT INTO resource_usage_events (tenant_id, api_key_id, actor_user_id, event_source, "
                    "external_event_id, input_tokens, output_tokens, total_tokens, estimated_cost_usd, currency, "
                    "metadata_json) VALUES (%s, %s, %s, 'PROVIDER_IMPORT', %s, 3, 4, 7, %s, %s, '{}') RETURNING id",
                    (fx.DEFAULT_TENANT_ID, key, users[actor], f"hist-{uuid.uuid4().hex}", amount, currency))
        ids[label] = cur.fetchone()[0]
        for audit_actor, action, resource_type in audits:
            cur.execute("INSERT INTO audit_logs (tenant_id, actor_user_id, action, resource_type, resource_id, source, "
                        "metadata_json) VALUES (%s, %s, %s, %s, %s, 'API', '{}')",
                        (fx.DEFAULT_TENANT_ID, users[audit_actor], action or "RESOURCE_USAGE_EVENT_CREATE",
                         resource_type or "resource_usage_events", str(ids[label])))
    return {"users": users, "ids": ids}


def _content(dbname: str) -> str:
    conn = fx.connect(dbname)
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), '')) FROM "  # noqa: S608
                        f"(SELECT {CONTENT} FROM resource_usage_events) t")
            return cur.fetchone()[0]
    finally:
        conn.close()


def _whole_table(dbname: str) -> str:
    conn = fx.connect(dbname)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), '')) FROM resource_usage_events t")
            return cur.fetchone()[0]
    finally:
        conn.close()


def _report(dbname: str):
    conn = fx.connect(dbname)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT snapshot, sha256, encode(sha256(convert_to(snapshot::text, 'UTF8')), 'hex') "
                        "FROM tenant_migration_snapshots WHERE revision = %s ORDER BY id", (REVISION,))
            return cur.fetchall()
    finally:
        conn.close()


def _expected_report() -> dict:
    by_status = {state: {"rows": 0, "total_tokens": 0, "estimated_cost_by_currency": {}} for state in STATES}
    totals: dict[str, Decimal] = {}
    for _label, _actor, _audits, currency, amount, _recorder, state in CASES:
        entry = by_status[state]
        entry["rows"] += 1
        entry["total_tokens"] += 7
        entry["estimated_cost_by_currency"][currency] = (
            Decimal(entry["estimated_cost_by_currency"].get(currency, "0")) + Decimal(amount))
        totals[currency] = totals.get(currency, Decimal("0")) + Decimal(amount)
    for entry in by_status.values():
        entry["estimated_cost_by_currency"] = {c: Decimal(v) for c, v in entry["estimated_cost_by_currency"].items()}
    return {"rows": len(CASES), "by_status": by_status, "totals": totals}


def _check_report(snapshot: dict, recorder_known: int) -> None:
    expected = _expected_report()
    counted = snapshot["tenants"][fx.DEFAULT_TENANT_ID]
    assert list(snapshot["tenants"]) == [fx.DEFAULT_TENANT_ID]
    assert counted["rows"] == expected["rows"]
    assert counted["recorder_known"] == recorder_known
    assert {c: Decimal(v) for c, v in counted["estimated_cost_by_currency"].items()} == expected["totals"]
    assert sorted(counted["by_status"]) == STATES
    for state in STATES:
        got, want = counted["by_status"][state], expected["by_status"][state]
        assert (got["rows"], got["total_tokens"]) == (want["rows"], want["total_tokens"]), state
        assert {c: Decimal(v) for c, v in got["estimated_cost_by_currency"].items()} == \
            want["estimated_cost_by_currency"], state


@pytest.mark.parametrize("migrator", ["superuser", "table owner"])
def test_history_is_classified_as_plan_25_4_and_the_count_report_matches(migrator):
    suffix = uuid.uuid4().hex[:10]
    owner, owner_pw = f"m1s7_owner_{suffix}", f"Ow7-{secrets.token_hex(12)}-Qz"
    dbname = f"m1s7h_{suffix}"
    base = _superuser()
    with base.cursor() as cur:
        # the four group roles are cluster objects a non-superuser migrator may not create (see
        # test_m1_runtime_roles_live.py); the cluster administrator creates them first, as the runbook says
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
        with fx.connect(dbname).cursor() as cur:
            cur.execute(fx.EXTENSIONS_SQL.read_text(encoding="utf-8"))
            if migrator == "table owner":
                cur.execute(sql.SQL("ALTER SCHEMA public OWNER TO {}").format(sql.Identifier(owner)))
        if migrator == "table owner":
            p = fx.connection_params()
            from sqlalchemy.engine import URL

            url = URL.create("postgresql+psycopg2", username=owner, password=owner_pw, host=p["host"],
                             port=p["port"], database=dbname).render_as_string(hide_password=False)
        else:
            url = fx.superuser_url(dbname)

        def alembic(*args):
            result = fx.run_python(["-m", "alembic", *args], fx.dev_env(url))
            assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]

        alembic("upgrade", PREVIOUS)
        with fx.connect(dbname).cursor() as cur:
            seeded = _seed_history(cur)
            if migrator == "table owner":
                cur.execute("SELECT tableowner FROM pg_tables WHERE tablename = 'resource_usage_events'")
                assert cur.fetchone()[0] == owner
                cur.execute("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'resource_usage_events'")
                assert cur.fetchone()[0] is True  # the owner is under the tenant policy
        before_content, before_whole = _content(dbname), _whole_table(dbname)

        alembic("upgrade", REVISION)
        assert _content(dbname) == before_content  # no row, amount or user changed (25.4 step 3)
        conn = fx.connect(dbname)
        with conn.cursor() as cur:
            cur.execute("SELECT id, actor_user_id, recording_actor_id, attribution_status FROM resource_usage_events")
            state = {row[0]: row[1:] for row in cur.fetchall()}
        conn.close()
        users = seeded["users"]
        for label, actor, _audits, _currency, _amount, recorder, expected in CASES:
            assert state[seeded["ids"][label]] == (users[actor], users[recorder], expected), label
        (snapshot, stored_sha, real_sha), = _report(dbname)
        assert stored_sha == real_sha
        recorder_known = sum(1 for case in CASES if case[5] is not None)
        _check_report(snapshot, recorder_known)

        # downgrade: the table is exactly what it was, the report row is gone
        alembic("downgrade", PREVIOUS)
        assert _whole_table(dbname) == before_whole
        assert _report(dbname) == []
        # upgrade again: the same classification and the same report
        alembic("upgrade", REVISION)
        (again, again_sha, _real), = _report(dbname)
        assert again == snapshot and again_sha == stored_sha

        # the operator's command prints the stored report, its SHA-256 check and a recount (25.4 step 4)
        printed = fx.run_python(["-m", "app.cli", "attribution-report"], fx.dev_env(url))
        assert printed.returncode == 0, printed.stdout[-2000:] + printed.stderr[-2000:]
        shown = json.loads(printed.stdout)
        assert [(r["report"], r["sha256"], r["sha256_matches"]) for r in shown["stored"]] == [
            (snapshot, stored_sha, True)]
        assert shown["deployment_tenant_now"]["by_status"] == snapshot["tenants"][fx.DEFAULT_TENANT_ID]["by_status"]
        if migrator == "superuser":
            with fx.connect(dbname).cursor() as cur:
                cur.execute("UPDATE tenant_migration_snapshots SET snapshot = jsonb_set(snapshot, '{rule}', '\"x\"') "
                            "WHERE revision = %s", (REVISION,))
            tampered = fx.run_python(["-m", "app.cli", "attribution-report"], fx.dev_env(url))
            assert tampered.returncode == 1
            assert "does not match its SHA-256" in tampered.stderr
    finally:
        with base.cursor() as cur:
            cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(dbname)))
            cur.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(owner)))
        base.close()


def test_the_count_report_is_never_written_where_a_runtime_role_can_read_it():
    """The report holds per-tenant counts and amounts; if a runtime role could read tenant_migration_snapshots
    (a platform table, P6.10), the migration refuses before changing anything."""
    with fx.scratch_database("m1s7g") as dbname:
        fx.alembic(dbname, "upgrade", PREVIOUS)
        with fx.connect(dbname).cursor() as cur:
            cur.execute("GRANT SELECT ON public.tenant_migration_snapshots TO ms_worker")
        refused = fx.run_python(["-m", "alembic", "upgrade", REVISION], fx.dev_env(fx.superuser_url(dbname)))
        assert refused.returncode != 0
        assert "Refusing to migrate: role ms_worker has a privilege on tenant_migration_snapshots" in (
            refused.stdout + refused.stderr)
        with fx.connect(dbname).cursor() as cur:
            cur.execute("SELECT version_num FROM alembic_version")
            assert cur.fetchone()[0] == PREVIOUS
            cur.execute("SELECT count(*) FROM information_schema.columns WHERE table_name = 'resource_usage_events' "
                        "AND column_name IN ('recording_actor_id', 'attribution_status')")
            assert cur.fetchone()[0] == 0
            cur.execute("REVOKE SELECT ON public.tenant_migration_snapshots FROM ms_worker")
        fx.alembic(dbname, "upgrade", REVISION)
