# File Path: backend/tests/unit/test_role_canonical.py
# Timestamp: 2026-12-16T12:00:00+08:00
# Version: v0.1
# One definition of "who is privileged" (root-cause fix RC-A, 2026-12-16). Before it, the startup check compared
# users.role with "ADMIN" exactly while the permission check trimmed and upper-cased it, so "admin" and " ADMIN"
# had admin rights and were never checked. Needs no services; the migration's real-database behaviour is tested in
# tests/test_account_password_policy_live.py.

import importlib.util
import inspect
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.core import rbac
from app.core.rbac import REGISTERED_ROLE_CODES, UnregisteredRoleError, canonical_role_code, role_code_of
from app.models.entities import USERS_ROLE_CHECK_NAME, USERS_ROLE_CHECK_SQL, User
from app.models.enums import RoleCode
from app.schemas.user import UserCreate, UserUpdate

BACKEND_DIR = Path(__file__).resolve().parents[2]
MIGRATION = BACKEND_DIR / "alembic" / "versions" / "5b7e2c9d4a13_users_role_registered.py"


def _migration():
    spec = importlib.util.spec_from_file_location("migration_5b7e2c9d4a13", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _spellings(role: str) -> list[str]:
    return [role, role.lower(), f"  {role} ", f"\t{role.lower()}\n", role[0] + role[1:].lower(), role.swapcase()]


@pytest.mark.parametrize("role", sorted(REGISTERED_ROLE_CODES))
def test_every_spelling_of_a_registered_role_is_that_role(role):
    for spelling in _spellings(role):
        assert canonical_role_code(spelling) == role
        assert role_code_of(SimpleNamespace(role=spelling)) == role


@pytest.mark.parametrize("value", ["", None, "ROOT", "ADMINS", "ADM IN", "SUPERUSER", "ＡＤＭＩＮ", "ADMIN​"])
def test_unregistered_values_are_refused_and_have_no_role(value):
    with pytest.raises(UnregisteredRoleError):
        canonical_role_code(value)
    assert role_code_of(SimpleNamespace(role=value)) == ""


def test_registered_roles_are_the_role_enum():
    assert REGISTERED_ROLE_CODES == {role.value for role in RoleCode}
    assert set(rbac.ROLE_PERMISSION_CODE_MAP) == REGISTERED_ROLE_CODES


def test_api_schemas_store_the_canonical_role_and_refuse_others():
    base = {"employee_no": "E0001", "name": "Someone", "email": "someone@example.com", "password": "x" * 12,
            "department_id": 1}
    assert UserCreate(**base, role=" admin ").role == "ADMIN"
    assert UserUpdate(role="Security").role == "SECURITY"
    assert UserUpdate().role is None
    for bad in ("root", "", "ADMIN-ish"):
        with pytest.raises(ValidationError):
            UserCreate(**base, role=bad)
        with pytest.raises(ValidationError):
            UserUpdate(role=bad)


def test_the_model_stores_only_canonical_roles():
    user = User(role=" finance ")
    assert user.role == "FINANCE"
    user.role = "auditor"
    assert user.role == "AUDITOR"
    with pytest.raises(UnregisteredRoleError):
        user.role = "owner"


def test_model_check_constraint_matches_the_migration():
    migration = _migration()
    assert USERS_ROLE_CHECK_NAME == migration.CHECK_NAME
    assert set(migration.REGISTERED_ROLE_CODES) == REGISTERED_ROLE_CODES
    assert USERS_ROLE_CHECK_SQL == "role IN " + migration._role_list_sql()
    constraints = {constraint.name for constraint in User.__table__.constraints}
    assert USERS_ROLE_CHECK_NAME in constraints


def test_migration_rewrites_variants_and_fails_closed_on_unknown_values():
    migration = _migration()
    rows = [(1, "ADMIN"), (2, "admin"), (3, " ADMIN"), (4, "Security\t"), (5, "EMPLOYEE")]
    changes, unregistered = migration.plan_role_changes(rows)
    assert changes == [(2, "admin", "ADMIN"), (3, " ADMIN", "ADMIN"), (4, "Security\t", "SECURITY")]
    assert unregistered == []
    changes, unregistered = migration.plan_role_changes(rows + [(9, "root"), (7, ""), (8, None)])
    assert unregistered == [7, 8, 9]
    # The migration's frozen rule is the application's rule.
    for value in ("admin", " Admin ", "root", "", None, "AUDITOR\n"):
        assert migration.canonical_role(value) == (rbac.normalize_role_code(value) if rbac.normalize_role_code(value)
                                                   in REGISTERED_ROLE_CODES else None)


def test_migration_upgrade_raises_before_changing_anything(monkeypatch):
    migration = _migration()
    executed = []

    class FakeConnection:
        def execute(self, statement, params=None):
            executed.append(str(statement))
            return SimpleNamespace(fetchall=lambda: [(1, "admin"), (2, "owner"), (3, "boss")])

    fake_op = SimpleNamespace(
        get_bind=lambda: FakeConnection(),
        get_context=lambda: SimpleNamespace(as_sql=False),
        create_check_constraint=lambda *args: executed.append("CHECK"),
    )
    monkeypatch.setattr(migration, "op", fake_op)
    with pytest.raises(migration.UnregisteredRoleValuesError) as excinfo:
        migration.upgrade()
    assert "2, 3" in str(excinfo.value) and "Nothing was changed" in str(excinfo.value)
    assert executed == ["SELECT id, role FROM users ORDER BY id"]  # no UPDATE, no constraint


def test_every_role_decision_reads_the_role_through_the_canonical_function():
    """No module compares the stored role text directly any more (the RC-A pattern)."""
    import re

    offenders = []
    for path in (BACKEND_DIR / "app").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), start=1):
            if re.search(r"\b(current_user|actor|reviewer|user|admin|account)\.role\s*(==|!=|not in|in)\b", line):
                offenders.append(f"{path.relative_to(BACKEND_DIR)}:{number}: {line.strip()}")
            if re.search(r"User\.role\s*==", line):
                offenders.append(f"{path.relative_to(BACKEND_DIR)}:{number}: {line.strip()}")
    assert offenders == []


def test_require_roles_and_scope_use_the_canonical_role():
    from app.api import deps
    from app.services import scope_filter

    assert "role_code_of" in inspect.getsource(deps._load_role_permission_codes)
    context = scope_filter.get_scope_context(SimpleNamespace(id=1, role=" admin ", department_id=3))
    assert context.role == "ADMIN"
    context = scope_filter.get_scope_context(SimpleNamespace(id=1, role="root", department_id=3))
    assert context.role == ""
