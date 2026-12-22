# File Path: backend/tests/unit/test_m1_reference_errors.py
# Timestamp: 2026-12-22T12:00:00+08:00
# Version: v0.1
# MS-D142 backstop (app/core/reference_errors.py): a composite tenant foreign key violation that reaches the API is a
# 400 with one fixed body (the same for a missing id and another tenant's id); every other integrity error stays 500.
# The live tests (tests/test_m1_assistant_scope_live.py) cover the per-router checks against PostgreSQL.

from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg2 import errors as pg_errors
from sqlalchemy.exc import IntegrityError

from app.core.reference_errors import INVALID_REFERENCE, register_reference_error_handler, tenant_foreign_key_constraint


class _Diag:
    def __init__(self, name: str) -> None:
        self.constraint_name = name


def _violation(base: type, constraint: str):
    class Violation(base):
        @property
        def diag(self):
            return _Diag(constraint)

    return Violation("violation")


def _app(orig) -> FastAPI:
    app = FastAPI()
    register_reference_error_handler(app)

    @app.post("/write")
    def write() -> dict:
        raise IntegrityError("INSERT ...", {}, orig)

    return app


def test_only_tenant_foreign_keys_are_recognised():
    assert tenant_foreign_key_constraint(IntegrityError("x", {}, _violation(pg_errors.ForeignKeyViolation,
                                                                            "projects_owner_user_id_fkey_tenant"))) \
        == "projects_owner_user_id_fkey_tenant"
    # A plain foreign key, a unique violation and a check violation are not this backstop's case.
    assert tenant_foreign_key_constraint(IntegrityError("x", {}, _violation(pg_errors.ForeignKeyViolation,
                                                                            "assistant_messages_conversation_id_fkey"))) is None
    assert tenant_foreign_key_constraint(IntegrityError("x", {}, _violation(pg_errors.UniqueViolation,
                                                                            "x_fkey_tenant"))) is None
    assert tenant_foreign_key_constraint(IntegrityError("x", {}, _violation(pg_errors.CheckViolation,
                                                                            "x_fkey_tenant"))) is None


def test_a_tenant_foreign_key_violation_is_400_with_a_fixed_body():
    client = TestClient(_app(_violation(pg_errors.ForeignKeyViolation, "work_outputs_project_id_fkey_tenant")),
                        raise_server_exceptions=False)
    response = client.post("/write")
    assert response.status_code == 400
    assert response.json() == INVALID_REFERENCE == {"detail": "Invalid reference"}


def test_other_integrity_errors_keep_their_500():
    for orig in (_violation(pg_errors.UniqueViolation, "uq_provider_model_code"),
                 _violation(pg_errors.ForeignKeyViolation, "assistant_messages_conversation_id_fkey")):
        client = TestClient(_app(orig), raise_server_exceptions=False)
        assert client.post("/write").status_code == 500


# --- audit Z-4 (mutant Z05): the backstop is registered on the application itself ---------------------------------
def test_the_application_registers_the_backstop():
    """Mutant Z05 (register_reference_error_handler(app) removed from app/main.py) passed every test: each body id
    the routers know is checked before the write, so the backstop never ran. A route of the real application that
    lets a tenant foreign key violation through must still answer the fixed 400, and other integrity errors 500."""
    from app.main import app

    path = "/__m1_z4_unchecked_write"
    raised = {"orig": None}

    def unchecked_write() -> dict:
        raise IntegrityError("INSERT ...", {}, raised["orig"])

    app.add_api_route(path, unchecked_write, methods=["POST"], include_in_schema=False)
    try:
        client = TestClient(app, raise_server_exceptions=False)
        raised["orig"] = _violation(pg_errors.ForeignKeyViolation, "projects_department_id_fkey_tenant")
        response = client.post(path)
        assert (response.status_code, response.json()) == (400, INVALID_REFERENCE)
        raised["orig"] = _violation(pg_errors.UniqueViolation, "uq_provider_model_code")
        assert client.post(path).status_code == 500
    finally:
        app.router.routes[:] = [route for route in app.router.routes if getattr(route, "path", None) != path]
