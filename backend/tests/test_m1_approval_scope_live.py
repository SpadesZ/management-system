# File Path: backend/tests/test_m1_approval_scope_live.py
# Timestamp: 2026-12-20T12:00:00+08:00
# Version: v0.2
# M1 slice 1: approval requests are limited to the caller's scope (SAI-MS v1.2.0-rc.3 MS-BE-011, the F M-1
# regression that plan section 25.9 M1 lists as "fix first"; MS-D40). Replaces the known-defect test
# test_kd_ms_d40_manager_and_finance_read_approval_requests_of_every_department (see docs/Known_Defects.md).
# Users are created through the admin API, never through public registration (MS-D08).
# Needs the running stack, like the other tests/test_*_live.py files.

import json
import os
import time
import urllib.error
import urllib.request
import uuid

import pytest

BASE_URL = os.getenv("BASE_URL", "http://localhost:18001").rstrip("/")
ADMIN_EMAIL = os.getenv("DEFAULT_ADMIN_EMAIL", "admin@example.com")
ADMIN_PASSWORD = os.getenv("DEFAULT_ADMIN_PASSWORD", "ChangeThisPassword!")
USER_PASSWORD = "Passw0rd!"
OUT_OF_SCOPE = {"detail": "Request not found or outside your approval scope"}
DECISIONS = ("approve", "reject", "return")

pytestmark = pytest.mark.live


def _request(method: str, path: str, payload: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    req_headers = {"Content-Type": "application/json"} if payload is not None else {}
    req_headers.update(headers or {})
    request = urllib.request.Request(f"{BASE_URL}{path}", data=body, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read().decode("utf-8")
            return response.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            return exc.code, json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            return exc.code, {"raw": raw}


def _login(email: str, password: str) -> dict[str, str]:
    status, payload = _request("POST", "/auth/login", {"email": email, "password": password})
    assert status == 200, payload
    return {"Authorization": f"Bearer {payload['access_token']}"}


@pytest.fixture(scope="module")
def admin_headers() -> dict[str, str]:
    return _login(ADMIN_EMAIL, ADMIN_PASSWORD)


def _unique() -> str:
    return f"{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"


def _department(admin_headers: dict, prefix: str, parent_id: int | None = None) -> int:
    status, body = _request(
        "POST", "/departments", {"name": f"{prefix}-{_unique()}", "parent_id": parent_id}, headers=admin_headers
    )
    assert status == 200, body
    assert body.get("parent_id") == parent_id
    return int(body["id"])


def _user(
    admin_headers: dict, prefix: str, role: str, department_id: int | None = None, manager_id: int | None = None
) -> tuple[dict, dict]:
    if department_id is None:
        status, me = _request("GET", "/me", headers=admin_headers)
        assert status == 200, me
        department_id = int(me["department_id"])
    unique = _unique()
    email = f"{prefix}_{unique}@example.com"
    status, user = _request(
        "POST",
        "/users",
        {
            "employee_no": f"{prefix}-{unique}",
            "name": f"{prefix} user",
            "email": email,
            "password": USER_PASSWORD,
            "department_id": department_id,
            "manager_id": manager_id,
            "role": role,
        },
        headers=admin_headers,
    )
    assert status == 200, user
    assert user["role"] == role
    assert int(user["department_id"]) == department_id
    return user, _login(email, USER_PASSWORD)


def _submit(headers: dict, reason: str) -> dict:
    status, created = _request(
        "POST",
        "/approval-requests",
        {"request_type": "BUDGET_INCREASE", "target_type": "department", "reason": reason},
        headers=headers,
    )
    assert status == 200, created
    assert created["status"] == "PENDING"
    return created


def _visible(headers: dict, request_id: int, status_filter: str | None = None) -> dict | None:
    """Read every page of the caller's list, so the answer does not depend on order or on the total."""
    suffix = f"&status={status_filter}" if status_filter else ""
    for page in range(1, 10_000):
        status, listing = _request("GET", f"/approval-requests?page={page}&page_size=200{suffix}", headers=headers)
        assert status == 200, listing
        for item in listing["items"]:
            if int(item["id"]) == request_id:
                return item
        if len(listing["items"]) < 200:
            return None
    raise AssertionError("listing did not end")


def _all_visible_ids(headers: dict) -> set[int]:
    ids: set[int] = set()
    for page in range(1, 10_000):
        status, listing = _request("GET", f"/approval-requests?page={page}&page_size=200", headers=headers)
        assert status == 200, listing
        ids.update(int(item["id"]) for item in listing["items"])
        if len(listing["items"]) < 200:
            return ids
    raise AssertionError("listing did not end")


def _decide(request_id: int, action: str, headers: dict, reason: str = "ok") -> tuple[int, dict]:
    return _request("POST", f"/approval-requests/{request_id}/{action}", {"decision_reason": reason}, headers=headers)


def _assert_refused_without_content(request_id: int, headers: dict, secret_reason: str) -> None:
    for action in DECISIONS:
        status, body = _decide(request_id, action, headers, reason=f"probe {action}")
        assert (status, body) == (403, OUT_OF_SCOPE), (action, status, body)
        assert secret_reason not in json.dumps(body)


def _status_for(headers: dict, request_id: int) -> str:
    item = _visible(headers, request_id)
    assert item is not None
    return item["status"]


def test_ms_d40_regression_manager_and_finance_outside_scope_do_not_see_the_request(admin_headers):
    """The F M-1 / MS-D40 scenario: an employee of a new department submits a request; a MANAGER and a
    FINANCE user of another department neither see it (any page, any status filter) nor can decide it."""
    other_department_id = _department(admin_headers, "m1-d40")
    requester, requester_headers = _user(admin_headers, "m1_d40_req", "EMPLOYEE", department_id=other_department_id)
    reason = f"m1 d40 private reason {uuid.uuid4().hex[:8]}"
    created = _submit(requester_headers, reason)
    assert created["requester_id"] == requester["id"]

    for role in ("MANAGER", "FINANCE"):
        reader, reader_headers = _user(admin_headers, f"m1_d40_{role.lower()}", role)  # admin's department
        assert int(reader["department_id"]) != other_department_id
        for status_filter in (None, "PENDING"):
            assert _visible(reader_headers, int(created["id"]), status_filter) is None, (role, status_filter)
        _assert_refused_without_content(int(created["id"]), reader_headers, reason)

    # Nothing was decided by the refused calls.
    assert _status_for(requester_headers, int(created["id"])) == "PENDING"
    assert _status_for(admin_headers, int(created["id"])) == "PENDING"


def test_manager_scope_is_own_department_and_its_sub_departments(admin_headers):
    parent = _department(admin_headers, "m1-scope-parent")
    child = _department(admin_headers, "m1-scope-child", parent_id=parent)
    grandchild = _department(admin_headers, "m1-scope-grandchild", parent_id=child)
    sibling = _department(admin_headers, "m1-scope-sibling", parent_id=parent)

    _, parent_manager_headers = _user(admin_headers, "m1_scope_pm", "MANAGER", department_id=parent)
    child_manager, child_manager_headers = _user(admin_headers, "m1_scope_cm", "MANAGER", department_id=child)
    _, sibling_manager_headers = _user(admin_headers, "m1_scope_sm", "MANAGER", department_id=sibling)
    grandchild_manager, grandchild_manager_headers = _user(
        admin_headers, "m1_scope_gm", "MANAGER", department_id=grandchild
    )
    _, requester_headers = _user(
        admin_headers, "m1_scope_req", "EMPLOYEE", department_id=grandchild, manager_id=grandchild_manager["id"]
    )
    reason = f"m1 scope tree {uuid.uuid4().hex[:8]}"
    created = _submit(requester_headers, reason)
    request_id = int(created["id"])

    # Managers above the requester in the department tree see it; reading needs no assignment.
    for headers in (parent_manager_headers, child_manager_headers, grandchild_manager_headers):
        item = _visible(headers, request_id)
        assert item is not None
        assert item["reason"] == reason
    # In scope but not the assigned approver: the existing "Not approver" answer, and nothing changes.
    for headers in (parent_manager_headers, child_manager_headers):
        status, body = _decide(request_id, "approve", headers)
        assert status == 403, body
        assert body.get("detail") == "Not approver"
    # A manager of a sibling department is outside the subtree.
    assert _visible(sibling_manager_headers, request_id) is None
    _assert_refused_without_content(request_id, sibling_manager_headers, reason)
    # A manager of a department below the requester's does not see upwards.
    _, below_headers = _user(
        admin_headers, "m1_scope_below", "MANAGER", department_id=_department(admin_headers, "m1-below", grandchild)
    )
    assert _visible(below_headers, request_id) is None
    _assert_refused_without_content(request_id, below_headers, reason)

    assert _status_for(requester_headers, request_id) == "PENDING"
    status, approved = _decide(request_id, "approve", grandchild_manager_headers, "assigned and in scope")
    assert status == 200, approved
    assert approved["status"] == "APPROVED"
    assert child_manager["id"] != grandchild_manager["id"]


def test_finance_sees_and_decides_only_requests_with_a_step_assigned_to_them(admin_headers):
    finance, finance_headers = _user(admin_headers, "m1_fin", "FINANCE")
    manager, _ = _user(admin_headers, "m1_fin_mgr", "MANAGER")
    # Same department as the FINANCE user, but the step is assigned to the manager.
    _, not_assigned_headers = _user(admin_headers, "m1_fin_req1", "EMPLOYEE", manager_id=manager["id"])
    not_assigned_reason = f"m1 finance not assigned {uuid.uuid4().hex[:8]}"
    not_assigned = _submit(not_assigned_headers, not_assigned_reason)
    assert _visible(finance_headers, int(not_assigned["id"])) is None
    _assert_refused_without_content(int(not_assigned["id"]), finance_headers, not_assigned_reason)

    # The step is assigned to the FINANCE user: visible and decidable.
    _, assigned_headers = _user(admin_headers, "m1_fin_req2", "EMPLOYEE", manager_id=finance["id"])
    assigned = _submit(assigned_headers, f"m1 finance assigned {uuid.uuid4().hex[:8]}")
    assert _visible(finance_headers, int(assigned["id"])) is not None
    status, rejected = _decide(int(assigned["id"]), "reject", finance_headers, "over budget")
    assert status == 200, rejected
    assert rejected["status"] == "REJECTED"
    # Still visible after the decision (the step stays assigned to them).
    assert _status_for(finance_headers, int(assigned["id"])) == "REJECTED"

    # Their own request is visible to them.
    own = _submit(finance_headers, f"m1 finance own {uuid.uuid4().hex[:8]}")
    assert _visible(finance_headers, int(own["id"])) is not None

    # Every request the FINANCE user can list is their own or has a step assigned to them.
    visible_ids = _all_visible_ids(finance_headers)
    assert visible_ids >= {int(assigned["id"]), int(own["id"])}
    assert int(not_assigned["id"]) not in visible_ids


def test_a_step_assigned_outside_the_manager_tree_does_not_widen_the_scope(admin_headers):
    """Stricter reading recorded in docs/M1_Plan.md: the requester's department decides the scope, an
    assignment alone does not. Only ADMIN can decide such a request."""
    manager_department = _department(admin_headers, "m1-cross-a")
    requester_department = _department(admin_headers, "m1-cross-b")
    manager, manager_headers = _user(admin_headers, "m1_cross_mgr", "MANAGER", department_id=manager_department)
    _, requester_headers = _user(
        admin_headers, "m1_cross_req", "EMPLOYEE", department_id=requester_department, manager_id=manager["id"]
    )
    reason = f"m1 cross department {uuid.uuid4().hex[:8]}"
    created = _submit(requester_headers, reason)
    request_id = int(created["id"])

    assert _visible(manager_headers, request_id) is None
    _assert_refused_without_content(request_id, manager_headers, reason)
    assert _status_for(requester_headers, request_id) == "PENDING"

    status, approved = _decide(request_id, "approve", admin_headers, "admin decides")
    assert status == 200, approved
    assert approved["status"] == "APPROVED"
    # A decided request is still refused with the same answer, not with 409 (which would confirm it exists).
    _assert_refused_without_content(request_id, manager_headers, reason)


def test_unknown_and_out_of_scope_request_ids_get_the_same_answer(admin_headers):
    department_id = _department(admin_headers, "m1-probe")
    _, requester_headers = _user(admin_headers, "m1_probe_req", "EMPLOYEE", department_id=department_id)
    created = _submit(requester_headers, f"m1 probe {uuid.uuid4().hex[:8]}")
    unknown_id = int(created["id"]) + 10_000_000
    _, manager_headers = _user(admin_headers, "m1_probe_mgr", "MANAGER")
    _, finance_headers = _user(admin_headers, "m1_probe_fin", "FINANCE")
    for headers in (manager_headers, finance_headers):
        for action in DECISIONS:
            assert _decide(unknown_id, action, headers) == _decide(int(created["id"]), action, headers) == (
                403,
                OUT_OF_SCOPE,
            )
    # ADMIN sees everything, so for ADMIN an unknown id is simply not found.
    status, body = _decide(unknown_id, "approve", admin_headers)
    assert (status, body) == (404, {"detail": "Request not found"})


def test_other_roles_see_only_their_own_requests(admin_headers):
    manager, _ = _user(admin_headers, "m1_own_mgr", "MANAGER")
    _, requester_headers = _user(admin_headers, "m1_own_req", "EMPLOYEE", manager_id=manager["id"])
    created = _submit(requester_headers, f"m1 own {uuid.uuid4().hex[:8]}")
    for role in ("EMPLOYEE", "SECURITY", "AUDITOR"):
        _, headers = _user(admin_headers, f"m1_own_{role.lower()}", role)  # same department as the requester
        assert _visible(headers, int(created["id"])) is None, role
        own = _submit(headers, f"m1 own {role} {uuid.uuid4().hex[:8]}")
        assert _all_visible_ids(headers) == {int(own["id"])}, role
        for action in DECISIONS:
            status, body = _decide(int(created["id"]), action, headers)
            assert status == 403, (role, action, body)
            assert "reason" not in body


def _write_parent_directly(department_id: int, parent_id: int) -> None:
    """Write departments.parent_id with the configured database superuser (bypasses the API and RLS)."""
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
    try:
        with conn, conn.cursor() as cur:
            cur.execute("UPDATE departments SET parent_id = %s WHERE id = %s", (parent_id, department_id))
            assert cur.rowcount == 1
    finally:
        conn.close()


def test_a_department_cycle_does_not_hang_the_manager_scope(admin_headers):
    """A parent_id cycle (MS-D127) must not hang the scope query. PATCH /departments now refuses cycles
    (422 DEPARTMENT_CYCLE, tests/test_m1_scope_followup_live.py), but a cycle written before that fix or outside
    the API can still exist, so the cycle is written here directly in the database."""
    first = _department(admin_headers, "m1-cycle-x")
    second = _department(admin_headers, "m1-cycle-y", parent_id=first)
    _write_parent_directly(first, second)
    status, body = _request("GET", "/departments?page=1&page_size=200", headers=admin_headers)
    assert status == 200, body
    _, manager_headers = _user(admin_headers, "m1_cycle_mgr", "MANAGER", department_id=first)
    _, requester_headers = _user(admin_headers, "m1_cycle_req", "EMPLOYEE", department_id=second)
    created = _submit(requester_headers, f"m1 cycle {uuid.uuid4().hex[:8]}")

    started = time.monotonic()
    item = _visible(manager_headers, int(created["id"]))
    elapsed = time.monotonic() - started
    assert item is not None  # second is below first through the cycle
    assert elapsed < 10, elapsed
