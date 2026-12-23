# File Path: backend/tests/test_m1_audit_aa_mutants_live.py
# Timestamp: 2026-12-23T15:00:00+08:00
# Version: v0.1
# M1 audit AA F5 (MS-D153) on a real PostgreSQL: tests for the pushed revisions e7a0c3d8b567 and e8b1d4f0a789 that
# auditor AA's surviving mutants showed missing (the revisions themselves are unchanged):
# - MI / MK: the report-table and registry guards refuse a privilege of EACH runtime role, not only of the one the
#   earlier tests tried (ms_worker; none);
# - MC: e7a0c3d8b567's per-state conservation check can fail, and does, when a row ends in a state outside the four
#   (a trigger moves it during the classification): the migration refuses with its own message before the CHECK;
# - ME: the "REPORTED has a recorder" CHECK is validated on the classified rows (the NOT VALID "recorder required"
#   CHECK is not): a REPORTED row without a recorder after the classification fails the migration on that CHECK.
# MA / MB (back-dated approval and proposal times) are in tests/test_m1_audit_aa_registry_live.py.

import pytest
from psycopg2 import sql

from tests import m1_tenant_fixtures as fx
from tests.test_m1_audit_aa_live import RUNTIME_ROLES, TENANT_A, _seed, _version

pytestmark = pytest.mark.live

BEFORE_E7A0 = "e6f9b2c7a456"
E7A0 = "e7a0c3d8b567"
E8B1 = "e8b1d4f0a789"


def _refused(dbname: str, revision: str, message: str, stay: str) -> None:
    result = fx.run_python(["-m", "alembic", "upgrade", revision], fx.dev_env(fx.superuser_url(dbname)))
    assert result.returncode != 0
    assert message in result.stdout + result.stderr, (result.stdout + result.stderr)[-3000:]
    assert _version(dbname) == stay


@pytest.mark.parametrize("role", RUNTIME_ROLES)
def test_the_report_table_guard_of_e7a0_refuses_each_runtime_role(role):
    with fx.scratch_database("m1aam") as dbname:
        fx.alembic(dbname, "upgrade", BEFORE_E7A0)
        with fx.connect(dbname).cursor() as cur:
            cur.execute(sql.SQL("GRANT INSERT ON public.tenant_migration_snapshots TO {}").format(sql.Identifier(role)))
        _refused(dbname, E7A0, f"Refusing to migrate: role {role} has a privilege on tenant_migration_snapshots",
                 BEFORE_E7A0)


@pytest.mark.parametrize("role", RUNTIME_ROLES)
def test_the_registry_guard_of_e8b1_refuses_each_runtime_role(role):
    """A default privilege of the migrator gives the new registry table to role at creation; e8b1d4f0a789 checks
    every runtime role before seeding it."""
    with fx.scratch_database("m1aam") as dbname:
        fx.alembic(dbname, "upgrade", E7A0)
        with fx.connect(dbname).cursor() as cur:
            cur.execute(sql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO {}").format(
                sql.Identifier(role)))
        try:
            _refused(dbname, E8B1, f"Refusing to migrate: role {role} has a privilege on the registry", E7A0)
        finally:
            with fx.connect(dbname).cursor() as cur:
                cur.execute(sql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE SELECT ON TABLES FROM {}").format(
                    sql.Identifier(role)))


def _seeded_before_e7a0(dbname: str, trigger_body: str) -> None:
    fx.alembic(dbname, "upgrade", BEFORE_E7A0)
    _seed(dbname)
    with fx.connect(dbname).cursor() as cur:
        cur.execute(f"""
            CREATE FUNCTION public.aa_test_meddle() RETURNS trigger LANGUAGE plpgsql AS $fn$
            BEGIN {trigger_body} RETURN NEW; END $fn$""")
        # fires on the UPDATEs of e7a0c3d8b567, once its columns exist
        cur.execute("CREATE TRIGGER aa_test_meddle BEFORE UPDATE ON public.resource_usage_events "
                    "FOR EACH ROW EXECUTE FUNCTION public.aa_test_meddle()")


def test_the_per_state_conservation_check_of_e7a0_can_fail():
    with fx.scratch_database("m1aam") as dbname:
        _seeded_before_e7a0(dbname, "IF to_jsonb(NEW) ? 'attribution_status' AND NEW.attribution_status IS NOT NULL "
                                    "AND NEW.currency = 'EUR' THEN NEW.attribution_status := 'BOGUS'; END IF;")
        _refused(dbname, E7A0, "the states add up to", BEFORE_E7A0)


def test_the_reported_has_a_recorder_check_of_e7a0_is_validated_on_the_classified_rows():
    with fx.scratch_database("m1aam") as dbname:
        # the statement that sets the state (not the one that sets the recorder: e7a0c3d8b567 run as the superuser
        # repeats both for every tenant) leaves a REPORTED row of tenant A without its recorder
        _seeded_before_e7a0(dbname, "IF to_jsonb(NEW) ? 'attribution_status' AND NEW.attribution_status = 'REPORTED' "
                                    "AND NEW.recording_actor_id IS NOT DISTINCT FROM OLD.recording_actor_id "
                                    "AND NEW.tenant_id = '" + TENANT_A + "' THEN NEW.recording_actor_id := NULL; "
                                    "END IF;")
        _refused(dbname, E7A0, "ck_resource_usage_events_reported_has_recorder", BEFORE_E7A0)
