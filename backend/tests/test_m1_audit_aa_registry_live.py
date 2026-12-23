# File Path: backend/tests/test_m1_audit_aa_registry_live.py
# Timestamp: 2026-12-23T14:00:00+08:00
# Version: v0.1
# M1 audit AA (auditor AA, review of 1ce9c28) on a real PostgreSQL, revision eb2e5c8d3a12, on the two-tenant
# database of tests/test_m1_registry_live.py (its fixture, a database of its own):
# - F4 (MS-D152): blank and "not the proposer" checks see Unicode White_Space and Default_Ignorable characters
#   (tab, no-break space, ideographic space, zero-width space, BOM) for the approver, the proposer,
#   implementation_ref, a meter dimension's unit, owner_subject and payer_subject; approver and proposer are
#   compared after the same normalisation.
# - F5 (MS-D153, mutants MA and MB): proposed_at and approved_at cannot be back-dated, by the trigger and, where the
#   trigger does not run, by a CHECK.
# - F3 (MS-D151): resource_registry_verify() finds a definition changed without its hash, a definition and hash
#   changed together, a removed initial entry and an approval rule broken behind the trigger's back
#   (session_replication_role = replica); only ms_maintenance may run it.
# - F7 (MS-D154): owner_subject / payer_subject naming another tenant, a user or a department of another tenant,
#   or one that does not exist, are refused (23503) for the superuser and for ms_app; a SERVICE_ACCOUNT grant cannot
#   name a user.

import json

import pytest

from tests import m1_tenant_fixtures as fx
from tests.test_m1_registry_live import METER, TENANT_B, _one, _propose, _sqlstate, world  # noqa: F401

pytestmark = pytest.mark.live

# (label, text): each is blank once White_Space and Default_Ignorable characters are removed
BLANKS = [("tab", "\t"), ("no-break space", "\u00a0"), ("zero-width space", "\u200b"),
          ("ideographic space and BOM", "\u3000\ufeff"), ("line separator", "\u2028"), ("mixed", " \t\u200d\u2003 ")]
# the proposer is "platform:alice"; each of these is the same name after the normalisation
SAME_AS_ALICE = ["platform:alice\t", "\u00a0platform:alice", "platform:alice\u200b", "platform:\u200balice",
                 "\ufeffPLATFORM:Alice\u3000", " platform:alice\u2003\u2060"]


def _activate(world, entry: int, approver: str):  # noqa: F811
    return _sqlstate(world, "UPDATE resource_registry_entries SET status = 'ACTIVE', approved_by = %s WHERE id = %s",
                     (approver, entry), tenant=None)


def test_the_text_functions(world):  # noqa: F811
    rows = _one(world, "SELECT public.ms_text_normalized(%s), public.ms_text_normalized(%s), "
                       "public.ms_text_is_blank(%s), public.ms_text_is_blank(%s), public.ms_text_is_blank(NULL)",
                ("  Al\u200bice\u00a0\u00a0B\tob ", "x\u3000y", "\t\u200b\u3000", "a"))
    assert rows == [("alice b ob", "x y", True, False, None)]


def test_an_approver_that_is_the_proposer_after_normalisation_is_refused(world):  # noqa: F811
    for approver in SAME_AS_ALICE:
        entry = _propose(world, "RESOURCE_KIND", f"AA_SELF_{abs(hash(approver)) % 10**8}")
        assert _activate(world, entry, approver) == "23514", repr(approver)
    for label, blank in BLANKS:
        entry = _propose(world, "RESOURCE_KIND", f"AA_BLANK_{label.replace(' ', '_').replace('-', '_').upper()}")
        assert _activate(world, entry, blank) == "23514", label
        assert _activate(world, entry, "platform:alice" + blank) == "23514", label
    # another person, and a name that only differs inside (no normalisation of inner text beyond spaces)
    entry = _propose(world, "RESOURCE_KIND", "AA_OTHER")
    assert _activate(world, entry, "platform:alice2") is None


@pytest.mark.parametrize("label,blank", BLANKS)
def test_blank_texts_are_refused(world, label, blank):  # noqa: F811
    insert = ("INSERT INTO resource_registry_entries (registry_kind, code, version_no, status, definition_json, "
              "implementation_ref, proposed_by) VALUES (%s, %s, 1, 'PROPOSED', %s::jsonb, %s, %s)")
    code = f"AA_{abs(hash(label)) % 10**8}"
    assert _sqlstate(world, insert, ("RESOURCE_KIND", code, "{}", None, blank), tenant=None) == "23514", "proposer"
    assert _sqlstate(world, insert, ("PRICING_STRATEGY", code, "{}", blank, "platform:alice"),
                     tenant=None) == "23514", "implementation_ref"
    meter = json.dumps({"unit": blank, "value_kind": "COUNT", "aggregation": "SUM"})
    assert _sqlstate(world, insert, ("METER_DIMENSION", code, meter, None, "platform:alice"),
                     tenant=None) == "23514", "unit"
    # the same rows with a real value go through (the CHECKs refuse only the blank)
    assert _sqlstate(world, insert, ("PRICING_STRATEGY", code, "{}", "app.pricing:unit_price@1", "platform:alice"),
                     tenant=None) is None
    assert _sqlstate(world, insert, ("METER_DIMENSION", code, METER, None, "platform:alice"), tenant=None) is None
    account = _one(world, "SELECT min(id) FROM ai_accounts WHERE tenant_id = %s", (fx.DEFAULT_TENANT_ID,))[0][0]
    for column in ("owner_subject", "payer_subject"):
        for role in (None, "ms_app"):
            assert _sqlstate(world, f"UPDATE ai_accounts SET {column} = %s WHERE id = %s", (blank, account),
                             role=role) == "23514", (column, role)


def test_proposal_and_approval_times_cannot_be_back_dated(world):  # noqa: F811
    entry = _one(world, "INSERT INTO resource_registry_entries (registry_kind, code, version_no, status, "
                        "definition_json, proposed_by, proposed_at) VALUES ('RESOURCE_KIND', 'AA_TIME', 1, 'PROPOSED', "
                        "'{}', 'platform:alice', '2000-01-01T00:00:00Z') RETURNING id")[0][0]
    assert _one(world, "SELECT proposed_at > now() - interval '10 minutes' FROM resource_registry_entries "
                       "WHERE id = %s", (entry,)) == [(True,)]
    _one(world, "UPDATE resource_registry_entries SET status = 'ACTIVE', approved_by = 'platform:bob', "
                "approved_at = '2000-01-01T00:00:00Z' WHERE id = %s RETURNING id", (entry,))
    assert _one(world, "SELECT approved_at >= proposed_at AND approved_at > now() - interval '10 minutes' "
                       "FROM resource_registry_entries WHERE id = %s", (entry,)) == [(True,)]
    # without the trigger (replica mode, superuser): the CHECK still refuses an approval before the proposal
    for statement in (
        "UPDATE resource_registry_entries SET approved_at = proposed_at - interval '1 day' WHERE id = %s",
        "UPDATE resource_registry_entries SET proposed_at = approved_at + interval '1 day' WHERE id = %s",
    ):
        assert _sqlstate(world, "SET LOCAL session_replication_role = replica; " + statement, (entry,),
                         tenant=None) == "23514", statement


def _verify_after(world, statement: str = "", params=()):  # noqa: F811
    """resource_registry_verify() as the superuser, after statement ran with the trigger switched off (replica
    mode); everything rolled back."""
    conn = fx.connect(world["db"], autocommit=False)
    try:
        with conn.cursor() as cur:
            if statement:
                cur.execute("SET LOCAL session_replication_role = replica")
                cur.execute(statement, params)
                cur.execute("SET LOCAL session_replication_role = origin")
            cur.execute("SELECT public.resource_registry_verify()")
            return cur.fetchone()[0]
    finally:
        conn.rollback()
        conn.close()


def test_the_registry_check_finds_what_the_trigger_did_not_stop(world):  # noqa: F811
    clean = _verify_after(world)
    assert clean["ok"] is True and clean["hash_mismatch"] == clean["rule_violations"] == []
    assert clean["initial_missing_or_changed"] == []
    api = _one(world, "SELECT id FROM resource_registry_entries WHERE registry_kind = 'RESOURCE_KIND' "
                      "AND code = 'API' AND version_no = 1")[0][0]
    changed = _verify_after(world, "UPDATE resource_registry_entries SET definition_json = '{\"x\": 1}' WHERE id = %s",
                            (api,))
    assert changed["ok"] is False and changed["hash_mismatch"] == [api]
    assert changed["initial_missing_or_changed"] == ["API"]
    consistent = _verify_after(world, "UPDATE resource_registry_entries SET definition_json = '{\"x\": 1}', "
                                      "definition_hash = encode(sha256(convert_to('{\"x\": 1}', 'UTF8')), 'hex') "
                                      "WHERE id = %s", (api,))
    assert consistent["ok"] is False and consistent["hash_mismatch"] == []
    assert consistent["initial_missing_or_changed"] == ["API"]
    removed = _verify_after(world, "DELETE FROM resource_registry_entries WHERE registry_kind = 'RESOURCE_KIND' "
                                   "AND code = 'MEDIA'")
    assert removed["ok"] is False and removed["initial_missing_or_changed"] == ["MEDIA"]
    # an initial entry put back to PROPOSED (the approval cleared with it, which the CHECK allows)
    regressed = _verify_after(world, "UPDATE resource_registry_entries SET status = 'PROPOSED', approved_by = NULL, "
                                     "approved_at = NULL WHERE id = %s", (api,))
    assert regressed["ok"] is False and regressed["initial_missing_or_changed"] == ["API"]
    # what the CHECK constraints see is refused even with the trigger off
    entry = _propose(world, "RESOURCE_KIND", "AA_RULES")
    assert _sqlstate(world, "SET LOCAL session_replication_role = replica; UPDATE resource_registry_entries "
                            "SET status = 'DEPRECATED' WHERE id = %s", (entry,), tenant=None) == "23514"


def test_back_dating_and_self_approval_behind_the_trigger_are_refused_or_found(world):  # noqa: F811
    """With the trigger off (replica mode), the new CHECKs still refuse a self-approval hidden by a zero-width
    space and an approval dated before the proposal."""
    entry = _propose(world, "RESOURCE_KIND", "AA_BEHIND")
    for statement in (
        "UPDATE resource_registry_entries SET status = 'ACTIVE', approved_by = 'platform:alice\u200b', "
        "approved_at = now() WHERE id = %s",
        "UPDATE resource_registry_entries SET status = 'ACTIVE', approved_by = 'platform:bob', "
        "approved_at = proposed_at - interval '1 second' WHERE id = %s",
    ):
        assert _sqlstate(world, "SET LOCAL session_replication_role = replica; " + statement, (entry,),
                         tenant=None) == "23514", statement


def test_only_the_maintenance_role_runs_the_registry_check(world):  # noqa: F811
    for role in ("ms_app", "ms_worker", "ms_platform"):
        assert _sqlstate(world, "SELECT public.resource_registry_verify()", role=role, tenant=None) == "42501", role
    assert _sqlstate(world, "SELECT public.resource_registry_verify()", role="ms_maintenance", tenant=None) is None


def _subject_cases(world):  # noqa: F811
    user_a = _one(world, "SELECT max(id) FROM users WHERE tenant_id = %s", (fx.DEFAULT_TENANT_ID,))[0][0]
    user_b = _one(world, "SELECT max(id) FROM users WHERE tenant_id = %s", (TENANT_B,))[0][0]
    dept_a = _one(world, "SELECT max(id) FROM departments WHERE tenant_id = %s", (fx.DEFAULT_TENANT_ID,))[0][0]
    dept_b = _one(world, "SELECT max(id) FROM departments WHERE tenant_id = %s", (TENANT_B,))[0][0]
    accepted = ["TENANT", f"TENANT:{fx.DEFAULT_TENANT_ID}", f"tenant:{fx.DEFAULT_TENANT_ID.upper()}",
                f"USER:{user_a}", f"user : {user_a}", f"DEPARTMENT:{dept_a}", "EXTERNAL:acme-billing"]
    refused = [f"TENANT:{TENANT_B}", f"TENANT:\u200b{TENANT_B}", "TENANT:00000000-0000-0000-0000-000000000000",
               f"USER:{user_b}", "USER:2000000000", "USER:abc", f"DEPARTMENT:{dept_b}", "DEPARTMENT:2000000000",
               f"\u00a0user:{user_b}"]
    return accepted, refused


@pytest.mark.parametrize("role", [None, "ms_app"])
def test_a_subject_of_another_tenant_is_refused(world, role):  # noqa: F811
    account = _one(world, "SELECT min(id) FROM ai_accounts WHERE tenant_id = %s", (fx.DEFAULT_TENANT_ID,))[0][0]
    accepted, refused = _subject_cases(world)
    for column in ("owner_subject", "payer_subject"):
        statement = f"UPDATE ai_accounts SET {column} = %s WHERE id = %s"
        for subject in accepted:
            assert _sqlstate(world, statement, (subject, account), role=role) is None, (column, subject)
        for subject in refused:
            assert _sqlstate(world, statement, (subject, account), role=role) == "23503", (column, subject)


def test_a_service_account_grant_cannot_name_a_user(world):  # noqa: F811
    grant = _one(world, "SELECT min(id) FROM ai_account_access_grants WHERE tenant_id = %s",
                 (fx.DEFAULT_TENANT_ID,))[0][0]
    for role in (None, "ms_app"):
        assert _sqlstate(world, "UPDATE ai_account_access_grants SET subject_type = 'SERVICE_ACCOUNT' WHERE id = %s",
                         (grant,), role=role) == "23514", role
        assert _sqlstate(world, "UPDATE ai_account_access_grants SET subject_type = 'USER' WHERE id = %s",
                         (grant,), role=role) is None, role
