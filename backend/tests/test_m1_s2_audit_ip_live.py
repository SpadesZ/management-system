# File Path: backend/tests/test_m1_s2_audit_ip_live.py
# Timestamp: 2026-12-20T16:00:00+08:00
# Version: v0.1
# M1 slice S2 (docs/M1_Plan.md section 3; MS-D19): an audit record written while the running API handles a request
# carries the client address the ASGI server reports. Until S2 every audit record had ip_address NULL.
# Needs the running stack, like the other tests/test_*_live.py files.

import ipaddress
import json
import os
import time
import urllib.error
import urllib.request
import uuid

import psycopg2
import pytest

BASE_URL = os.getenv("BASE_URL", "http://localhost:18001").rstrip("/")
ADMIN_EMAIL = os.getenv("DEFAULT_ADMIN_EMAIL", "admin@example.com")
ADMIN_PASSWORD = os.getenv("DEFAULT_ADMIN_PASSWORD", "ChangeThisPassword!")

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
        return exc.code, json.loads(raw) if raw else {}


def _connect():
    host = os.getenv("POSTGRES_HOST", "localhost")
    if host in {"postgres", "db", "postgresql"}:
        host = "localhost"
    return psycopg2.connect(
        host=host,
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "llm_finops"),
        user=os.getenv("POSTGRES_USER", "llm_finops"),
        password=os.getenv("POSTGRES_PASSWORD", "llm_finops"),
    )


def _audit_addresses(action: str, resource_id: str) -> list:
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT ip_address FROM audit_logs WHERE action = %s AND resource_id = %s ORDER BY id",
                (action, resource_id),
            )
            return [row[0] for row in cur.fetchall()]
    finally:
        conn.close()


def test_an_audit_record_written_by_the_api_carries_the_client_address():
    status, login = _request("POST", "/auth/login", {"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert status == 200, login
    headers = {"Authorization": f"Bearer {login['access_token']}"}

    name = f"ms-d19-{int(time.time() * 1000)}-{uuid.uuid4().hex[:6]}"
    status, department = _request("POST", "/departments", {"name": name, "parent_id": None}, headers=headers)
    assert status == 200, department

    addresses = _audit_addresses("DEPARTMENT_CREATE", str(department["id"]))
    assert len(addresses) == 1, addresses
    address = addresses[0]
    # The peer address of this test's connection: 127.0.0.1 for a native run, the Docker bridge gateway for the
    # compose stack. Either way a real, normalised IP address, never NULL (MS-D19 before S2).
    assert address is not None
    assert str(ipaddress.ip_address(address)) == address
