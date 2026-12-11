# File Path: backend/tests/test_approval_flow_live.py
# Timestamp: 2026-12-11T00:00:00+08:00
# Version: v0.1
# Normal approval flow (audit M-4): an employee submits a request, the proper approver decides it once.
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


def _create_user(admin_headers: dict, prefix: str, role: str, manager_id: int | None = None) -> tuple[dict, dict]:
    status, me = _request("GET", "/me", headers=admin_headers)
    assert status == 200, me
    unique = f"{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    email = f"{prefix}_{unique}@example.com"
    status, user = _request(
        "POST",
        "/users",
        {
            "employee_no": f"{prefix}-{unique}",
            "name": f"{prefix} user",
            "email": email,
            "password": USER_PASSWORD,
            "department_id": int(me["department_id"]),
            "manager_id": manager_id,
            "role": role,
        },
        headers=admin_headers,
    )
    assert status == 200, user
    assert user["status"] == "ACTIVE"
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


def _decide(request_id: int, action: str, headers: dict, reason: str = "ok") -> tuple[int, dict]:
    return _request("POST", f"/approval-requests/{request_id}/{action}", {"decision_reason": reason}, headers=headers)


def _status_seen_by(headers: dict, request_id: int) -> str:
    status, page = _request("GET", "/approval-requests?page=1&page_size=100&sort_by=id&sort_order=desc", headers=headers)
    assert status == 200, page
    matches = [item for item in page["items"] if item["id"] == request_id]
    assert len(matches) == 1, page
    return matches[0]["status"]


def test_manager_approves_employee_request_once(admin_headers):
    manager, manager_headers = _create_user(admin_headers, "flow_mgr", "MANAGER")
    employee, employee_headers = _create_user(admin_headers, "flow_emp", "EMPLOYEE", manager_id=manager["id"])
    assert employee["manager_id"] == manager["id"]
    _, other_manager_headers = _create_user(admin_headers, "flow_other_mgr", "MANAGER")
    _, other_employee_headers = _create_user(admin_headers, "flow_other_emp", "EMPLOYEE", manager_id=manager["id"])

    created = _submit(employee_headers, "approval flow: manager approves")
    assert created["requester_id"] == employee["id"]

    # Neither the requester, another employee, nor a manager who is not the approver can decide it.
    status, body = _decide(created["id"], "approve", employee_headers)
    assert status == 403, body
    status, body = _decide(created["id"], "approve", other_employee_headers)
    assert status == 403, body
    status, body = _decide(created["id"], "approve", other_manager_headers)
    assert status == 403, body
    assert body.get("detail") == "Not approver"
    assert _status_seen_by(employee_headers, created["id"]) == "PENDING"

    status, approved = _decide(created["id"], "approve", manager_headers, "within budget")
    assert status == 200, approved
    assert approved["id"] == created["id"]
    assert approved["status"] == "APPROVED"
    assert approved["requester_id"] == employee["id"]
    assert _status_seen_by(employee_headers, created["id"]) == "APPROVED"

    # A decided request has no pending step: deciding it again is a conflict and changes nothing.
    status, body = _decide(created["id"], "approve", manager_headers)
    assert status == 409, body
    assert body.get("detail") == "No pending approval step"
    status, body = _decide(created["id"], "reject", manager_headers)
    assert status == 409, body
    status, body = _decide(created["id"], "approve", admin_headers)
    assert status == 409, body
    assert _status_seen_by(employee_headers, created["id"]) == "APPROVED"


def test_admin_approves_employee_request_once(admin_headers):
    manager, _ = _create_user(admin_headers, "flow_adm_mgr", "MANAGER")
    _, employee_headers = _create_user(admin_headers, "flow_adm_emp", "EMPLOYEE", manager_id=manager["id"])

    created = _submit(employee_headers, "approval flow: admin approves")
    status, approved = _decide(created["id"], "approve", admin_headers, "admin decision")
    assert status == 200, approved
    assert approved["status"] == "APPROVED"

    status, body = _decide(created["id"], "approve", admin_headers)
    assert status == 409, body
    assert _status_seen_by(employee_headers, created["id"]) == "APPROVED"
