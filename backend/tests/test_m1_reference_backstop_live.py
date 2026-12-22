# File Path: backend/tests/test_m1_reference_backstop_live.py
# Timestamp: 2026-12-22T23:00:00+08:00
# Version: v0.1
# M1 audit Z-4 (mutant Z05): the MS-D142 backstop (app/core/reference_errors.py, registered in app/main.py) with a
# real PostgreSQL composite tenant foreign key violation. Every body id the routers know is checked before the write
# (app/services/reference_check.py), so no endpoint reaches the backstop today and removing its registration passed
# every test. Here a route added to the real application for this test writes a project with an unknown department
# without checking it, as a future endpoint that forgets require_reference would: the answer must be the fixed 400,
# not a 500 with a traceback, and nothing is written.

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.reference_errors import INVALID_REFERENCE
from tests import m1_tenant_fixtures as fx

pytestmark = pytest.mark.live

UNKNOWN_ID = 2_000_000_000


def test_a_real_tenant_foreign_key_violation_through_the_application_is_400():
    from app.main import app

    engine = create_engine(fx.superuser_url(os.getenv("POSTGRES_DB", "llm_finops")))
    code = f"Z4{uuid.uuid4().hex[:10]}".upper()
    path = "/__m1_z4_unchecked_project_write"

    def unchecked_write() -> dict:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :tenant, true)"), {"tenant": fx.DEFAULT_TENANT_ID})
            owner = conn.execute(text("SELECT min(id) FROM users WHERE tenant_id = :tenant"),
                                 {"tenant": fx.DEFAULT_TENANT_ID}).scalar_one()
            conn.execute(
                text("INSERT INTO projects (code, name, department_id, owner_user_id, status) "
                     "VALUES (:code, 'z4', :department, :owner, 'ACTIVE')"),
                {"code": code, "department": UNKNOWN_ID, "owner": owner},
            )
        return {"written": True}

    app.add_api_route(path, unchecked_write, methods=["POST"], include_in_schema=False)
    try:
        response = TestClient(app, raise_server_exceptions=False).post(path)
    finally:
        app.router.routes[:] = [route for route in app.router.routes if getattr(route, "path", None) != path]
        engine.dispose()
    assert (response.status_code, response.json()) == (400, INVALID_REFERENCE)
    with fx.connect(os.getenv("POSTGRES_DB", "llm_finops")).cursor() as cur:
        cur.execute("SELECT count(*) FROM projects WHERE code = %s", (code,))
        assert cur.fetchone()[0] == 0
