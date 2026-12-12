# File Path: backend/tests/known_defects/test_kd_live.py
# Timestamp: 2026-12-12T18:00:00+08:00
# Version: v0.4
# Known-defect reproductions that need the running stack (API, PostgreSQL, Redis).
# Each test passes while the defect exists. See tests/known_defects/README.md.

import json
import os
import time
import urllib.error
import urllib.request
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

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


def _register_employee(prefix: str) -> tuple[int, str, dict]:
    _, options = _request("GET", "/auth/register/options")
    department_id = int(options["departments"][0]["id"])
    email = f"{prefix}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}@example.com"
    status, user = _request(
        "POST",
        "/auth/register",
        {"name": f"{prefix} user", "email": email, "password": USER_PASSWORD, "department_id": department_id},
    )
    assert status == 200, user
    return int(user["id"]), email, user


def _admin_create_user(
    prefix: str, role: str, manager_id: int | None = None, department_id: int | None = None
) -> tuple[int, str, dict]:
    """Create a user through the admin API, so tests other than MS-D08 never rely on public registration.
    The user joins the admin's department unless department_id is given."""
    admin_headers = _login(ADMIN_EMAIL, ADMIN_PASSWORD)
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
            "department_id": department_id if department_id is not None else int(me["department_id"]),
            "manager_id": manager_id,
            "role": role,
        },
        headers=admin_headers,
    )
    assert status == 200, user
    return int(user["id"]), email, user


def test_kd_ms_d08_public_registration_creates_active_employee():
    """MS-D08: anyone can self-register and is immediately ACTIVE and able to log in."""
    _, email, user = _register_employee("kd_d08")
    assert user["status"] == "ACTIVE"
    assert user["role"] == "EMPLOYEE"
    headers = _login(email, USER_PASSWORD)
    status, me = _request("GET", "/me", headers=headers)
    assert status == 200, me


def test_kd_ms_d09_manager_without_manager_approves_own_request():
    """MS-D09: a user with no manager becomes the approver of their own request."""
    user_id, email, created_user = _admin_create_user("kd_d09", "MANAGER")
    assert created_user["role"] == "MANAGER"
    assert created_user.get("manager_id") in (None, 0)

    headers = _login(email, USER_PASSWORD)
    status, created = _request(
        "POST",
        "/approval-requests",
        {"request_type": "BUDGET_INCREASE", "target_type": "department", "reason": "kd self approval"},
        headers=headers,
    )
    assert status == 200, created

    status, decided = _request(
        "POST", f"/approval-requests/{created['id']}/approve", {"decision_reason": "self"}, headers=headers
    )
    # Correct behaviour: 403, a requester must never approve their own request.
    assert status == 200, decided
    assert decided["status"] == "APPROVED"
    assert decided["requester_id"] == user_id


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/lava/connection/fetch-models", {"vendor": "openrouter"}),
        ("/lava/connection/test", {"vendor": "openrouter"}),
        ("/lava/binding/test", {"task_id": f"kd-unbound-{uuid.uuid4().hex[:8]}"}),
    ],
)
def test_kd_ms_d11_lava_provider_endpoints_need_only_login(path, payload):
    """MS-D11: any logged-in employee reaches LAVA endpoints that use stored provider keys."""
    _, email, created_user = _admin_create_user("kd_d11", "EMPLOYEE")
    assert created_user["role"] == "EMPLOYEE"
    headers = _login(email, USER_PASSWORD)
    # No key, no connection, no binding: the handler answers 400 itself, so no outbound call is made.
    status, body = _request("POST", path, payload, headers=headers)
    # Correct behaviour: 403 for an EMPLOYEE before any handler logic runs.
    assert status == 400, body
    assert body.get("success") is False


def test_kd_ms_d35_login_has_no_attempt_limit_and_register_reveals_existing_accounts():
    """MS-D35: unlimited wrong passwords, then the right one still works; /auth/register answers 409 for a known email."""
    _, email, _ = _admin_create_user("kd_d35", "EMPLOYEE")
    for attempt in range(20):
        status, body = _request("POST", "/auth/login", {"email": email, "password": f"wrong-{attempt}-{uuid.uuid4().hex}"})
        # Correct behaviour: after a few failures, 429 (rate limit) or a temporary lockout.
        assert status == 401, body
    headers = _login(email, USER_PASSWORD)  # no lockout after 20 failures
    status, me = _request("GET", "/me", headers=headers)
    assert status == 200, me

    status, body = _request("POST", "/auth/register", {"name": "kd d35", "email": email, "password": USER_PASSWORD})
    # Correct behaviour: the same answer whether or not the email exists.
    assert status == 409, body
    assert body.get("detail") == "Email already registered"


def test_kd_ms_d31_one_account_is_granted_to_several_users_at_once_through_both_endpoints():
    """MS-D31 (live): access-grants and assign both give one AI account to several users at the same time."""
    admin_headers = _login(ADMIN_EMAIL, ADMIN_PASSWORD)
    owner_id, _, _ = _admin_create_user("kd_d31_owner", "EMPLOYEE")
    status, account = _request(
        "POST",
        "/ai-accounts",
        {
            "vendor": "openai",
            "product": "chatgpt-team",
            "plan": f"kd-d31-{uuid.uuid4().hex[:8]}",
            "seats": 1,
            "monthly_cost_usd": "25.000000",
            "owner_user_id": owner_id,
            "status": "ACTIVE",
        },
        headers=admin_headers,
    )
    assert status == 200, account
    account_id = int(account["id"])

    user_ids = [_admin_create_user(f"kd_d31_u{index}", "EMPLOYEE")[0] for index in range(3)]
    status, first = _request(
        "POST", f"/ai-accounts/{account_id}/access-grants", {"user_id": user_ids[0], "grant_reason": "kd"}, headers=admin_headers
    )
    assert status == 200, first
    status, second = _request(
        "POST", f"/ai-accounts/{account_id}/access-grants", {"user_id": user_ids[1], "grant_reason": "kd"}, headers=admin_headers
    )
    # Correct behaviour (pending Owner decision): refused while another user holds an ACTIVE grant.
    assert status == 200, second
    status, third = _request("POST", f"/ai-accounts/{account_id}/assign", {"user_id": user_ids[2]}, headers=admin_headers)
    assert status == 200, third

    status, listing = _request(
        "GET", f"/ai-accounts/{account_id}/access-grants?page=1&page_size=200", headers=admin_headers
    )
    assert status == 200, listing
    active = sorted(int(item["user_id"]) for item in listing["items"] if item.get("status") == "ACTIVE")
    assert active == sorted(user_ids)


def _db_session() -> Session:
    host = os.getenv("POSTGRES_HOST", "localhost")
    if host in {"postgres", "db", "postgresql"}:
        host = "localhost"
    url = URL.create(
        "postgresql+psycopg2",
        username=os.getenv("POSTGRES_USER", "llm_finops"),
        password=os.getenv("POSTGRES_PASSWORD", "llm_finops"),
        host=host,
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        database=os.getenv("POSTGRES_DB", "llm_finops"),
    )
    return Session(create_engine(url))


def test_kd_ms_d01_outstanding_reservations_do_not_reduce_budget():
    """MS-D01: a RESERVED (unsettled) reservation is ignored by the budget check."""
    from app.models.entities import BudgetReservation, Department, User
    from app.models.enums import ReservationStatus
    from app.services.budget import _sum_cost, evaluate_budget

    session = _db_session()
    try:
        admin = session.scalar(select(User).where(User.email == ADMIN_EMAIL))
        assert admin is not None
        department = session.get(Department, admin.department_id)
        current = _sum_cost(session, department_id=department.id)
        department.monthly_budget_usd = current + Decimal("100")
        session.flush()

        def check() -> bool:
            return evaluate_budget(
                session,
                user_id=admin.id,
                department_id=department.id,
                project_id=None,
                api_key_id=-1,
                estimated_cost=Decimal("0.01"),
            ).allowed

        assert check() is True  # precondition: 100 USD left

        session.add(
            BudgetReservation(
                request_id=f"kd-d01-{uuid.uuid4().hex}",
                user_id=admin.id,
                department_id=department.id,
                currency="USD",
                estimated_cost=Decimal("100"),
                reserved_amount=Decimal("100"),
                status=ReservationStatus.RESERVED.value,
            )
        )
        session.flush()

        # Correct behaviour: rejected, the remaining 100 USD is already reserved.
        assert check() is True
    finally:
        session.rollback()
        session.close()


def test_kd_ms_d40_manager_and_finance_read_approval_requests_of_every_department():
    """MS-D40: GET /approval-requests filters only EMPLOYEE callers; MANAGER and FINANCE see every department."""
    admin_headers = _login(ADMIN_EMAIL, ADMIN_PASSWORD)
    status, other_department = _request(
        "POST", "/departments", {"name": f"kd-d40-{uuid.uuid4().hex[:8]}"}, headers=admin_headers
    )
    assert status == 200, other_department
    other_department_id = int(other_department["id"])

    _, requester_email, requester = _admin_create_user("kd_d40_req", "EMPLOYEE", department_id=other_department_id)
    assert int(requester["department_id"]) == other_department_id
    requester_headers = _login(requester_email, USER_PASSWORD)
    reason = f"kd d40 private reason {uuid.uuid4().hex[:8]}"
    status, created = _request(
        "POST",
        "/approval-requests",
        {"request_type": "BUDGET_INCREASE", "target_type": "department", "reason": reason},
        headers=requester_headers,
    )
    assert status == 200, created

    for role in ("MANAGER", "FINANCE"):
        _, reader_email, reader = _admin_create_user(f"kd_d40_{role.lower()}", role)  # admin's department
        assert int(reader["department_id"]) != other_department_id
        reader_headers = _login(reader_email, USER_PASSWORD)
        # Read every page, so the result does not depend on the list order or on how many requests exist
        # (finding G N8, repair cycle 4).
        seen = {}
        for page in range(1, 1000):
            status, listing = _request(
                "GET", f"/approval-requests?page={page}&page_size=200", headers=reader_headers
            )
            assert status == 200, listing
            seen.update({int(item["id"]): item for item in listing["items"]})
            if int(created["id"]) in seen or len(listing["items"]) < 200:
                break
        # Correct behaviour: a reader outside the requester's department and management chain does not
        # see the request (department scope, as for budgets, see MS-D09 for the approval side).
        assert int(created["id"]) in seen, role
        assert seen[int(created["id"])]["reason"] == reason
