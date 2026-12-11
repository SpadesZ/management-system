# File Path: backend/tests/known_defects/test_kd_live.py
# Timestamp: 2026-12-11T00:00:00+08:00
# Version: v0.2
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


def _admin_create_user(prefix: str, role: str, manager_id: int | None = None) -> tuple[int, str, dict]:
    """Create a user through the admin API, so tests other than MS-D08 never rely on public registration."""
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
            "department_id": int(me["department_id"]),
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
