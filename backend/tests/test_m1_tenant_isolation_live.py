# File Path: backend/tests/test_m1_tenant_isolation_live.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.2
# M1 S4: tenant isolation enforced by PostgreSQL row-level security, adversarial tests on a real PostgreSQL.
# SAI-MS v1.2.0-rc.3 appendix P: MS-BE-010 (acceptance 1: direct SQL as the application role reads 0 rows of
# another tenant in every tenant table and every partition; no app.tenant_id -> 0 rows or an error), P6.10 (roles,
# partitions, maintenance functions, worker jobs, cross-tenant foreign keys), MS-BE-027 (platform role reads no
# tenant row), MS-BE-031 acceptance 1-4 (privileges and attributes of the four roles), SAI 20.2 SI-3.
#
# A scratch database is migrated and seeded (tenant A = the default tenant), then tenant B is added with rows in
# every tenant table, and tenant A gets the same. The application role (ms_app), the worker role (ms_worker), the
# maintenance role and the platform role log in with their own login roles. The API runs as ms_app for tenant A.
# No public registration is used (MS-D08).

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import psycopg2
import psycopg2.errors
import pytest
from psycopg2 import sql

from tests import m1_tenant_fixtures as fx

pytestmark = pytest.mark.live

TENANT_A = fx.DEFAULT_TENANT_ID
TENANT_B = "6d5f1c0e-3a1b-4c8e-9f00-0000000000b2"
ROWS = 3
ROLES = ("ms_app", "ms_worker", "ms_maintenance", "ms_platform")
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "ChangeThisPassword!"  # the development seed admin's public example password


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    logins = {}
    stack = []
    with fx.scratch_database("m1iso") as dbname:
        init = fx.run_python(["-m", "app.migrate"],
                             fx.dev_env(fx.superuser_url(dbname), DEFAULT_ADMIN_PASSWORD=ADMIN_PASSWORD))
        assert init.returncode == 0, init.stdout[-3000:] + init.stderr[-3000:]
        conn = fx.connect(dbname)
        with conn.cursor() as cur:
            # SI-3 (revision e6f9b2c7a456, auditor W L-1): the database refuses a second tenant. This scratch
            # database is the cross-tenant test bed SI-3 itself calls for, so the guard is removed here, as the
            # revision of MS-BE-031 will remove it (test_m1_runtime_roles_live checks the guard).
            cur.execute("DROP INDEX tenants_si3_single_tenant")
            cur.execute("INSERT INTO tenants (id, name, status) VALUES (%s, 'Tenant B', 'ACTIVE')", (TENANT_B,))
            for offset in (1, 2):
                cur.execute("SELECT public.maint_create_partition((date_trunc('month', now()) - make_interval("
                            "months => %s))::date)", (offset,))
            fx.populate(cur, ROWS, tag="a", tenant_id=TENANT_A)
            fx.populate(cur, ROWS, tag="b", tenant_id=TENANT_B)
        for role in ROLES:
            manager = fx.runtime_login(role)
            logins[role] = manager.__enter__()
            stack.append(manager)
        try:
            yield {"db": dbname, "conn": conn, "logins": logins, "tmp": tmp_path_factory.mktemp("m1iso")}
        finally:
            conn.close()
            for manager in reversed(stack):
                manager.__exit__(None, None, None)


def _login_conn(world, role: str, autocommit: bool = False):
    login, password = world["logins"][role]
    return fx.connect(world["db"], autocommit=autocommit, user=login, password=password)


def _set_tenant(cur, tenant: str, local: bool = True) -> None:
    cur.execute("SELECT set_config('app.tenant_id', %s, %s)", (tenant, local))


def _as_superuser(world, query: str, params=()):
    with world["conn"].cursor() as cur:
        cur.execute(query, params)
        return cur.fetchall()


def _tenant_tables(world) -> list[str]:
    with world["conn"].cursor() as cur:
        return fx.tenant_tables(cur)


def _b_state(world) -> dict[str, str]:
    """A digest of every row of tenant B, per table (superuser read, row-level security does not apply)."""
    state = {}
    with world["conn"].cursor() as cur:
        for table in fx.tenant_tables(cur):
            cur.execute(
                sql.SQL("SELECT count(*), md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), '')) "
                        "FROM public.{} t WHERE tenant_id = %s").format(sql.Identifier(table)),
                (TENANT_B,),
            )
            state[table] = cur.fetchone()
    return state


# --- schema facts ---------------------------------------------------------------------------------------------------
def test_every_tenant_table_has_forced_row_level_security_and_the_tenant_policy(world):
    tables = _tenant_tables(world)
    assert len(tables) >= 42
    rows = _as_superuser(
        world,
        "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
        "(SELECT count(*) FROM pg_policy p WHERE p.polrelid = c.oid AND p.polname = 'tenant_isolation' "
        " AND pg_get_expr(p.polqual, p.polrelid) LIKE '%%tenant_id = (current_setting(''app.tenant_id''%%' "
        " AND pg_get_expr(p.polwithcheck, p.polrelid) LIKE '%%tenant_id = (current_setting(''app.tenant_id''%%'), "
        "(SELECT count(*) FROM pg_policy p WHERE p.polrelid = c.oid), "
        "(SELECT attnotnull FROM pg_attribute WHERE attrelid = c.oid AND attname = 'tenant_id') "
        "FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relname = ANY(%s)",
        (tables,),
    )
    assert len(rows) == len(tables)
    for name, enabled, forced, tenant_policies, policies, notnull in rows:
        assert (enabled, forced, tenant_policies, policies, notnull) == (True, True, 1, 1, True), name
    partitions = _as_superuser(
        world,
        "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_inherits i "
        "JOIN pg_class c ON c.oid = i.inhrelid WHERE i.inhparent = 'public.usage_events'::regclass",
    )
    assert len(partitions) >= 6  # 2 earlier months, the current one and 3 ahead
    assert all(enabled and forced for _name, enabled, forced in partitions), partitions


def test_every_table_of_the_models_is_a_tenant_table_with_rows_of_both_tenants(world):
    from app.db.base import Base
    from app.models import entities  # noqa: F401 - registers every table

    tables = set(_tenant_tables(world))
    assert set(Base.metadata.tables) - fx.PLATFORM_TABLES <= tables
    counts = dict(
        _as_superuser(world, "SELECT 'x', 0")  # placeholder replaced below
    )
    counts = {}
    with world["conn"].cursor() as cur:
        for table in tables:
            cur.execute(sql.SQL("SELECT count(*) FILTER (WHERE tenant_id = %s), count(*) FILTER (WHERE tenant_id = %s) "
                                "FROM public.{}").format(sql.Identifier(table)), (TENANT_A, TENANT_B))
            counts[table] = cur.fetchone()
    assert all(a >= 1 and b >= 1 for a, b in counts.values()), counts


def test_every_unique_key_has_a_tenant_scoped_twin(world):
    """P6.10 step 6: each unique key of a tenant table also exists as a unique index on (tenant_id, the same
    columns); the old global key stays until step 8 (next release)."""
    rows = _as_superuser(
        world,
        "SELECT c.relname, i.relname, ARRAY(SELECT a.attname::text FROM unnest(ix.indkey::int2[]) WITH ORDINALITY "
        "k(n, o) JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.n ORDER BY k.o) "
        "FROM pg_index ix JOIN pg_class i ON i.oid = ix.indexrelid JOIN pg_class c ON c.oid = ix.indrelid "
        "WHERE c.relnamespace = 'public'::regnamespace AND ix.indisunique AND NOT ix.indisprimary "
        "AND c.relkind = 'r' AND NOT c.relispartition AND c.relname = ANY(%s)",
        (_tenant_tables(world),),
    )
    by_table: dict[str, set[tuple]] = {}
    for table, _index, columns in rows:
        by_table.setdefault(table, set()).add(tuple(columns))
    global_keys = [(table, index, tuple(columns)) for table, index, columns in rows if "tenant_id" not in columns]
    assert len(global_keys) >= 25  # users.email, users.employee_no, departments.name, projects.code, ...
    for table, index, columns in global_keys:
        assert ("tenant_id", *columns) in by_table[table], (table, index)
        twin = [i for t, i, c in rows if t == table and tuple(c) == ("tenant_id", *columns)]
        assert twin and twin[0].endswith("_per_tenant"), (table, index, twin)
    assert ("users", "users_email_key", ("email",)) in global_keys  # kept until step 8


# --- MS-BE-031 acceptance 1-4: roles and privileges -----------------------------------------------------------------
def test_application_roles_can_read_only_forced_rls_tenant_tables_or_platform_tables(world):
    tables = set(_tenant_tables(world))
    rows = _as_superuser(
        world,
        "SELECT r.rolname, n.nspname, c.relname, c.relforcerowsecurity "
        "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace CROSS JOIN pg_roles r "
        "WHERE r.rolname = ANY(%s) AND c.relkind IN ('r', 'p', 'v', 'm', 'f') "
        "AND n.nspname NOT IN ('pg_catalog', 'information_schema') "
        "AND has_table_privilege(r.oid, c.oid, 'SELECT')",
        (list(ROLES),),
    )
    readable = {(role, f"{schema}.{name}", forced) for role, schema, name, forced in rows}
    for role, qualified, forced in readable:
        name = qualified.split(".", 1)[1]
        if role == "ms_platform":
            assert qualified in {"public.tenants", "public.platform_audit_logs"}, (role, qualified)
        else:
            assert role in {"ms_app", "ms_worker"}, (role, qualified)
            assert name in tables and forced, (role, qualified)
    readable_by = {role for role, _q, _f in readable}
    assert "ms_maintenance" not in readable_by
    # audit_logs is INSERT only (MS-BE-024); no application role reads a platform table or a partition
    for role in ("ms_app", "ms_worker"):
        assert (role, "public.audit_logs", True) not in readable
        assert not any(q.startswith("public.usage_events_") for r, q, _f in readable if r == role)
        assert not any(q in {f"public.{t}" for t in fx.PLATFORM_TABLES} for r, q, _f in readable if r == role)


def test_the_four_roles_have_no_bypass_and_own_nothing(world):
    rows = _as_superuser(
        world,
        "SELECT rolname, rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolreplication, "
        "(SELECT count(*) FROM pg_class c WHERE c.relowner = r.oid), "
        "(SELECT count(*) FROM pg_namespace n WHERE n.nspowner = r.oid), "
        "(SELECT count(*) FROM pg_proc p WHERE p.proowner = r.oid) "
        "FROM pg_roles r WHERE rolname = ANY(%s) ORDER BY 1",
        (list(ROLES),),
    )
    assert [row[0] for row in rows] == sorted(ROLES)
    for row in rows:
        assert row[1:] == (False, False, False, False, False, 0, 0, 0), row


def test_application_roles_cannot_touch_platform_tables_or_partitions(world):
    for role in ("ms_app", "ms_worker"):
        conn = _login_conn(world, role)
        try:
            for statement in (
                "SELECT count(*) FROM tenants",
                "INSERT INTO tenants (id, name) VALUES (gen_random_uuid(), 'x')",
                "SELECT count(*) FROM platform_audit_logs",
                "SELECT count(*) FROM tenant_migration_snapshots",
                "SELECT count(*) FROM tenant_backfill_progress",
                "SELECT count(*) FROM alembic_version",
                "SELECT count(*) FROM audit_logs",
                "SELECT count(*) FROM " + _as_superuser(world, "SELECT min(c.relname) FROM pg_inherits i JOIN pg_class c "
                                                               "ON c.oid = i.inhrelid WHERE i.inhparent = "
                                                               "'public.usage_events'::regclass")[0][0],
                "SELECT public.maint_create_partition(current_date)",
                "SELECT public.tenant_migration_snapshot()",
                "SELECT public.tenant_backfill_batch('users', 10)",
                "CREATE TABLE public.m1_probe (id int)",
                "ALTER TABLE users DISABLE ROW LEVEL SECURITY",
                "DROP POLICY tenant_isolation ON users",
                "TRUNCATE users",
                "DELETE FROM users",
                "SET ROLE postgres",
            ):
                with conn.cursor() as cur:
                    _set_tenant(cur, TENANT_A)
                    with pytest.raises(psycopg2.Error) as refused:
                        cur.execute(statement)
                    assert refused.value.pgcode in {"42501", "42P01", "22023"}, (role, statement, refused.value.pgcode)
                conn.rollback()
            with conn.cursor() as cur:
                if role == "ms_app":
                    with pytest.raises(psycopg2.Error) as refused:
                        cur.execute("SELECT public.worker_active_tenants()")
                    assert refused.value.pgcode == "42501"
                else:
                    cur.execute("SELECT public.worker_active_tenants()")
                    assert sorted(str(row[0]) for row in cur.fetchall()) == sorted([TENANT_A, TENANT_B])
            conn.rollback()
        finally:
            conn.close()


# --- MS-BE-010 acceptance 1: direct SQL as the application role ----------------------------------------------------
@pytest.mark.parametrize("role", ["ms_app", "ms_worker"])
def test_direct_sql_reads_zero_rows_of_the_other_tenant_in_every_table(world, role):
    tables = _tenant_tables(world)
    conn = _login_conn(world, role)
    try:
        for own, other in ((TENANT_A, TENANT_B), (TENANT_B, TENANT_A)):
            with conn.cursor() as cur:
                _set_tenant(cur, own)
                for table in tables:
                    if table == "audit_logs":
                        continue  # INSERT only: no read path at all
                    cur.execute(sql.SQL("SELECT count(*), count(*) FILTER (WHERE tenant_id = %s), "
                                        "count(*) FILTER (WHERE tenant_id <> %s) FROM public.{}").format(
                        sql.Identifier(table)), (other, own))
                    total, of_other, not_own = cur.fetchone()
                    expected = _as_superuser(world, sql.SQL("SELECT count(*) FROM public.{} WHERE tenant_id = %s")
                                             .format(sql.Identifier(table)).as_string(world["conn"]), (own,))[0][0]
                    assert (total, of_other, not_own) == (expected, 0, 0), (role, own, table)
                    # a filter on the other tenant's ids finds nothing either
                    if "id" in _columns(world, table):
                        ids = [r[0] for r in _as_superuser(world, sql.SQL("SELECT id FROM public.{} WHERE tenant_id = %s")
                                                           .format(sql.Identifier(table)).as_string(world["conn"]),
                                                           (other,))]
                        cur.execute(sql.SQL("SELECT count(*) FROM public.{} WHERE id = ANY(%s)").format(
                            sql.Identifier(table)), (ids,))
                        assert cur.fetchone()[0] == 0, (role, table)
            conn.rollback()
    finally:
        conn.close()


def _columns(world, table: str) -> set[str]:
    return {r[0] for r in _as_superuser(world, "SELECT column_name FROM information_schema.columns "
                                               "WHERE table_schema = 'public' AND table_name = %s", (table,))}


def test_joins_across_every_foreign_key_return_no_row_of_the_other_tenant(world):
    fks = _as_superuser(
        world,
        "SELECT ch.relname, a.attname, par.relname FROM pg_constraint con "
        "JOIN pg_class ch ON ch.oid = con.conrelid JOIN pg_class par ON par.oid = con.confrelid "
        "JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = con.conkey[2] "
        "WHERE con.contype = 'f' AND con.conparentid = 0 AND array_length(con.conkey, 1) = 2 "
        "AND ch.relnamespace = 'public'::regnamespace AND con.conname LIKE '%%\\_tenant'",
    )
    assert len(fks) >= 80  # every foreign key between tenant tables is tenant-scoped
    conn = _login_conn(world, "ms_app")
    try:
        with conn.cursor() as cur:
            _set_tenant(cur, TENANT_A)
            for child, column, parent in fks:
                if "audit_logs" in (child, parent):
                    continue
                # an outer join from the parent side too: the other tenant's children never appear
                cur.execute(sql.SQL(
                    "SELECT count(*) FILTER (WHERE c.tenant_id <> %s OR p.tenant_id <> %s) "
                    "FROM public.{} p FULL JOIN public.{} c ON c.{} = p.id"
                ).format(sql.Identifier(parent), sql.Identifier(child), sql.Identifier(column)), (TENANT_A, TENANT_A))
                assert cur.fetchone()[0] == 0, (child, column, parent)
    finally:
        conn.rollback()
        conn.close()


def test_missing_tenant_context_fails_closed(world):
    tables = [t for t in _tenant_tables(world) if t != "audit_logs"]
    for role in ("ms_app", "ms_worker"):
        conn = _login_conn(world, role)
        try:
            for table in tables:
                # never set in this session, then set to '' (what a finished SET LOCAL leaves behind)
                for setup in (None, ""):
                    with conn.cursor() as cur:
                        if setup is not None:
                            cur.execute("SELECT set_config('app.tenant_id', '', false)")
                        with pytest.raises(psycopg2.Error) as refused:
                            cur.execute(sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(table)))
                        assert refused.value.pgcode in {"42704", "22P02"}, (role, table, refused.value.pgcode)
                    conn.rollback()
            # writes without a tenant fail too
            with conn.cursor() as cur:
                with pytest.raises(psycopg2.Error):
                    cur.execute("INSERT INTO usage_purposes (code, name) VALUES ('m1_no_tenant', 'x')")
            conn.rollback()
            # a tenant that is not a UUID is an error, not a match
            with conn.cursor() as cur:
                _set_tenant(cur, "not-a-uuid")
                with pytest.raises(psycopg2.errors.InvalidTextRepresentation):
                    cur.execute("SELECT count(*) FROM users")
            conn.rollback()
        finally:
            conn.close()


def test_cross_tenant_writes_are_refused_and_change_nothing(world):
    before = _b_state(world)
    b_user = _as_superuser(world, "SELECT min(id) FROM users WHERE tenant_id = %s", (TENANT_B,))[0][0]
    b_dept = _as_superuser(world, "SELECT min(id) FROM departments WHERE tenant_id = %s", (TENANT_B,))[0][0]
    b_lava = _as_superuser(world, "SELECT min(id) FROM lava_connections WHERE tenant_id = %s", (TENANT_B,))[0][0]
    a_user = _as_superuser(world, "SELECT min(id) FROM users WHERE tenant_id = %s", (TENANT_A,))[0][0]
    a_dept = _as_superuser(world, "SELECT min(id) FROM departments WHERE tenant_id = %s", (TENANT_A,))[0][0]
    conn = _login_conn(world, "ms_app")
    try:
        def refused(statement, params=(), codes=("42501",)):
            with conn.cursor() as cur:
                _set_tenant(cur, TENANT_A)
                with pytest.raises(psycopg2.Error) as caught:
                    cur.execute(statement, params)
            conn.rollback()
            assert caught.value.pgcode in codes, (statement, caught.value.pgcode, str(caught.value))

        def affected(statement, params=()) -> int:
            with conn.cursor() as cur:
                _set_tenant(cur, TENANT_A)
                cur.execute(statement, params)
                count = cur.rowcount
            conn.rollback()
            return count

        # insert a row of tenant B from tenant A's transaction: the policy's WITH CHECK refuses it
        refused("INSERT INTO usage_purposes (tenant_id, code, name) VALUES (%s, 'm1_cross', 'x')", (TENANT_B,))
        # insert an own row that references tenant B's rows: the tenant-scoped foreign keys refuse it
        refused("INSERT INTO approval_requests (requester_id, request_type, target_type, reason, status, "
                "payload_json) VALUES (%s, 'MODEL_ACCESS', 'MODEL', 'm1', 'PENDING', '{}'::jsonb)", (b_user,),
                codes=("23503",))
        refused("UPDATE users SET department_id = %s WHERE id = %s", (b_dept, a_user), codes=("23503",))
        refused("UPDATE users SET manager_id = %s WHERE id = %s", (b_user, a_user), codes=("23503",))
        # move an own row to tenant B: refused by WITH CHECK
        refused("UPDATE departments SET tenant_id = %s WHERE id = %s", (TENANT_B, a_dept))
        # update or delete tenant B's rows by id: nothing matches
        assert affected("UPDATE users SET name = 'm1 cross' WHERE id = %s", (b_user,)) == 0
        assert affected("UPDATE departments SET name = 'm1 cross' WHERE id = %s", (b_dept,)) == 0
        assert affected("DELETE FROM lava_connections WHERE id = %s", (b_lava,)) == 0
        assert affected("DELETE FROM lava_connections WHERE tenant_id = %s", (TENANT_B,)) == 0
        # copy tenant B's rows with INSERT ... SELECT: the SELECT sees none of them
        assert affected("INSERT INTO usage_purposes (code, name) SELECT code || '_copy', name FROM usage_purposes "
                        "WHERE tenant_id = %s", (TENANT_B,)) == 0
        # privileges the role does not have at all
        refused("DELETE FROM users WHERE id = %s", (b_user,))
        refused("TRUNCATE lava_connections")
    finally:
        conn.close()
    assert _b_state(world) == before


def test_sequences_are_usable_but_cannot_be_moved(world):
    conn = _login_conn(world, "ms_app")
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT nextval('users_id_seq'), currval('users_id_seq')")
            first, current = cur.fetchone()
            assert first == current
        conn.rollback()
        for statement in ("SELECT setval('users_id_seq', 1)", "ALTER SEQUENCE users_id_seq RESTART",
                          "SELECT nextval('platform_audit_logs_id_seq')", "SELECT nextval('tenant_migration_snapshots_id_seq')"):
            with conn.cursor() as cur:
                with pytest.raises(psycopg2.Error) as caught:
                    cur.execute(statement)
                assert caught.value.pgcode == "42501", statement
            conn.rollback()
    finally:
        conn.close()


def test_tenant_id_default_is_the_transactions_tenant(world):
    conn = _login_conn(world, "ms_app")
    try:
        with conn.cursor() as cur:
            _set_tenant(cur, TENANT_B)
            cur.execute("INSERT INTO usage_purposes (code, name, status) VALUES (%s, 'm1', 'ACTIVE') "
                        "RETURNING tenant_id",
                        (f"m1_default_{uuid.uuid4().hex[:8]}",))
            assert str(cur.fetchone()[0]) == TENANT_B
        conn.rollback()
    finally:
        conn.close()


# --- maintenance and platform roles ----------------------------------------------------------------------------------
def test_maintenance_role_reads_no_tenant_table_and_every_function_is_audited(world):
    conn = _login_conn(world, "ms_maintenance")
    try:
        for table in _tenant_tables(world):
            # with a tenant set, the planner can evaluate the policy and the privilege check refuses (42501);
            # without one, planning already fails on the policy's current_setting (42704) - refused either way
            for tenant, codes in ((TENANT_A, {"42501"}), (None, {"42501", "42704", "22P02"})):
                with conn.cursor() as cur:
                    if tenant:
                        _set_tenant(cur, tenant)
                    with pytest.raises(psycopg2.Error) as caught:
                        cur.execute(sql.SQL("SELECT 1 FROM public.{} LIMIT 1").format(sql.Identifier(table)))
                    assert caught.value.pgcode in codes, (table, tenant, caught.value.pgcode)
                conn.rollback()
        audit_before = _as_superuser(world, "SELECT count(*) FROM platform_audit_logs")[0][0]
        with conn.cursor() as cur:
            cur.execute("SELECT public.maint_create_partition('2031-05-17')")
            assert cur.fetchone()[0] == 1
            cur.execute("SELECT public.maint_create_partition('2031-05-01')")
            assert cur.fetchone()[0] == 0
            cur.execute("SELECT public.maint_drop_expired_partitions(1200)")
            assert cur.fetchone()[0] == 0
        conn.commit()
        rows = _as_superuser(world, "SELECT function_name, affected_rows, parameters, actor FROM platform_audit_logs "
                                    "ORDER BY id DESC LIMIT 3")
        assert [(r[0], r[1]) for r in rows] == [
            ("maint_drop_expired_partitions", 0), ("maint_create_partition", 0), ("maint_create_partition", 1)
        ]
        assert rows[2][2]["partition"] == "usage_events_2031_05"
        assert all(r[3] == world["logins"]["ms_maintenance"][0] for r in rows)
        assert _as_superuser(world, "SELECT count(*) FROM platform_audit_logs")[0][0] == audit_before + 3
        part = _as_superuser(world, "SELECT relrowsecurity, relforcerowsecurity, "
                                    "has_table_privilege('ms_app', oid, 'SELECT'), "
                                    "has_table_privilege('ms_worker', oid, 'INSERT') FROM pg_class "
                                    "WHERE relname = 'usage_events_2031_05'")
        assert part == [(True, True, False, False)]
        # dropping: a partition older than the retention goes, and is audited with its count
        with conn.cursor() as cur:
            cur.execute("SELECT public.maint_create_partition('2001-01-01')")
            cur.execute("SELECT public.maint_drop_expired_partitions(12)")
            assert cur.fetchone()[0] == 1
        conn.commit()
        assert _as_superuser(world, "SELECT to_regclass('public.usage_events_2001_01')") == [(None,)]
        last = _as_superuser(world, "SELECT affected_rows, parameters->'dropped' FROM platform_audit_logs "
                                    "ORDER BY id DESC LIMIT 1")[0]
        assert last == (1, ["usage_events_2001_01"])
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.Error) as caught:
                cur.execute("SELECT public.worker_active_tenants()")
            assert caught.value.pgcode == "42501"
        conn.rollback()
    finally:
        conn.close()
    # the platform audit is append-only, even for the owner
    with world["conn"].cursor() as cur:
        for statement in ("UPDATE platform_audit_logs SET affected_rows = 9", "DELETE FROM platform_audit_logs",
                          "TRUNCATE platform_audit_logs"):
            with pytest.raises(psycopg2.Error) as caught:
                cur.execute(statement)
            assert "append-only" in str(caught.value)


def test_platform_role_reads_tenants_but_no_tenant_row(world):
    conn = _login_conn(world, "ms_platform")
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM tenants")
            assert cur.fetchone()[0] == 2
        for table in _tenant_tables(world):
            for tenant, codes in ((None, {"42501", "42704", "22P02"}), (TENANT_A, {"42501"}), (TENANT_B, {"42501"})):
                with conn.cursor() as cur:
                    if tenant:
                        _set_tenant(cur, tenant)
                    with pytest.raises(psycopg2.Error) as caught:
                        cur.execute(sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(table)))
                    assert caught.value.pgcode in codes, (table, tenant, caught.value.pgcode)
                conn.rollback()
    finally:
        conn.close()


# --- background jobs ------------------------------------------------------------------------------------------------
WORKER_PROBE = r"""
import json
from sqlalchemy import text
from app import worker

samples = []


def wrap(name, real):
    def probe(db, *args, **kwargs):
        job = args[0] if args and hasattr(args[0], "tenant_id") else None
        samples.append({
            "kind": name,
            "job": getattr(job, "id", None),
            "tenant": str(job.tenant_id) if job is not None else None,
            "guc": db.execute(text("SELECT current_setting('app.tenant_id', true)")).scalar(),
            "role": db.execute(text("SELECT current_user")).scalar(),
        })
        return real(db, *args, **kwargs)
    return probe


# every database transaction the worker runs for a tenant goes through one of these
for name in ("process_export_job", "rebuild_daily_summary", "rebuild_resource_limit_states",
             "cleanup_expired_assistant_messages"):
    setattr(worker, name, wrap(name, getattr(worker, name)))
worker.run_worker_tick()
print(json.dumps(samples))
"""


def test_worker_runs_each_job_under_its_own_tenant_only(world):
    """P6.10: sampled worker transactions have app.tenant_id set (100%), each job runs under its own tenant, as
    ms_worker; export files go to tenants/{tenant_id}/ and hold only that tenant's rows."""
    exports = world["tmp"] / "exports"
    jobs = {}
    aggregations = {}
    with world["conn"].cursor() as cur:
        # every other pending job of the fixture rows is finished first, so the probe sees only these
        cur.execute("UPDATE export_jobs SET status = 'SUCCESS' WHERE status = 'PENDING'")
        cur.execute("UPDATE aggregation_jobs SET status = 'SUCCESS' WHERE status = 'PENDING'")
        for tenant in (TENANT_A, TENANT_B):
            cur.execute(
                "INSERT INTO export_jobs (tenant_id, requester_user_id, export_type, filters_json, status) "
                "SELECT %s, min(id), 'COST_LEDGER', '{}'::jsonb, 'PENDING' FROM users WHERE tenant_id = %s "
                "RETURNING id",
                (tenant, tenant),
            )
            jobs[tenant] = cur.fetchone()[0]
            cur.execute(
                "INSERT INTO aggregation_jobs (tenant_id, job_type, period_start, period_end, status, "
                "idempotency_key, processed_rows) VALUES (%s, 'DAILY', now(), now(), 'PENDING', %s, 0) RETURNING id",
                (tenant, f"m1-probe-{uuid.uuid4().hex[:8]}"),
            )
            aggregations[tenant] = cur.fetchone()[0]
    login, password = world["logins"]["ms_worker"]
    from sqlalchemy.engine import make_url

    worker_url = make_url(fx.superuser_url(world["db"])).set(username=login, password=password).render_as_string(
        hide_password=False)
    result = fx.run_python(["-c", WORKER_PROBE], fx.dev_env(fx.superuser_url(world["db"]),
                                                             WORKER_DATABASE_URL=worker_url, EXPORT_DIR=str(exports)))
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]
    samples = json.loads(result.stdout.strip().splitlines()[-1])
    # 4 kinds of work x 2 tenants, every one with the tenant set and as ms_worker
    assert len(samples) == 8, samples
    assert all(s["role"] == "ms_worker" and s["guc"] in (TENANT_A, TENANT_B) for s in samples), samples
    assert sorted((s["kind"], s["guc"]) for s in samples) == sorted(
        (kind, tenant) for kind in ("process_export_job", "rebuild_daily_summary", "rebuild_resource_limit_states",
                                    "cleanup_expired_assistant_messages") for tenant in (TENANT_A, TENANT_B)
    )
    exports_seen = sorted((s["job"], s["guc"], s["tenant"]) for s in samples if s["kind"] == "process_export_job")
    assert exports_seen == sorted((jobs[t], t, t) for t in (TENANT_A, TENANT_B))
    for tenant, tag, other in ((TENANT_A, "a", "b"), (TENANT_B, "b", "a")):
        status, path = _as_superuser(world, "SELECT status, file_path FROM export_jobs WHERE id = %s", (jobs[tenant],))[0]
        assert status == "SUCCESS"
        assert Path(path).resolve().is_relative_to((exports / "tenants" / tenant).resolve())
        content = Path(path).read_text(encoding="utf-8")
        assert f"_{tag}_" in content and f"_{other}_" not in content
        status, = _as_superuser(world, "SELECT status FROM aggregation_jobs WHERE id = %s", (aggregations[tenant],))[0]
        assert status == "SUCCESS"


def test_a_job_without_a_tenant_cannot_be_queued_and_a_foreign_job_is_dead_lettered(world):
    # every kind of background job (export_jobs, aggregation_jobs): a job without tenant_id cannot exist, so it
    # runs 0 times (the row is refused on insert; the column is NOT NULL and its default is the writer's tenant)
    with world["conn"].cursor() as cur:
        for statement in (
            "INSERT INTO export_jobs (tenant_id, requester_user_id, export_type, filters_json, status) "
            "SELECT NULL, min(id), 'COST_LEDGER', '{}'::jsonb, 'PENDING' FROM users",
            "INSERT INTO aggregation_jobs (tenant_id, job_type, period_start, period_end, status, idempotency_key, "
            "processed_rows) VALUES (NULL, 'DAILY', now(), now(), 'PENDING', 'm1-null-tenant', 0)",
        ):
            with pytest.raises(psycopg2.errors.NotNullViolation) as caught:
                cur.execute(statement)
            assert caught.value.diag.column_name == "tenant_id", statement
    conn = _login_conn(world, "ms_worker")
    try:
        for statement in (
            "INSERT INTO aggregation_jobs (job_type, period_start, period_end, status, idempotency_key, "
            "processed_rows) VALUES ('DAILY', now(), now(), 'PENDING', 'm1-no-guc', 0)",
            "INSERT INTO export_jobs (requester_user_id, export_type, filters_json, status) "
            "VALUES (1, 'COST_LEDGER', '{}'::jsonb, 'PENDING')",
        ):
            with conn.cursor() as cur:  # no tenant in the worker's transaction: refused by the policy
                with pytest.raises(psycopg2.Error) as caught:
                    cur.execute(statement)
                assert caught.value.pgcode in {"42704", "22P02"}, (statement, caught.value.pgcode)
            conn.rollback()
    finally:
        conn.close()
    # the worker's own guard: a job object whose tenant is not the transaction's is not run
    with world["conn"].cursor() as cur:
        cur.execute("INSERT INTO aggregation_jobs (tenant_id, job_type, period_start, period_end, status, "
                    "idempotency_key, processed_rows) VALUES (%s, 'DAILY', now(), now(), 'PENDING', %s, 0) "
                    "RETURNING id",
                    (TENANT_A, f"m1-guard-{uuid.uuid4().hex[:8]}"))
        job_id = cur.fetchone()[0]
    login, password = world["logins"]["ms_worker"]
    from sqlalchemy.engine import make_url

    worker_url = make_url(fx.superuser_url(world["db"])).set(username=login, password=password).render_as_string(
        hide_password=False)
    script = (
        "import uuid\n"
        "from app.db.session import WorkerSessionLocal\n"
        "from app.db.tenancy import tenant_context\n"
        "from app.models.entities import AggregationJob\n"
        "from app import worker\n"
        f"with tenant_context('{TENANT_A}'):\n"
        "    db = WorkerSessionLocal()\n"
        f"    job = db.get(AggregationJob, {job_id})\n"
        "    from sqlalchemy.orm.attributes import set_committed_value\n"
        f"    set_committed_value(job, 'tenant_id', uuid.UUID('{TENANT_B}'))\n"
        f"    ran = worker.job_may_run(db, job, uuid.UUID('{TENANT_A}'))\n"
        "    db.commit()\n"
        "    print('ran', ran)\n"
    )
    result = fx.run_python(["-c", script], fx.dev_env(fx.superuser_url(world["db"]), WORKER_DATABASE_URL=worker_url))
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    assert "ran False" in result.stdout
    status, message, tenant = _as_superuser(world, "SELECT status, error_message, tenant_id::text FROM aggregation_jobs "
                                                   "WHERE id = %s", (job_id,))[0]
    # the loaded job claims tenant B (set as if read from the row, not as a change to write); the guard does not
    # run it and stores FAILED / DEAD_LETTER on the job's own row, which stays in tenant A
    assert status == "FAILED" and message.startswith("DEAD_LETTER") and tenant == TENANT_A
    assert _as_superuser(world, "SELECT count(*) FROM audit_logs WHERE action = 'WORKER_JOB_DEAD_LETTER' "
                                "AND resource_id = %s AND tenant_id = %s", (str(job_id), TENANT_A))[0][0] == 1


# --- the API (tenant A) never shows or changes tenant B's rows ------------------------------------------------------
def _http(port: int, method: str, path: str, token: str | None = None, payload=None) -> tuple[int, str]:
    body = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


PATH_TABLES = {
    "users": "users", "departments": "departments", "projects": "projects", "api-keys": "api_keys",
    "ai-accounts": "ai_accounts", "asset-contracts": "asset_contracts", "approval-requests": "approval_requests",
    "usage-purposes": "usage_purposes", "work-outputs": "work_outputs", "resource-limits": "resource_limit_states",
    "resource-usage-events": "resource_usage_events", "models": "models", "assistant": "assistant_conversations",
    "lava": "lava_connections",
}


def test_the_api_of_tenant_a_never_returns_or_changes_rows_of_tenant_b(world):
    login, password = world["logins"]["ms_app"]
    from sqlalchemy.engine import make_url

    app_url = make_url(fx.superuser_url(world["db"])).set(username=login, password=password).render_as_string(
        hide_password=False)
    port = _free_port()
    env = fx.dev_env(fx.superuser_url(world["db"]), APP_DATABASE_URL=app_url, DEFAULT_ADMIN_PASSWORD=ADMIN_PASSWORD,
                     EXPORT_DIR=str(world["tmp"] / "api-exports"))
    api_log = world["tmp"] / "api.log"
    api_out = api_log.open("w", encoding="utf-8")
    api = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
                           cwd=fx.BACKEND_DIR, env=env, stdout=api_out, stderr=subprocess.STDOUT, text=True)

    def log_tail() -> str:
        api_out.flush()
        return api_log.read_text(encoding="utf-8", errors="replace")[-4000:]

    try:
        deadline = time.time() + 120
        while True:
            assert api.poll() is None, log_tail()
            try:
                if _http(port, "GET", "/healthz")[0] == 200:
                    break
            except OSError:
                pass
            assert time.time() < deadline
            time.sleep(1)
        status, body = _http(port, "POST", "/auth/login", payload={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
        assert status == 200, body
        token = json.loads(body)["access_token"]
        # tenant B's users cannot sign in on tenant A (their row is not visible there). Positive control: the same
        # credentials on a tenant-A row sign in.
        for tenant, local in ((TENANT_A, "m1-login-a"), (TENANT_B, "m1-login-b")):
            _as_superuser(world, "INSERT INTO users (tenant_id, employee_no, name, email, password_hash, department_id, "
                                 "role, status, credential_version, credential_env, credential_policy_version) "
                                 "SELECT %s, %s, %s, %s, a.password_hash, (SELECT min(id) FROM departments WHERE "
                                 "tenant_id = %s), 'EMPLOYEE', 'ACTIVE', a.credential_version, a.credential_env, "
                                 "a.credential_policy_version FROM users a WHERE a.email = %s RETURNING id",
                          (tenant, local, local, f"{local}@example.com", tenant, ADMIN_EMAIL))
        assert _http(port, "POST", "/auth/login",
                     payload={"email": "m1-login-a@example.com", "password": ADMIN_PASSWORD})[0] == 200
        assert _http(port, "POST", "/auth/login",
                     payload={"email": "m1-login-b@example.com", "password": ADMIN_PASSWORD})[0] == 401
        before = _b_state(world)
        status, body = _http(port, "GET", "/openapi.json")
        operations = json.loads(body)["paths"]
        checked = 0
        for path, methods in sorted(operations.items()):
            for method in methods:
                if method not in {"get", "post", "put", "patch", "delete"}:
                    continue
                if path.startswith("/auth") or path.startswith("/gateway") or "register" in path:
                    continue
                if "{" not in path:
                    if method != "get":
                        continue
                    status, body = _http(port, "GET", path, token)
                    assert status != 500, (path, body[-500:], log_tail())
                    assert "_b_" not in body and "-b-" not in body, (path, body[-500:])
                    checked += 1
                    continue
                table = PATH_TABLES.get(path.strip("/").split("/")[0])
                if table is None:
                    continue
                b_id = _as_superuser(world, sql.SQL("SELECT min(id) FROM public.{} WHERE tenant_id = %s")
                                     .format(sql.Identifier(table)).as_string(world["conn"]), (TENANT_B,))[0][0]
                concrete = "/".join(str(b_id) if part.startswith("{") else part for part in path.split("/"))
                status, body = _http(port, method.upper(), concrete, token, payload={} if method != "get" else None)
                assert status not in {200, 201, 204}, (method, path, status, body[-500:])
                assert status != 500, (method, path, body[-500:], log_tail())
                assert "_b_" not in body and "-b-" not in body, (method, path, body[-500:])
                checked += 1
        assert checked >= 40
        assert _b_state(world) == before
    finally:
        api.terminate()
        try:
            api.wait(timeout=30)
        except subprocess.TimeoutExpired:
            api.kill()
        api_out.close()


# --- M1 follow-up: auditor W L-3 and L-4 (surviving mutants W01, W02, W06, W08) -------------------------------------
def test_partition_retention_has_the_spec_floor_of_12_months(world):
    """Auditor W L-3 / W08 (MS-D136): the caller chose the retention with a floor of 1 month, so one call of
    ms_maintenance could drop every partition older than a month for every tenant. Appendix P P7.2: usage_events
    lower bound 12 months (revision e6f9b2c7a456). The refused calls drop nothing and write no audit row."""
    conn = _login_conn(world, "ms_maintenance")
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT public.maint_create_partition((date_trunc('month', now()) - interval '6 months')::date)")
        conn.commit()
        partitions = set(_as_superuser(world, "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid "
                                              "WHERE i.inhparent = 'public.usage_events'::regclass"))
        audit_before = _as_superuser(world, "SELECT count(*) FROM platform_audit_logs")[0][0]
        for months in (None, 0, 1, 6, 11):
            with conn.cursor() as cur:
                with pytest.raises(psycopg2.Error) as caught:
                    cur.execute("SELECT public.maint_drop_expired_partitions(%s)", (months,))
                assert caught.value.pgcode == "P0001", months
                assert "at least 12 months" in str(caught.value), months
            conn.rollback()
        assert set(_as_superuser(world, "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid "
                                        "WHERE i.inhparent = 'public.usage_events'::regclass")) == partitions
        assert _as_superuser(world, "SELECT count(*) FROM platform_audit_logs")[0][0] == audit_before
        with conn.cursor() as cur:
            cur.execute("SELECT public.maint_drop_expired_partitions(12)")
            assert cur.fetchone()[0] == 0  # the 6-month-old partition is kept
        conn.commit()
    finally:
        conn.close()


@pytest.mark.parametrize("status", ["PURGING", "PURGED"])
def test_the_worker_gets_no_work_for_a_purging_or_purged_tenant(world, status):
    """Auditor W L-4 / W06 (MS-D137): worker_active_tenants() must leave out tenants whose data is being or has been
    purged (P1.7). Control: SUSPENDED and TERMINATED tenants keep their data and stay listed."""
    def listed() -> list[str]:
        conn = _login_conn(world, "ms_worker")
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT public.worker_active_tenants()")
                return sorted(str(row[0]) for row in cur.fetchall())
        finally:
            conn.close()

    try:
        for kept in ("SUSPENDED", "TERMINATED"):
            _as_superuser(world, "UPDATE tenants SET status = %s WHERE id = %s RETURNING id", (kept, TENANT_B))
            assert listed() == sorted([TENANT_A, TENANT_B]), kept
        _as_superuser(world, "UPDATE tenants SET status = %s WHERE id = %s RETURNING id", (status, TENANT_B))
        assert listed() == [TENANT_A]
    finally:
        _as_superuser(world, "UPDATE tenants SET status = 'ACTIVE' WHERE id = %s RETURNING id", (TENANT_B,))


GUC_PROBE = r"""
import json
from app.core.config import load_settings_or_exit
load_settings_or_exit(process="worker")
from sqlalchemy import text
from app.db.session import engine, worker_engine
from app.db.tenancy import tenant_context

out = {}

def read_users(conn):
    try:
        return conn.execute(text("SELECT count(*) FROM users")).scalar_one()
    except Exception as exc:
        conn.rollback()
        return getattr(getattr(exc, "orig", None), "pgcode", repr(exc))

with tenant_context("__B__"):
    with worker_engine.connect() as conn:
        out["job_pid"] = conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
        out["job_users"] = read_users(conn)
        conn.commit()
with worker_engine.connect() as conn:
    out["next_pid"] = conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
    out["next_setting"] = conn.execute(text("SELECT current_setting('app.tenant_id', true)")).scalar_one()
    conn.rollback()
    out["next_users"] = read_users(conn)
    conn.rollback()
with tenant_context("__B__"):
    with engine.connect() as conn:
        out["api_job_pid"] = conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
        conn.commit()
with engine.connect() as conn:
    out["api_next_pid"] = conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
    out["api_next_setting"] = conn.execute(text("SELECT current_setting('app.tenant_id', true)")).scalar_one()
    conn.rollback()
print(json.dumps(out))
"""


def test_the_tenant_of_a_transaction_never_outlives_it_and_the_worker_has_no_default(world):
    """Auditor W L-4 / W01, W02 (MS-D137), MS-BE-010 "a transaction without app.tenant_id fails": the tenant is set
    with SET LOCAL semantics (set_config(..., true)), so a pooled connection that ran a job of tenant B carries no
    tenant into the next transaction; the worker engine has no default tenant, so that transaction reads nothing and
    fails. The API engine falls back to the deployment tenant, never to the previous transaction's."""
    from sqlalchemy.engine import make_url

    def login_url(role: str) -> str:
        login, password = world["logins"][role]
        return make_url(fx.superuser_url(world["db"])).set(username=login, password=password).render_as_string(
            hide_password=False)

    env = fx.dev_env(fx.superuser_url(world["db"]), APP_DATABASE_URL=login_url("ms_app"),
                     WORKER_DATABASE_URL=login_url("ms_worker"))
    result = fx.run_python(["-c", GUC_PROBE.replace("__B__", TENANT_B)], env, timeout=120)
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    out = json.loads(result.stdout.strip().splitlines()[-1])
    assert out["job_users"] == _users_of_b(world)
    assert out["next_pid"] == out["job_pid"]  # the same pooled connection
    assert out["next_setting"] in (None, "")
    assert out["next_users"] in ("22P02", "42704"), out  # no tenant: the policy's cast fails, nothing is read
    assert out["api_next_pid"] == out["api_job_pid"]
    assert out["api_next_setting"] == TENANT_A


def _users_of_b(world) -> int:
    return _as_superuser(world, "SELECT count(*) FROM users WHERE tenant_id = %s", (TENANT_B,))[0][0]
