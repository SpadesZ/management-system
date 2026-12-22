# File Path: backend/tests/test_m1_assistant_scope_live.py
# Timestamp: 2026-12-22T12:00:00+08:00
# Version: v0.1
# M1 S1 follow-up for audit Y (e6ee10f): N-1, N-6 and the N-3 remainder of M-1 (MS-D139, MS-D140, MS-D142).
# - N-1: Ask FinOps conversations are personal (SAI-MS v1.2.0-rc.3 EP-R1, scope "本人"; plan section 25.9 M1
#   acceptance item 10). ADMIN, FINANCE and SECURITY used to list every user's conversations and read their
#   messages, so approval content asked by someone in scope (MS-D128) reached users outside that approval scope.
# - N-6: GET /assistant/conversations/{id}/messages answered 404 for a missing id and 403 for another user's, so
#   conversation ids could be probed. Missing, another user's and another tenant's now get one answer.
# - N-3 (MS-D130 remainder): unknown or another tenant's ids in request bodies answered 500 (composite foreign
#   keys); they are now 4xx, the same for both.
# Reproduces audit Y's probes (probe-more.txt sections 1 and 3, probe-body-ids-run2.txt, api-probe-500-causes.txt).
# Rows of a second tenant B are written by the database superuser and removed at the end of the module.
# Needs the running stack, like the other tests/test_*_live.py files.

import json
import os
import uuid

import pytest

from tests.test_m1_approval_scope_live import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    _department,
    _login,
    _request,
    _submit,
    _user,
)

pytestmark = pytest.mark.live

UNKNOWN_ID = 2_000_000_000
NOT_FOUND = (404, {"detail": "Conversation not found"})
TENANT_B = "7e000000-0000-4000-8000-00000000d131"


def _superuser():
    import psycopg2

    host = os.getenv("POSTGRES_HOST", "localhost")
    if host in {"postgres", "db", "postgresql"}:
        host = "localhost"
    conn = psycopg2.connect(
        host=host,
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "llm_finops"),
        user=os.getenv("POSTGRES_USER", "llm_finops"),
        password=os.getenv("POSTGRES_PASSWORD", "llm_finops"),
    )
    conn.autocommit = True
    return conn


@pytest.fixture(scope="module")
def admin_headers() -> dict[str, str]:
    return _login(ADMIN_EMAIL, ADMIN_PASSWORD)


@pytest.fixture(scope="module")
def tenant_b():
    """A second tenant's department, user, project and conversation, written directly (the API has no way to)."""
    conn = _superuser()
    tag = uuid.uuid4().hex[:10]
    guard = None
    try:
        with conn.cursor() as cur:
            # SAI 20.2 SI-3 guard (MS-D134 of m1-foundation, revision e6f9b2c7a456): the unique index on a constant,
            # tenants_si3_single_tenant, makes the database refuse a second tenant for every role, and the INSERT
            # below would silently do nothing (ON CONFLICT). As in test_m1_runtime_roles_live.py, the owner lifts
            # it for this module only; the finally block deletes tenant B and puts the index back with its comment.
            # The API checks the guard only at its start, so its answers below are unaffected.
            cur.execute("SELECT obj_description(to_regclass('public.tenants_si3_single_tenant'), 'pg_class'), "
                        "to_regclass('public.tenants_si3_single_tenant') IS NOT NULL")
            comment, present = cur.fetchone()
            if present:
                cur.execute("DROP INDEX public.tenants_si3_single_tenant")
                guard = comment or ""
            cur.execute("INSERT INTO tenants (id, name, status) VALUES (%s, %s, 'ACTIVE') ON CONFLICT DO NOTHING",
                        (TENANT_B, f"m1-n1-b-{tag}"))
            cur.execute("SELECT count(*) FROM tenants WHERE id = %s", (TENANT_B,))
            assert cur.fetchone()[0] == 1, "tenant B was not created"
            cur.execute("INSERT INTO departments (tenant_id, name, monthly_budget_usd, status) "
                        "VALUES (%s, %s, 0, 'ACTIVE') RETURNING id", (TENANT_B, f"m1-n1-b-{tag}"))
            department = cur.fetchone()[0]
            cur.execute("INSERT INTO users (tenant_id, employee_no, name, email, password_hash, department_id, role, "
                        "status) VALUES (%s, %s, 'tenant b', %s, 'not-a-hash', %s, 'EMPLOYEE', 'ACTIVE') RETURNING id",
                        (TENANT_B, f"m1-n1-b-{tag}", f"m1_n1_b_{tag}@example.com", department))
            user = cur.fetchone()[0]
            cur.execute("INSERT INTO projects (tenant_id, code, name, department_id, owner_user_id, status) "
                        "VALUES (%s, %s, 'tenant b', %s, %s, 'ACTIVE') RETURNING id",
                        (TENANT_B, f"N1B{tag}", department, user))
            project = cur.fetchone()[0]
            cur.execute("INSERT INTO assistant_conversations (tenant_id, user_id, session_id, intent, status, "
                        "last_message_at, metadata_json) VALUES (%s, %s, %s, 'auto', 'OPEN', now(), '{}') RETURNING id",
                        (TENANT_B, user, f"m1-n1-b-{tag}"))
            conversation = cur.fetchone()[0]
            cur.execute("INSERT INTO assistant_messages (tenant_id, conversation_id, role, redacted_content, "
                        "message_hash, task_ids_json, sources_json, metadata_json) "
                        "VALUES (%s, %s, 'USER', %s, %s, '[]', '[]', '{}')",
                        (TENANT_B, conversation, f"tenant b secret {tag}", "0" * 64))
        yield {"department": department, "user": user, "project": project, "conversation": conversation,
               "secret": f"tenant b secret {tag}"}
    finally:
        try:
            with conn.cursor() as cur:
                for table in ("assistant_messages", "assistant_conversations", "projects", "users", "departments"):
                    cur.execute(f"DELETE FROM {table} WHERE tenant_id = %s", (TENANT_B,))  # noqa: S608 (fixed names)
                cur.execute("DELETE FROM tenants WHERE id = %s", (TENANT_B,))
        finally:
            if guard is not None:
                with conn.cursor() as cur:
                    cur.execute("CREATE UNIQUE INDEX tenants_si3_single_tenant ON public.tenants ((true))")
                    if guard:
                        cur.execute("COMMENT ON INDEX public.tenants_si3_single_tenant IS %s", (guard,))
            conn.close()


def _chat(headers: dict, message: str, context_type: str = "auto", context_id: str | None = None) -> dict:
    status, body = _request(
        "POST",
        "/assistant/chat",
        {"message": message, "context_type": context_type, "context_id": context_id,
         "session_id": f"m1-n1-{uuid.uuid4().hex[:12]}"},
        headers=headers,
    )
    assert status == 200, body
    assert isinstance(body.get("conversation_id"), int)
    return body


def _listed(headers: dict) -> list[dict]:
    items = []
    for page in range(1, 10_000):
        status, listing = _request("GET", f"/assistant/conversations?page={page}&page_size=200", headers=headers)
        assert status == 200, listing
        items.extend(listing["items"])
        if len(listing["items"]) < 200:
            return items
    raise AssertionError("listing did not end")


def _messages(headers: dict, conversation_id) -> tuple[int, dict]:
    return _request("GET", f"/assistant/conversations/{conversation_id}/messages?page=1&page_size=200",
                    headers=headers)


def test_a_conversation_is_listed_and_read_by_its_owner_only(admin_headers):
    """Audit Y N-1: FINANCE and SECURITY (and another ADMIN) listed every conversation and read its messages,
    including what the requester and ADMIN asked about request R; FINANCE cannot see R in /approval-requests."""
    department = _department(admin_headers, "m1-n1-req")
    requester, requester_headers = _user(admin_headers, "m1_n1_req", "EMPLOYEE", department_id=department)
    secret = f"m1 n1 secret {uuid.uuid4().hex[:8]}"
    request_id = str(_submit(requester_headers, secret)["id"])
    # The approval request is the context; the questions quote its reason, so the stored messages hold it.
    owned = {
        "admin": (admin_headers, _chat(admin_headers, f"請摘要這個審批申請：{secret}", "approval_request", request_id)),
        "requester": (requester_headers,
                      _chat(requester_headers, f"請摘要我的申請：{secret}", "approval_request", request_id)),
    }
    for headers, answer in owned.values():
        conversation_id = answer["conversation_id"]
        listed = {int(item["id"]): item for item in _listed(headers)}
        assert conversation_id in listed
        assert listed[conversation_id]["linked_approval_request_id"] == int(request_id)
        status, messages = _messages(headers, conversation_id)
        assert status == 200, messages
        assert secret in json.dumps(messages, ensure_ascii=False)

    readers = {
        "ADMIN (another)": "ADMIN",
        "FINANCE": "FINANCE",
        "SECURITY": "SECURITY",
        "AUDITOR": "AUDITOR",
        "MANAGER in scope of R": "MANAGER",
        "MANAGER outside": "MANAGER",
        "EMPLOYEE same department": "EMPLOYEE",
    }
    for label, role in readers.items():
        reader_department = None
        if label in {"MANAGER in scope of R", "EMPLOYEE same department"}:
            reader_department = department
        elif label == "MANAGER outside":
            reader_department = _department(admin_headers, "m1-n1-mgr")
        reader, headers = _user(admin_headers, f"m1_n1_{role.lower()}", role, department_id=reader_department)
        listed = _listed(headers)
        assert all(int(item["user_id"]) == int(reader["id"]) for item in listed), label
        assert all(item["linked_approval_request_id"] != int(request_id) for item in listed), label
        unknown = _messages(headers, UNKNOWN_ID)
        assert unknown == NOT_FOUND, (label, unknown)
        for _, answer in owned.values():
            status, body = _messages(headers, answer["conversation_id"])
            assert (status, body) == unknown, label
            assert secret not in json.dumps(body, ensure_ascii=False)
        # The reader's own conversation still works.
        own = _chat(headers, "這個月花了多少？")
        assert own["conversation_id"] in {int(item["id"]) for item in _listed(headers)}
        assert _messages(headers, own["conversation_id"])[0] == 200


def test_conversation_ids_give_no_oracle(admin_headers, tenant_b):
    """Audit Y N-6: another user's conversation answered 403 and a missing one 404. Another user's, a missing one,
    another tenant's and malformed numbers now get the same answer, for every role."""
    _, owner_headers = _user(admin_headers, "m1_n1_owner", "EMPLOYEE")
    existing = _chat(owner_headers, "哪個模型最貴？")["conversation_id"]
    for role in ("EMPLOYEE", "MANAGER", "FINANCE", "SECURITY", "AUDITOR", "ADMIN"):
        _, headers = _user(admin_headers, f"m1_n1_o_{role.lower()}", role)
        answers = {
            "another user's": _messages(headers, existing),
            "another tenant's": _messages(headers, tenant_b["conversation"]),
            "missing": _messages(headers, UNKNOWN_ID),
            "zero": _messages(headers, 0),
            "negative": _messages(headers, -1),
        }
        assert all(answer == NOT_FOUND for answer in answers.values()), (role, answers)
        assert tenant_b["secret"] not in json.dumps(answers, ensure_ascii=False)
        assert tenant_b["conversation"] not in {int(item["id"]) for item in _listed(headers)}
    # Not even ADMIN reads tenant B's conversation.
    assert _messages(admin_headers, tenant_b["conversation"]) == NOT_FOUND


@pytest.fixture(scope="module")
def references(admin_headers):
    """Real rows for the body id checks: a usage purpose, an API key, a project, an AI account and a model."""
    status, me = _request("GET", "/me", headers=admin_headers)
    assert status == 200, me
    conn = _superuser()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM providers WHERE code = 'openai'")
            provider_id = cur.fetchone()[0]
    finally:
        conn.close()
    tag = uuid.uuid4().hex[:8]
    department = int(me["department_id"])
    status, purpose = _request("POST", "/usage-purposes", {"code": f"N1UP{tag}", "name": f"m1 n1 {tag}"},
                               headers=admin_headers)
    assert status == 200, purpose
    status, api_key = _request(
        "POST", "/api-keys",
        {"provider_id": provider_id, "name": f"m1 n1 {tag}", "plain_secret": f"m1-n1-ref-{tag}",
         "owner_user_id": int(me["id"]), "department_id": department},
        headers=admin_headers,
    )
    assert status == 200, api_key
    status, project = _request("POST", "/projects", {"code": f"N1P{tag}", "name": "m1 n1", "department_id": department,
                                                     "owner_user_id": int(me["id"])}, headers=admin_headers)
    assert status == 200, project
    status, account = _request("POST", "/ai-accounts", {"vendor": "m1n1", "product": "p", "plan": tag, "seats": 1,
                                                        "monthly_cost_usd": "1", "owner_user_id": int(me["id"])},
                               headers=admin_headers)
    assert status == 200, account
    status, model = _request("POST", "/models", {"provider_id": provider_id, "model_code": f"m1-n1-{tag}",
                                                 "display_name": "m1 n1", "context_window": 1000},
                             headers=admin_headers)
    assert status == 200, model
    return {"me": int(me["id"]), "department": department, "provider": provider_id, "purpose": int(purpose["id"]),
            "api_key": int(api_key["id"]), "project": int(project["id"]), "account": int(account["id"]),
            "model": model}


def _body_cases(refs: dict, department: int, user: int, project: int) -> list[tuple[str, str, dict, tuple]]:
    """(method, path, body, expected answer) for one set of bad ids: unknown ones or tenant B's."""
    tag = uuid.uuid4().hex[:8]
    gateway = {"provider_code": "openai", "model_code": refs["model"]["model_code"], "message": "hi"}
    return [
        ("POST", "/projects", {"code": f"N1A{tag}", "name": "x", "department_id": department, "owner_user_id": refs["me"]},
         (400, {"detail": "Invalid department_id"})),
        ("POST", "/projects", {"code": f"N1B{tag}", "name": "x", "department_id": refs["department"],
                               "owner_user_id": user}, (400, {"detail": "Invalid owner_user_id"})),
        ("PATCH", f"/projects/{refs['project']}", {"department_id": department}, (400, {"detail": "Invalid department_id"})),
        ("PATCH", f"/projects/{refs['project']}", {"owner_user_id": user}, (400, {"detail": "Invalid owner_user_id"})),
        ("POST", "/work-outputs", {"usage_purpose_id": refs["purpose"], "output_title": "x", "api_key_id": refs["api_key"],
                                   "project_id": project}, (400, {"detail": "Invalid project_id"})),
        ("POST", "/resource-usage-events", {"api_key_id": refs["api_key"], "project_id": project},
         (400, {"detail": "Invalid project_id"})),
        ("POST", "/resource-usage-events", {"api_key_id": refs["api_key"], "actor_user_id": user},
         (400, {"detail": "Invalid actor_user_id"})),
        ("POST", "/resource-usage-events", {"ai_account_id": refs["account"], "department_id": department},
         (400, {"detail": "Invalid department_id"})),
        ("POST", "/gateway/chat", {**gateway, "request_id": f"n1r-{tag}", "idempotency_key": f"n1k-{tag}",
                                   "project_id": project},
         (400, {"detail": {"request_id": f"n1r-{tag}", "error_code": "INVALID_PROJECT_ID",
                           "message": "Invalid project_id", "retryable": False}})),
    ]


def test_unknown_and_other_tenant_ids_in_bodies_are_400_not_500(admin_headers, references, tenant_b):
    """Audit Y N-3 (MS-D130 remainder): these body fields answered 500 (`*_fkey_tenant`). A missing id and tenant
    B's id now get the same 400, and nothing is written."""
    for label, ids in (("unknown", (UNKNOWN_ID, UNKNOWN_ID, UNKNOWN_ID)),
                       ("tenant B", (tenant_b["department"], tenant_b["user"], tenant_b["project"]))):
        for method, path, body, expected in _body_cases(references, *ids):
            answer = _request(method, path, body, headers=admin_headers)
            assert answer == expected, (label, method, path, body, answer)
    status, project = _request("GET", "/projects?page=1&page_size=200", headers=admin_headers)
    row = next(item for item in project["items"] if int(item["id"]) == references["project"])
    assert (row["department_id"], row["owner_user_id"]) == (references["department"], references["me"])
    conn = _superuser()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT name FROM projects WHERE id = %s", (tenant_b["project"],))
            assert cur.fetchone()[0] == "tenant b"
    finally:
        conn.close()


def test_model_bodies_with_unknown_ids_are_4xx_not_500(admin_headers, references):
    """Found by the same sweep: POST /models with an unknown provider_id, a price for an unknown model and a
    duplicate model code answered 500 (models_provider_id_fkey_tenant, model_prices_model_id_fkey_tenant,
    uq_provider_model_code)."""
    status, body = _request("POST", "/models", {"provider_id": UNKNOWN_ID, "model_code": f"n1-{uuid.uuid4().hex[:6]}",
                                                "display_name": "x", "context_window": 1}, headers=admin_headers)
    assert (status, body) == (400, {"detail": "Invalid provider_id"})
    price = {"model_id": UNKNOWN_ID, "input_price_per_1m": "1", "output_price_per_1m": "1", "currency": "USD",
             "effective_from": "2026-01-01T00:00:00Z"}
    status, body = _request("POST", f"/models/{UNKNOWN_ID}/prices", price, headers=admin_headers)
    assert (status, body) == (404, {"detail": "Model not found"})
    model = references["model"]
    status, body = _request("POST", "/models", {"provider_id": references["provider"], "model_code": model["model_code"],
                                                "display_name": "again", "context_window": 1}, headers=admin_headers)
    assert (status, body) == (409, {"detail": "Model code already exists for this provider"})


def test_out_of_scope_departments_stay_403_whatever_the_id(admin_headers, references):
    """The new reference checks run after the scope checks, so a MANAGER learns nothing about department ids
    outside their scope: an existing other department and an unknown id get the same 403."""
    own = _department(admin_headers, "m1-n1-own")
    other = _department(admin_headers, "m1-n1-other")
    _, manager_headers = _user(admin_headers, "m1_n1_scope_mgr", "MANAGER", department_id=own)
    answers = [
        _request("POST", "/resource-usage-events", {"ai_account_id": references["account"], "department_id": department},
                 headers=manager_headers)
        for department in (other, UNKNOWN_ID)
    ]
    assert answers[0] == answers[1], answers
    assert answers[0][0] == 403, answers


def test_the_assistant_audit_row_does_not_keep_the_answer(admin_headers):
    """MS-D141: the audit row of POST /assistant/chat kept the first 300 characters of the answer, which can quote
    an approval reason; audit readers (EP-O1, tenant scope) are not limited to that approval's scope."""
    secret = f"m1 n1 audit {uuid.uuid4().hex[:8]}"
    answer = _chat(admin_headers, f"請說明：{secret}")
    conn = _superuser()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT metadata_json FROM audit_logs WHERE action = 'ASSISTANT_CHAT' "
                        "AND resource_id = %s", (answer["trace_id"],))
            rows = cur.fetchall()
    finally:
        conn.close()
    assert len(rows) == 1
    metadata = rows[0][0]
    assert "answer_summary" not in metadata
    assert metadata["answer_chars"] == len(answer["answer"])
    assert answer["answer"][:40] not in json.dumps(metadata, ensure_ascii=False)
