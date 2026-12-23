# File Path: backend/tests/test_m1_tenant_migration_live.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.2
# M1 S3: bringing existing single-company data into the default tenant, on a real PostgreSQL.
# SAI-MS v1.2.0-rc.3 appendix P: P6.10 acceptance (merged into MS-BE-010): steps 0-7 on a database with 100,000
# seed rows covering every tenant table, 3 months of usage_events partitions and USD and TWD ledger rows -> row
# counts, exact ledger totals per currency and usage_events rows per month unchanged, 0 rows without tenant_id;
# step 4 interrupted and resumed -> the same result; steps 2, 4 and 6 each downgraded and upgraded again -> the step 5
# comparison still holds. MS-BE-020: every new migration upgrade -> downgrade -> upgrade on an empty database and on
# the 100,000-row database, row counts unchanged. The starting point is the schema of the M0 SHA accepted by the
# Owner on 2026-12-20 (9f7f143, head b5e7d2c4a961): the historical migrations are checked byte for byte against it.
# M1 follow-up (e6f9b2c7a456, auditor W L-1 and L-5): a second tenant refuses the migration; a tenant-scoped unique
# index kept by IF NOT EXISTS that is not unique, or covers other columns, refuses it too (the self-check).

import hashlib
import os

import psycopg2
import psycopg2.errors
import pytest
from psycopg2 import sql

from tests import m1_tenant_fixtures as fx

pytestmark = pytest.mark.live

TOTAL_ROWS = 100_000
NEW_REVISIONS = ["e1a4c7d2b901", "e2b5d8e3c012", "e3c6e9f4d123", "e4d7f0a5e234", "e5e8a1b6f345", "e6f9b2c7a456",
                 "e7a0c3d8b567", "e8b1d4f0a789", "e9c2f5a1b890", "ea1d4b7c2f01",
                 "eb2e5c8d3a12"]
HEAD = NEW_REVISIONS[-1]
# sha256 of the M1 S3/S4 migrations as committed in e6ee10f: the follow-up only adds e6f9b2c7a456 (MS-BE-020).
M1_S3S4_MIGRATIONS = {
    "e1a4c7d2b901": "65151f3866681db44e7e12dd1661589e781601398f3e27f5224c92f834fe3832",
    "e2b5d8e3c012": "e3c4fca5523e8a18ee9ce8dc19d2ce655664dca463413452a1d4cee91a34f4d8",
    "e3c6e9f4d123": "f9514bd0c09ba55e9d959cec25528113349a662ce9ead88e4745ecc7ccbb0723",
    "e4d7f0a5e234": "f27ae5b96297c6279a67ffc9e2b8c0a1070a239777153428db8d54c32939ad7a",
    "e5e8a1b6f345": "1ea2c18ad0d9773872e0f91897c247af2345f5330430e7fe962fa6b4c22eddac",
    # as committed in dbfdf55 (M1 S7 adds e7a0c3d8b567 and edits none of these)
    "e6f9b2c7a456": "f7c2df7adacf8d4ded2d165935628c991bc6f70d74d0493e321ddcbcda372b26",
    # as pushed with M1 S7 (M1 S8 adds e8b1d4f0a789 and edits none of these)
    "e7a0c3d8b567": "07574baa3d1c13e65080468af33735297cf9dc8c65f6931d4d7b0782caad00f2",
    # as pushed with M1 S8 in 1ce9c28 (audit Z adds e9c2f5a1b890 and edits none of these)
    "e8b1d4f0a789": "82a6be498d2d1d68e7329f300804203a8d0b607c286b93401f03f718242316d7",
    # as pushed with audit Z in e6377c0 (audit AA adds ea1d4b7c2f01 and edits none of these)
    "e9c2f5a1b890": "f44178c3f61c85d8de0659f1e4ed58428475231c43ca889ed6f63ab0cbdac3bf",
}
# sha256 of every migration file of the M0 SHA 9f7f143 (git show 9f7f143:<file> | sha256sum), by revision id.
# Historical migrations are never edited (MS-BE-020); this pins the starting schema to the accepted one.
M0_MIGRATIONS = {
    "284216425e18": "f419af0e33d3a1834f5ea316f1d98d5b0d68aedc0b8d20814236d14fe5e19a24",
    "5b7e2c9d4a13": "4bd4257852f3e9069fc3efce3442ae9433749045cdce54a6a6b496d0fef2cc62",
    "6f1d3b8a2c57": "2cdf5c0c64e5fc9dff45bcd323e51aa0d7d56e2ba3ce08bfbb8e3b1a786f9c00",
    "7a4c9e2d1b68": "ed1c784a22e1f5d86226887a36236f9c6e07345b2181a48b93b0ac9c83b29540",
    "81d9497289c9": "5f2f768a137cc2f45de83637f985856eccad836d7dabfd608df3cd8ef51b6aba",
    "8c3f5a1e9d27": "06ce68da0772269d430d2099882be4b56df721a6841e0f68db48f3b5215d083e",
    "9c2b4d1a7f88": "3e8a68c96f6a6af260674dbe1795e6d28d4a88c0d609fa8f353690715b1f0646",
    "b5e7d2c4a961": "181e4af37bf4941474b9c478097ea1b1447bbae67b403fa0cc11b94731769dd7",
    "d8f1a37c4b2e": "56f9791927331492b2fc72caab2a061809f1f974020e088162459a7c922cfb5e",
}


def _version(dbname: str) -> str:
    conn = fx.connect(dbname)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT version_num FROM alembic_version")
            return cur.fetchone()[0]
    finally:
        conn.close()


def _figures(dbname: str) -> dict:
    """Step 0's three figures, computed by the test itself (not by the migration's function), as a superuser:
    rows per tenant table, cost_ledger rows and exact totals per currency, usage_events rows per month."""
    conn = fx.connect(dbname)
    try:
        with conn.cursor() as cur:
            rows = {}
            for table in fx.tenant_tables(cur):
                cur.execute(sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(table)))
                rows[table] = cur.fetchone()[0]
            cur.execute("SELECT coalesce(currency, ''), count(*), coalesce(sum(estimated_cost), 0)::text, "
                        "coalesce(sum(settled_cost), 0)::text FROM cost_ledger GROUP BY 1 ORDER BY 1")
            ledger = cur.fetchall()
            cur.execute("SELECT to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM'), count(*) FROM usage_events "
                        "GROUP BY 1 ORDER BY 1")
            months = cur.fetchall()
        return {"rows": rows, "ledger": ledger, "months": months}
    finally:
        conn.close()


def _digest(dbname: str) -> dict[str, str]:
    """md5 over every row of every tenant table (tenant_id included), ordered: two databases with equal digests
    hold the same data."""
    conn = fx.connect(dbname)
    try:
        with conn.cursor() as cur:
            out = {}
            for table in fx.tenant_tables(cur):
                cur.execute(sql.SQL("SELECT md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), '')) "
                                    "FROM public.{} t").format(sql.Identifier(table)))
                out[table] = cur.fetchone()[0]
            return out
    finally:
        conn.close()


def _tenant_ids(dbname: str) -> dict[str, list]:
    conn = fx.connect(dbname)
    try:
        with conn.cursor() as cur:
            out = {}
            for table in fx.tenant_tables(cur):
                cur.execute(sql.SQL("SELECT tenant_id::text, count(*) FROM public.{} GROUP BY 1 ORDER BY 1")
                            .format(sql.Identifier(table)))
                out[table] = cur.fetchall()
            return out
    finally:
        conn.close()


@pytest.fixture(scope="module")
def m0_template():
    """A database at the M0 head (b5e7d2c4a961) with >= 100,000 rows: every tenant table, usage_events in the
    current and 2 earlier months, cost_ledger in USD and TWD. Used as a template for each scenario."""
    versions = fx.BACKEND_DIR / "alembic" / "versions"
    on_disk = {p.name.split("_", 1)[0]: p for p in versions.glob("*.py")}
    assert len(on_disk) == len(list(versions.glob("*.py")))
    assert set(on_disk) == set(M0_MIGRATIONS) | set(NEW_REVISIONS), (
        "a migration other than the M1 ones was added, or the M0 set changed")
    for revision, digest in M0_MIGRATIONS.items():
        assert hashlib.sha256(on_disk[revision].read_bytes()).hexdigest() == digest, revision
    with fx.scratch_database("m1tmpl") as dbname:
        fx.alembic(dbname, "upgrade", "b5e7d2c4a961")
        conn = fx.connect(dbname)
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' "
                        "AND column_name = 'tenant_id'")
            assert cur.fetchone()[0] == 0
            fx.create_past_partitions(cur, 2)
            for offset in (0, 1, 2, 3):  # the current month and 3 ahead, as M0's start creates them
                cur.execute(
                    """
                    DO $$
                    DECLARE m date := (date_trunc('month', now()) + make_interval(months => %s))::date;
                            part text := 'usage_events_' || to_char(m, 'YYYY_MM');
                    BEGIN
                        IF to_regclass('public.' || part) IS NULL THEN
                            EXECUTE format('CREATE TABLE public.%%I PARTITION OF public.usage_events '
                                           'FOR VALUES FROM (%%L) TO (%%L)', part, m::timestamp AT TIME ZONE 'UTC',
                                           (m + interval '1 month')::timestamp AT TIME ZONE 'UTC');
                        END IF;
                    END $$
                    """ % offset
                )
            tables = fx.tenant_tables(cur)
            per_table = -(-TOTAL_ROWS // len(tables))
            inserted = fx.populate(cur, per_table, tag="m0", months_back=2)
        conn.close()
        assert sum(inserted.values()) >= TOTAL_ROWS
        assert set(inserted) == set(tables)
        figures = _figures(dbname)
        assert {row[0] for row in figures["ledger"]} == {"TWD", "USD"}
        assert len(figures["months"]) >= 3
        base = fx.connect(os.getenv("POSTGRES_DB", "llm_finops"))
        with base.cursor() as cur:
            cur.execute(sql.SQL("ALTER DATABASE {} WITH IS_TEMPLATE true ALLOW_CONNECTIONS false")
                        .format(sql.Identifier(dbname)))
        try:
            yield {"name": dbname, "figures": figures, "tables": tables}
        finally:
            with base.cursor() as cur:
                cur.execute(sql.SQL("ALTER DATABASE {} WITH IS_TEMPLATE false ALLOW_CONNECTIONS true")
                            .format(sql.Identifier(dbname)))
            base.close()


class _Copy:
    """A copy of the M0 template database, dropped afterwards."""

    def __init__(self, template: str, label: str):
        self.template = template
        self.name = f"m1mig_{label}_{os.urandom(4).hex()}"

    def __enter__(self) -> str:
        base = fx.connect(os.getenv("POSTGRES_DB", "llm_finops"))
        with base.cursor() as cur:
            cur.execute(sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(sql.Identifier(self.name),
                                                                       sql.Identifier(self.template)))
        base.close()
        return self.name

    def __exit__(self, *exc) -> None:
        base = fx.connect(os.getenv("POSTGRES_DB", "llm_finops"))
        with base.cursor() as cur:
            cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(self.name)))
        base.close()


def _verify(dbname: str):
    conn = fx.connect(dbname)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT public.tenant_migration_verify()")
            return cur.fetchone()[0]
    finally:
        conn.close()


def test_upgrade_from_the_m0_schema_keeps_every_row_in_the_default_tenant(m0_template):
    """Steps 0-7 through the real migration job (python -m app.migrate: migrations, partitions, seed), then the checks of step 5."""
    with _Copy(m0_template["name"], "full") as dbname:
        init = fx.run_python(["-m", "app.migrate"],
                             fx.dev_env(fx.superuser_url(dbname), DEFAULT_ADMIN_PASSWORD="ChangeThisPassword!"))
        assert init.returncode == 0, init.stdout[-3000:] + init.stderr[-3000:]
        assert _version(dbname) == HEAD
        after = _figures(dbname)
        before = m0_template["figures"]
        # the seed adds its own rows (roles, permissions, models, ...) to an M0 database that never ran it; every
        # table's count may only grow by the seed, and the tables the seed does not touch are exactly equal
        conn = fx.connect(dbname)
        with conn.cursor() as cur:
            cur.execute("SELECT snapshot, sha256, encode(sha256(convert_to(snapshot::text, 'UTF8')), 'hex') "
                        "FROM tenant_migration_snapshots ORDER BY id")
            snapshots = cur.fetchall()
        conn.close()
        # step 0 (e1a4c7d2b901), step 5 (e3c6e9f4d123), the MS-D30 count report of M1 S7 (e7a0c3d8b567) and its
        # per-tenant verification (audit AA, ea1d4b7c2f01)
        assert len(snapshots) == 4
        (step0, sha0, real0), (step5, sha5, real5), (report, sha7, real7), (verified, sha_aa, real_aa) = snapshots
        assert sha0 == real0 and sha5 == real5 and sha7 == real7 and sha_aa == real_aa
        # one tenant: the stored entry is that tenant's figures, nothing was reclassified
        entry = verified["tenants"][fx.DEFAULT_TENANT_ID]
        assert list(verified["tenants"]) == [fx.DEFAULT_TENANT_ID]
        assert (entry["e7a0c3d8b567_report"], entry["reclassified"]) == ("MATCHES_THE_TENANT", [])
        assert entry["at_e7a0c3d8b567"] == report["tenants"][fx.DEFAULT_TENANT_ID]
        # the count report covers every resource usage event of the M0 data, each in exactly one state
        counted = report["tenants"][fx.DEFAULT_TENANT_ID]
        assert counted["rows"] == before["rows"]["resource_usage_events"] > 0
        assert sum(state["rows"] for state in counted["by_status"].values()) == counted["rows"]
        assert sorted(counted["by_status"]) == ["LEGACY_UNVERIFIED", "REPORTED", "UNKNOWN", "VERIFIED"]
        assert counted["by_status"]["VERIFIED"]["rows"] == 0  # nothing in the M0 data is verified
        assert step0 == step5
        # the migration's snapshot agrees with the test's own count of the M0 data
        assert step0["tables"] == before["rows"]
        assert sorted(step0["cost_ledger_by_currency"]) == ["TWD", "USD"]
        for currency, rows, estimated, settled in before["ledger"]:
            assert step0["cost_ledger_by_currency"][currency] == {
                "rows": rows, "estimated_cost": estimated, "settled_cost": settled}
        assert sorted(step0["usage_events_by_month"].items()) == before["months"]
        # ledger and usage events are not seeded: exactly equal after the start
        assert after["ledger"] == before["ledger"] and after["months"] == before["months"]
        for table, count in before["rows"].items():
            assert after["rows"][table] >= count, table
        # every row, old and seeded, belongs to the default tenant; none without tenant_id
        for table, groups in _tenant_ids(dbname).items():
            assert groups == [(fx.DEFAULT_TENANT_ID, after["rows"][table])], (table, groups)
        # the default tenant: one row, fixed id
        conn = fx.connect(dbname)
        with conn.cursor() as cur:
            cur.execute("SELECT id::text, status FROM tenants")
            assert cur.fetchall() == [(fx.DEFAULT_TENANT_ID, "ACTIVE")]
            cur.execute("SELECT count(*) FROM tenant_backfill_progress WHERE NOT finished")
            assert cur.fetchone()[0] == 0
        conn.close()
        # the partitions that existed before the upgrade got row-level security and no privilege for any of the
        # four roles; every tenant table has forced row-level security and the tenant policy
        conn = fx.connect(dbname)
        with conn.cursor() as cur:
            partitions = fx.usage_event_partitions(cur)
            assert len(partitions) >= 6
            cur.execute(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
                "bool_or(has_table_privilege(r.oid, c.oid, 'SELECT, INSERT, UPDATE, DELETE')) "
                "FROM pg_class c CROSS JOIN pg_roles r WHERE c.relname = ANY(%s) "
                "AND r.rolname IN ('ms_app', 'ms_worker', 'ms_maintenance', 'ms_platform') GROUP BY 1, 2, 3",
                (partitions,),
            )
            states = cur.fetchall()
            assert len(states) == len(partitions)
            assert all(rls and forced and not privileged for _name, rls, forced, privileged in states), states
            cur.execute(
                "SELECT count(*) FROM pg_class c WHERE c.relname = ANY(%s) AND c.relrowsecurity "
                "AND c.relforcerowsecurity AND EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid = c.oid "
                "AND p.polname = 'tenant_isolation')",
                (fx.tenant_tables(cur),),
            )
            assert cur.fetchone()[0] == len(fx.tenant_tables(cur))
        conn.close()
        # the application role sees all of it as the default tenant
        with fx.runtime_login("ms_app") as (login, password):
            app = fx.connect(dbname, autocommit=False, user=login, password=password)
            with app.cursor() as cur:
                cur.execute("SELECT set_config('app.tenant_id', %s, true)", (fx.DEFAULT_TENANT_ID,))
                for table, count in after["rows"].items():
                    if table == "audit_logs":
                        continue
                    cur.execute(sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(table)))
                    assert cur.fetchone()[0] == count, table
            app.close()


def test_backfill_interrupted_and_resumed_gives_the_same_result(m0_template):
    with _Copy(m0_template["name"], "once") as once, _Copy(m0_template["name"], "resumed") as resumed:
        fx.alembic(once, "upgrade", HEAD)
        fx.alembic(resumed, "upgrade", "e2b5d8e3c012")
        env = fx.dev_env(fx.superuser_url(resumed))
        stopped = fx.run_python(["-m", "app.db.tenant_backfill", "--batch-size", "700", "--max-batches", "9"], env)
        assert stopped.returncode == 3, stopped.stdout[-2000:] + stopped.stderr[-2000:]
        assert "stopped after 9 batches" in stopped.stdout
        conn = fx.connect(resumed)
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FILTER (WHERE finished), count(*), sum(updated_rows) "
                        "FROM tenant_backfill_progress")
            finished, started, updated = cur.fetchone()
            nulls = 0
            for table in fx.tenant_tables(cur):
                cur.execute(sql.SQL("SELECT count(*) FROM public.{} WHERE tenant_id IS NULL")
                            .format(sql.Identifier(table)))
                nulls += cur.fetchone()[0]
        conn.close()
        assert 0 < updated < TOTAL_ROWS and nulls > 0 and finished < started
        # a second interruption, then the rest
        again = fx.run_python(["-m", "app.db.tenant_backfill", "--batch-size", "700", "--max-batches", "5"], env)
        assert again.returncode == 3, again.stderr[-2000:]
        done = fx.run_python(["-m", "app.db.tenant_backfill", "--batch-size", "700"], env)
        assert done.returncode == 0 and "backfill complete" in done.stdout, done.stderr[-2000:]
        fx.alembic(resumed, "upgrade", HEAD)
        assert _version(resumed) == HEAD
        assert _digest(resumed) == _digest(once)
        assert _verify(resumed) == _verify(once)


def test_steps_2_4_and_6_downgrade_and_upgrade_again_and_step_5_still_holds(m0_template):
    with _Copy(m0_template["name"], "cycle") as dbname:
        fx.alembic(dbname, "upgrade", HEAD)
        first = _verify(dbname)
        digest = _digest(dbname)
        # step 6 (e4d7f0a5e234, after step 7 is undone), step 4 (e3c6e9f4d123), step 2 (e2b5d8e3c012)
        for target in ("e3c6e9f4d123", "e2b5d8e3c012", "e1a4c7d2b901"):
            fx.alembic(dbname, "downgrade", target)
            assert _version(dbname) == target
            if target == "e1a4c7d2b901":
                conn = fx.connect(dbname)
                with conn.cursor() as cur:
                    cur.execute("SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' "
                                "AND column_name = 'tenant_id'")
                    assert cur.fetchone()[0] == 0
                conn.close()
                assert _figures(dbname) == m0_template["figures"]
            fx.alembic(dbname, "upgrade", HEAD)
            assert _verify(dbname) == first
            assert _digest(dbname) == digest


@pytest.mark.parametrize("kind", ["empty", "seeded"])
def test_every_new_migration_upgrades_downgrades_and_upgrades_again(m0_template, kind):
    """MS-BE-020 on an empty database and on the 100,000-row database: row counts unchanged by each cycle."""
    if kind == "empty":
        manager = fx.scratch_database("m1mige")
    else:
        manager = _Copy(m0_template["name"], "each")
    with manager as dbname:
        if kind == "empty":
            fx.alembic(dbname, "upgrade", "b5e7d2c4a961")
        start = _figures(dbname)
        previous = "b5e7d2c4a961"
        for revision in NEW_REVISIONS:
            fx.alembic(dbname, "upgrade", revision)
            counts = _figures(dbname)
            fx.alembic(dbname, "downgrade", previous)
            assert _version(dbname) == previous
            assert _figures(dbname) == counts
            fx.alembic(dbname, "upgrade", revision)
            assert _version(dbname) == revision
            assert _figures(dbname) == counts == start, revision
            previous = revision


def test_a_data_change_between_snapshot_and_verification_stops_the_migration(m0_template):
    """Step 5 negative paths: a lost ledger row, a changed amount, a tampered snapshot -> refused, nothing of
    steps 4 to 7 committed (the database stays at e2b5d8e3c012)."""
    tamperings = {
        "lost row": "DELETE FROM audit_logs WHERE id = (SELECT min(id) FROM audit_logs)",
        "changed amount": "UPDATE cost_ledger SET estimated_cost = estimated_cost + 0.000001 "
                          "WHERE id = (SELECT max(id) FROM cost_ledger)",
        "moved usage event": "UPDATE usage_events SET created_at = created_at - interval '32 days' "
                             "WHERE id = (SELECT min(id) FROM usage_events WHERE created_at >= "
                             "date_trunc('month', now()))",
        "tampered snapshot": "UPDATE tenant_migration_snapshots SET snapshot = jsonb_set(snapshot, '{tables,users}', "
                             "to_jsonb((snapshot->'tables'->>'users')::int + 1))",
    }
    for label, statement in tamperings.items():
        with _Copy(m0_template["name"], "tamper") as dbname:
            fx.alembic(dbname, "upgrade", "e2b5d8e3c012")
            conn = fx.connect(dbname)
            with conn.cursor() as cur:
                cur.execute(statement)
                assert cur.rowcount == 1, label
            conn.close()
            result = fx.run_python(["-m", "alembic", "upgrade", HEAD], fx.dev_env(fx.superuser_url(dbname)))
            assert result.returncode != 0, label
            assert "Refusing to migrate" in result.stderr, (label, result.stderr[-1500:])
            assert _version(dbname) == "e2b5d8e3c012", label
            conn = fx.connect(dbname)
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM users WHERE tenant_id IS NOT NULL")
                assert cur.fetchone()[0] == 0, label  # the backfill of the failed run was rolled back
            conn.close()


# --- M1 follow-up: revision e6f9b2c7a456 -----------------------------------------------------------------------------
def test_the_follow_up_adds_a_revision_and_edits_none():
    versions = fx.BACKEND_DIR / "alembic" / "versions"
    on_disk = {p.name.split("_", 1)[0]: p for p in versions.glob("*.py")}
    for revision, digest in M1_S3S4_MIGRATIONS.items():
        assert hashlib.sha256(on_disk[revision].read_bytes()).hexdigest() == digest, revision


def _alembic_result(dbname: str, *args: str):
    return fx.run_python(["-m", "alembic", *args], fx.dev_env(fx.superuser_url(dbname)))


@pytest.mark.parametrize(
    ("label", "index_sql"),
    [
        ("not unique", "CREATE INDEX users_email_key_per_tenant ON users (tenant_id, email)"),
        ("other columns", "CREATE UNIQUE INDEX users_email_key_per_tenant ON users (tenant_id, name)"),
        ("columns in another order", "CREATE UNIQUE INDEX users_email_key_per_tenant ON users (email, tenant_id)"),
        ("partial", "CREATE UNIQUE INDEX users_email_key_per_tenant ON users (tenant_id, email) WHERE status = 'X'"),
        ("expression", "CREATE UNIQUE INDEX users_email_key_per_tenant ON users (tenant_id, lower(email))"),
    ],
)
def test_a_kept_unique_twin_that_is_not_the_required_index_refuses_the_migration(label, index_sql):
    """Auditor W L-5 (MS-D138): an operator's index of the twin's name, built before step 6, was silently kept by
    CREATE UNIQUE INDEX IF NOT EXISTS. The self-check of e6f9b2c7a456 refuses it, names it and shows the required
    definition; nothing of steps 4 to the follow-up is committed. Built as required, the migration goes through."""
    with fx.scratch_database("m1twin") as dbname:
        fx.alembic(dbname, "upgrade", "e3c6e9f4d123")
        with fx.connect(dbname).cursor() as cur:
            cur.execute(index_sql)
        refused = _alembic_result(dbname, "upgrade", "head")
        assert refused.returncode != 0, label
        output = refused.stdout + refused.stderr
        assert "Refusing to migrate: these tenant-scoped unique indexes are not what revision e4d7f0a5e234" in output
        assert "users_email_key_per_tenant (required: CREATE UNIQUE INDEX users_email_key_per_tenant ON " \
               "public.users (tenant_id, email))" in output, output[-3000:]
        assert _version(dbname) == "e3c6e9f4d123"
        with fx.connect(dbname).cursor() as cur:
            cur.execute("DROP INDEX users_email_key_per_tenant")
            cur.execute("CREATE UNIQUE INDEX users_email_key_per_tenant ON users (tenant_id, email)")
        fx.alembic(dbname, "upgrade", "head")
        assert _version(dbname) == HEAD


def test_a_twin_replaced_after_step_6_is_refused_too():
    """The self-check also runs on a database already at e5e8a1b6f345 (the twin was replaced afterwards)."""
    with fx.scratch_database("m1twin") as dbname:
        fx.alembic(dbname, "upgrade", "e5e8a1b6f345")
        with fx.connect(dbname).cursor() as cur:
            cur.execute("DROP INDEX departments_name_key_per_tenant")
            cur.execute("CREATE INDEX departments_name_key_per_tenant ON departments (tenant_id, name)")
        refused = _alembic_result(dbname, "upgrade", "head")
        assert refused.returncode != 0
        assert "departments_name_key_per_tenant (required: CREATE UNIQUE INDEX" in refused.stdout + refused.stderr
        assert _version(dbname) == "e5e8a1b6f345"


def test_a_second_tenant_refuses_the_follow_up_and_the_guard_refuses_later_ones():
    """Auditor W L-1 (MS-D134): the migration does not install the single-tenant guard over a second tenant; it
    refuses and changes nothing. Downgrade removes the guard and restores the earlier retention floor."""
    with fx.scratch_database("m1si3") as dbname:
        fx.alembic(dbname, "upgrade", "e5e8a1b6f345")
        with fx.connect(dbname).cursor() as cur:
            cur.execute("INSERT INTO tenants (id, name) VALUES ('6d5f1c0e-3a1b-4c8e-9f00-0000000000c7', 'Second')")
        refused = _alembic_result(dbname, "upgrade", "head")
        assert refused.returncode != 0
        assert "Refusing to migrate: 2 tenants exist; SAI 20.2 SI-3 allows one" in refused.stdout + refused.stderr
        assert _version(dbname) == "e5e8a1b6f345"
        with fx.connect(dbname).cursor() as cur:
            cur.execute("DELETE FROM tenants WHERE id = '6d5f1c0e-3a1b-4c8e-9f00-0000000000c7'")
        fx.alembic(dbname, "upgrade", "head")
        with fx.connect(dbname).cursor() as cur:
            with pytest.raises(psycopg2.errors.UniqueViolation):
                cur.execute("INSERT INTO tenants (id, name) VALUES (gen_random_uuid(), 'Second')")
            cur.execute("SELECT pg_get_functiondef('public.maint_drop_expired_partitions(integer)'::regprocedure)")
            assert "p_retention_months < 12" in cur.fetchone()[0]
        fx.alembic(dbname, "downgrade", "e5e8a1b6f345")
        with fx.connect(dbname).cursor() as cur:
            cur.execute("SELECT to_regclass('public.tenants_si3_single_tenant'), "
                        "to_regprocedure('public.ms_runtime_start_facts(uuid)')")
            assert cur.fetchone() == (None, None)
            cur.execute("SELECT pg_get_functiondef('public.maint_drop_expired_partitions(integer)'::regprocedure)")
            definition = cur.fetchone()[0]
            assert "p_retention_months < 1 " in definition and "at least 1 month'" in definition



# --- M1 audit Z-3: revision e9c2f5a1b890 -----------------------------------------------------------------------------
_START_FACT_GRANTS = (
    "SELECT r, has_function_privilege(r, 'public.ms_runtime_start_facts(uuid)', 'EXECUTE'), "
    "       to_regprocedure('public.ms_runtime_tenant_start_facts()') IS NOT NULL "
    "       AND has_function_privilege(r, 'public.ms_runtime_tenant_start_facts()', 'EXECUTE') "
    "FROM unnest(ARRAY['ms_app', 'ms_worker', 'ms_maintenance', 'ms_platform']) AS r ORDER BY r"
)


def test_the_start_check_moves_to_the_own_tenant_function_and_back():
    """MS-D146: at e9c2f5a1b890 the runtime roles run ms_runtime_tenant_start_facts() and no longer the
    any-tenant ms_runtime_start_facts(uuid); ms_platform runs neither. Downgrade restores e6f9b2c7a456's grants."""
    with fx.scratch_database("m1z3") as dbname:
        fx.alembic(dbname, "upgrade", "e8b1d4f0a789")
        with fx.connect(dbname).cursor() as cur:
            cur.execute(_START_FACT_GRANTS)
            before = cur.fetchall()
        assert before == [("ms_app", True, False), ("ms_maintenance", True, False), ("ms_platform", False, False),
                          ("ms_worker", True, False)]
        fx.alembic(dbname, "upgrade", "e9c2f5a1b890")
        with fx.connect(dbname).cursor() as cur:
            cur.execute(_START_FACT_GRANTS)
            assert cur.fetchall() == [("ms_app", False, True), ("ms_maintenance", False, True),
                                      ("ms_platform", False, False), ("ms_worker", False, True)]
        fx.alembic(dbname, "downgrade", "e8b1d4f0a789")
        with fx.connect(dbname).cursor() as cur:
            cur.execute(_START_FACT_GRANTS)
            assert cur.fetchall() == before
