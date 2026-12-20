# File Path: backend/tests/test_m1_scope_followup_live.py
# Timestamp: 2026-12-20T21:00:00+08:00
# Version: v0.1
# M1 S1 follow-up for audit W (H-1, H-2, M-1; MS-D127 write side; MS-D128, MS-D129, MS-D130).
# - H-1: only ADMIN may change the department tree, managers and budgets (SAI-MS v1.2.0-rc.3 S-023B:
#   department.write is ADMIN/TENANT_OWNER, MANAGER read-only), so a MANAGER cannot widen their own scope.
# - H-2: Ask FinOps reads an approval request only through the single approval scope rule; a missing id and an
#   out-of-scope id get the same answer as /approval-requests, with no content and no 500.
# - M-1: unknown ids in the request body are 4xx, not 500.
# Reproduces audit W's probes (department-reparent-probe.txt, assistant-approval-probe.txt, body-id-probe.txt).
# Needs the running stack, like the other tests/test_*_live.py files.

import uuid

import pytest

from tests.test_m1_approval_scope_live import (
    OUT_OF_SCOPE,
    _department,
    _login,
    _request,
    _submit,
    _user,
    _visible,
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
)

pytestmark = pytest.mark.live

UNKNOWN_ID = 2_000_000_000
CYCLE = {"error_code": "DEPARTMENT_CYCLE", "message": "不能把部門搬到自己的子部門底下。", "retryable": False}


@pytest.fixture(scope="module")
def admin_headers() -> dict[str, str]:
    return _login(ADMIN_EMAIL, ADMIN_PASSWORD)


def _department_row(admin_headers: dict, department_id: int) -> dict:
    for page in range(1, 10_000):
        status, listing = _request("GET", f"/departments?page={page}&page_size=200", headers=admin_headers)
        assert status == 200, listing
        for item in listing["items"]:
            if int(item["id"]) == department_id:
                return item
        if len(listing["items"]) < 200:
            raise AssertionError(f"department {department_id} not listed")
    raise AssertionError("listing did not end")


def _chat(headers: dict, context_type: str, context_id: str | None) -> tuple[int, dict]:
    return _request(
        "POST",
        "/assistant/chat",
        {"message": "請摘要這個審批申請", "context_type": context_type, "context_id": context_id},
        headers=headers,
    )


def test_a_manager_cannot_change_any_department_so_cannot_widen_the_approval_scope(admin_headers):
    """Audit W H-1: PATCH /departments/{other} {"parent_id": own} used to pull another department under the manager."""
    own = _department(admin_headers, "m1-h1-own")
    other = _department(admin_headers, "m1-h1-other")
    manager, manager_headers = _user(admin_headers, "m1_h1_mgr", "MANAGER", department_id=own)
    _, requester_headers = _user(admin_headers, "m1_h1_req", "EMPLOYEE", department_id=other)
    secret = f"m1 h1 secret {uuid.uuid4().hex[:8]}"
    created = _submit(requester_headers, secret)
    assert _visible(manager_headers, int(created["id"])) is None
    before_other = _department_row(admin_headers, other)
    before_own = _department_row(admin_headers, own)

    attempts = [
        (other, {"parent_id": own}),
        (other, {"manager_user_id": manager["id"]}),
        (other, {"monthly_budget_usd": "999999"}),
        (other, {"status": "INACTIVE"}),
        (other, {"name": f"renamed-{uuid.uuid4().hex[:6]}"}),
        (own, {"monthly_budget_usd": "999999"}),  # own department too: budgets are department.write
        (own, {"parent_id": other}),
    ]
    for department_id, body in attempts:
        status, answer = _request("PATCH", f"/departments/{department_id}", body, headers=manager_headers)
        assert status == 403, (department_id, body, answer)
    # A department that does not exist gets the same 403 (role check first), so it is no id oracle.
    status, _ = _request("PATCH", f"/departments/{UNKNOWN_ID}", {"parent_id": own}, headers=manager_headers)
    assert status == 403

    assert _department_row(admin_headers, other) == before_other
    assert _department_row(admin_headers, own) == before_own
    assert _visible(manager_headers, int(created["id"])) is None
    status, body = _request("POST", f"/approval-requests/{created['id']}/approve", {"decision_reason": "x"},
                            headers=manager_headers)
    assert (status, body) == (403, OUT_OF_SCOPE)


def test_finance_and_other_roles_cannot_change_departments(admin_headers):
    target = _department(admin_headers, "m1-h1-roles")
    for role in ("FINANCE", "EMPLOYEE", "SECURITY", "AUDITOR"):
        _, headers = _user(admin_headers, f"m1_h1_{role.lower()}", role)
        status, body = _request("PATCH", f"/departments/{target}", {"monthly_budget_usd": "1"}, headers=headers)
        assert status == 403, (role, body)
        status, body = _request("POST", "/departments", {"name": f"m1-h1-{uuid.uuid4().hex[:6]}"}, headers=headers)
        assert status == 403, (role, body)


def test_admin_cannot_write_a_department_cycle(admin_headers):
    """MS-D127 write side (S-023B auto 5): a move under its own sub-department is 422 DEPARTMENT_CYCLE."""
    top = _department(admin_headers, "m1-cyc-top")
    middle = _department(admin_headers, "m1-cyc-mid", parent_id=top)
    bottom = _department(admin_headers, "m1-cyc-bot", parent_id=middle)
    for department_id, parent_id in ((top, bottom), (top, middle), (middle, bottom), (top, top)):
        status, body = _request("PATCH", f"/departments/{department_id}", {"parent_id": parent_id},
                                headers=admin_headers)
        assert (status, body) == (422, {"detail": CYCLE}), (department_id, parent_id)
    assert _department_row(admin_headers, top)["parent_id"] is None
    # A move that is not a cycle still works.
    other = _department(admin_headers, "m1-cyc-other")
    status, body = _request("PATCH", f"/departments/{bottom}", {"parent_id": other}, headers=admin_headers)
    assert status == 200, body
    assert int(body["parent_id"]) == other


def test_unknown_ids_in_department_bodies_are_400_not_500(admin_headers):
    """Audit W M-1: POST /departments with an unknown parent_id answered 500 (composite foreign key)."""
    status, body = _request("POST", "/departments", {"name": f"m1-m1-{uuid.uuid4().hex[:6]}", "parent_id": UNKNOWN_ID},
                            headers=admin_headers)
    assert (status, body) == (400, {"detail": "Invalid parent_id"})
    status, body = _request("POST", "/departments",
                            {"name": f"m1-m1-{uuid.uuid4().hex[:6]}", "manager_user_id": UNKNOWN_ID},
                            headers=admin_headers)
    assert (status, body) == (400, {"detail": "Invalid manager_user_id"})
    target = _department(admin_headers, "m1-m1-target")
    status, body = _request("PATCH", f"/departments/{target}", {"parent_id": UNKNOWN_ID}, headers=admin_headers)
    assert (status, body) == (400, {"detail": "Invalid parent_id"})
    status, body = _request("PATCH", f"/departments/{target}", {"manager_user_id": UNKNOWN_ID}, headers=admin_headers)
    assert (status, body) == (400, {"detail": "Invalid manager_user_id"})


@pytest.mark.parametrize("context_type", ["approval_request", "auto"])
def test_ask_finops_uses_the_approval_scope_and_gives_no_id_oracle(admin_headers, context_type):
    """Audit W H-2: an out-of-scope MANAGER/FINANCE pulled any request into the assistant context (200), and an
    unknown id answered 500. Both now get the /approval-requests answer, with no content."""
    _, requester_headers = _user(admin_headers, "m1_h2_req", "EMPLOYEE",
                                 department_id=_department(admin_headers, "m1-h2-req"))
    secret = f"m1 h2 secret {uuid.uuid4().hex[:8]}"
    created = _submit(requester_headers, secret)
    request_id = str(created["id"])
    _, manager_headers = _user(admin_headers, "m1_h2_mgr", "MANAGER",
                               department_id=_department(admin_headers, "m1-h2-mgr"))
    _, finance_headers = _user(admin_headers, "m1_h2_fin", "FINANCE")
    _, employee_headers = _user(admin_headers, "m1_h2_emp", "EMPLOYEE")

    for headers in (manager_headers, finance_headers, employee_headers):
        existing = _chat(headers, context_type, request_id)
        missing = _chat(headers, context_type, str(UNKNOWN_ID))
        assert existing == missing == (403, OUT_OF_SCOPE), (existing, missing)
        assert secret not in str(existing)
        # No conversation was opened or linked for the refused chat.
        status, listing = _request("GET", "/assistant/conversations?page=1&page_size=200", headers=headers)
        assert status == 200, listing
        assert all(item.get("linked_approval_request_id") != int(request_id) for item in listing["items"])

    # ADMIN sees every request, so for ADMIN an unknown id is simply not found (not 500).
    assert _chat(admin_headers, context_type, str(UNKNOWN_ID)) == (404, {"detail": "Request not found"})

    # In scope still works: the requester, and ADMIN, get the request into the context.
    for headers in (requester_headers, admin_headers):
        status, body = _chat(headers, context_type, request_id)
        assert status == 200, body
        keys = {source["source_key"]: source for source in body["sources"]}
        assert keys["approval_requests.detail"]["source_id"] == request_id


def test_a_manager_in_scope_still_gets_the_request_into_the_assistant_context(admin_headers):
    department = _department(admin_headers, "m1-h2-in")
    _, manager_headers = _user(admin_headers, "m1_h2_in_mgr", "MANAGER", department_id=department)
    _, requester_headers = _user(admin_headers, "m1_h2_in_req", "EMPLOYEE",
                                 department_id=_department(admin_headers, "m1-h2-in-sub", parent_id=department))
    created = _submit(requester_headers, f"m1 h2 in {uuid.uuid4().hex[:8]}")
    status, body = _chat(manager_headers, "approval_request", str(created["id"]))
    assert status == 200, body
    assert any(source["source_key"] == "approval_requests.detail" for source in body["sources"])
