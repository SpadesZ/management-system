# File Path: backend/tests/unit/test_credentials_and_roles_round2.py
# Timestamp: 2026-12-16T20:00:00+08:00
# Version: v0.1
# Round 2 of the S1 root-cause fix (M0 audit round 7), parts that need no services: tokens bound to APP_ENV and the
# account's credential_version (M-N2, M-N3, N7-5), the JWT lifetime bound (M-N7), canonical grants only (M-N4),
# ASCII-only role normalisation online, offline and at startup (M-N5, N7-8), the startup probe of every public
# example password (N7-3), and the migration refusal turned into exit code 1 (N7-4). The real-database behaviour
# is tested in tests/test_credential_lifecycle_live.py.

import importlib.util
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from jose import jwt

from app.api import deps
from app.core import rbac
from app.core.config import MAX_JWT_EXPIRE_MINUTES, Settings, find_insecure_settings
from app.core.password_policy import PUBLIC_EXAMPLE_PASSWORDS
from app.core.rbac import REGISTERED_ROLE_CODES, UnregisteredRoleError, canonical_role_code, role_code_of
from app.core.security import SecurityManager, security_manager
from app.db import init_db, seed

BACKEND_DIR = Path(__file__).resolve().parents[2]
VERSIONS = BACKEND_DIR / "alembic" / "versions"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _manager_for(app_env: str) -> SecurityManager:
    manager = SecurityManager.__new__(SecurityManager)
    manager.settings = Settings(app_env=app_env, jwt_secret_key="k" * 8 + secrets.token_urlsafe(40))
    manager.master_cipher = None
    return manager


# --- tokens -------------------------------------------------------------------------------------------------------
def test_a_token_carries_the_environment_and_the_credential_version():
    manager = _manager_for("production")
    payload = manager.decode_access_token(manager.create_access_token("7", manager.bound_token_claims(3)))
    assert payload["env"] == "production" and payload["cv"] == 3
    assert manager.token_binding_problem(payload, 3) is None


def test_m_n2_a_development_token_is_refused_in_production():
    development, production = _manager_for("development"), _manager_for("production")
    production.settings = Settings(app_env="production", jwt_secret_key=development.settings.jwt_secret_key)
    token = development.create_access_token("1", development.bound_token_claims(1))
    payload = production.decode_access_token(token)  # same secret: the signature is valid
    assert production.token_binding_problem(payload, 1) == "environment_mismatch"


def test_m_n3_a_token_is_refused_once_the_credential_version_moved():
    manager = _manager_for("production")
    payload = manager.decode_access_token(manager.create_access_token("1", manager.bound_token_claims(1)))
    assert manager.token_binding_problem(payload, 2) == "credential_version_mismatch"
    assert manager.token_binding_problem(payload, None) == "credential_version_mismatch"


def test_n7_5_a_token_of_an_earlier_release_is_refused():
    manager = _manager_for("production")
    old = jwt.encode(
        {"sub": "1", "exp": datetime.now(UTC) + timedelta(hours=1), "role": "ADMIN", "department_id": 1},
        manager.settings.jwt_secret_key,
        algorithm="HS256",
    )
    assert manager.token_binding_problem(manager.decode_access_token(old), 1) == "environment_claim_missing"
    without_version = jwt.encode(
        {"sub": "1", "exp": datetime.now(UTC) + timedelta(hours=1), "env": "production", "cv": True},
        manager.settings.jwt_secret_key,
        algorithm="HS256",
    )
    assert manager.token_binding_problem(manager.decode_access_token(without_version), 1) == (
        "credential_version_claim_missing"
    )


def test_get_current_user_refuses_a_token_bound_to_another_credential_version():
    token = security_manager.create_access_token("5", security_manager.bound_token_claims(1))
    user = SimpleNamespace(id=5, status="ACTIVE", credential_version=2)
    db = SimpleNamespace(get=lambda _model, _id: user)
    with pytest.raises(deps.HTTPException) as refused:
        deps.get_current_user(db, token)
    assert refused.value.status_code == 401
    user.credential_version = 1
    assert deps.get_current_user(db, token) is user


@pytest.mark.parametrize(("minutes", "accepted"), [(0, False), (-1, False), (1441, False), (5256000, False),
                                                   (1, True), (480, True), (MAX_JWT_EXPIRE_MINUTES, True)])
def test_m_n7_production_bounds_the_token_lifetime(minutes, accepted):
    settings = Settings(
        app_env="production",
        debug=False,
        jwt_secret_key=secrets.token_urlsafe(48),
        master_encryption_key=Fernet.generate_key().decode(),
        default_admin_password="Hq7#vR2!mZp9@Lx-Kd",
        database_url="postgresql+psycopg2://llm_finops:S3cure-db-pass-Qv7Lr4x@db:5432/llm_finops",
        cors_allowed_origins="https://finops.example.com",
        jwt_expire_minutes=minutes,
    )
    problems = [problem for problem in find_insecure_settings(settings) if "JWT_EXPIRE_MINUTES" in problem]
    assert (problems == []) is accepted


def test_the_model_declares_the_credential_version_column():
    from app.models.entities import User

    column = User.__table__.c.credential_version
    assert column.nullable is False and column.server_default is not None and column.server_onupdate is not None


# --- M-N4: canonical grants only ----------------------------------------------------------------------------------
def test_m_n4_a_stored_grant_outside_the_canonical_map_gives_nothing():
    stored = ["role.employee", "role.admin"]  # EMPLOYEE -> role.admin written with SQL
    db = SimpleNamespace(scalars=lambda _stmt: SimpleNamespace(all=lambda: stored))
    assert deps._load_role_permission_codes(db, "EMPLOYEE") == {"role.employee"}
    stored[:] = []  # a revoked grant is still revoked
    assert deps._load_role_permission_codes(db, "EMPLOYEE") == set()


def test_m_n4_drift_is_refused_in_production_and_only_logged_in_development(monkeypatch):
    extra = {("EMPLOYEE", "role.admin")}
    monkeypatch.setattr(seed, "_stored_grants", lambda _db: seed._canonical_grants() | extra)
    audits = []
    monkeypatch.setattr(seed, "write_audit_log", lambda _db, **kw: audits.append(kw))
    db = SimpleNamespace(commit=lambda: None)
    with pytest.raises(seed.RolePermissionDriftError) as refused:
        seed.verify_role_permissions(db, Settings(app_env="production"))
    assert refused.value.extra == [("EMPLOYEE", "role.admin")]
    assert "not allowed: EMPLOYEE -> role.admin" in str(refused.value)
    assert [row["action"] for row in audits] == ["STARTUP_REFUSED_ROLE_PERMISSION_DRIFT"]
    assert isinstance(refused.value, seed.AccountSafetyError)  # API and worker exit 1 with the message
    seed.verify_role_permissions(db, Settings(app_env="development"))  # no exception


# --- M-N5, N7-8: ASCII-only roles everywhere -----------------------------------------------------------------------
UNICODE_LOOKALIKES = ["admın", "ADMİN", "ſecurity", "ﬁnance", "ＡDMIN", "ADMIN​", "\x1cADMIN", " ADMIN",
                      "ADMIN　", "auditor "]


@pytest.mark.parametrize("value", UNICODE_LOOKALIKES)
def test_unicode_lookalikes_are_not_registered_roles(value):
    with pytest.raises(UnregisteredRoleError):
        canonical_role_code(value)
    assert role_code_of(SimpleNamespace(role=value)) == ""


@pytest.mark.parametrize("role", sorted(REGISTERED_ROLE_CODES))
def test_ascii_spellings_are_still_the_role(role):
    for spelling in (role, role.lower(), f" \t{role.lower()}\r\n", f"\x0b{role}\x0c"):
        assert canonical_role_code(spelling) == role


def test_the_new_migration_and_the_guard_use_the_same_ascii_rule_as_the_application():
    migration = _load(VERSIONS / "6f1d3b8a2c57_users_role_check_everywhere.py", "migration_6f1d3b8a2c57")
    for value in UNICODE_LOOKALIKES + ["admin", " SECURITY ", "\tfinance\n", "Manager", "ROOT", ""]:
        expected = rbac.normalize_role_code(value)
        assert migration.canonical_role(value) == (expected if expected in REGISTERED_ROLE_CODES else None), value
    env_source = (BACKEND_DIR / "alembic" / "env.py").read_text(encoding="utf-8")
    assert migration.CANONICAL_ROLE_SQL in migration.upgrade_sql()
    assert "translate(btrim(role, {_ASCII_SPACE_SQL})" in env_source and migration.ASCII_SPACE_SQL in env_source
    assert env_source.count("context.execute(ROLE_PRECHECK_SQL)") == 3  # offline, online, online with a connection


def test_the_startup_seed_normalises_with_the_ascii_rule_and_adds_the_constraint(monkeypatch):
    users = [SimpleNamespace(id=1, role=" admin "), SimpleNamespace(id=2, role="ADMIN")]
    calls = []
    db = SimpleNamespace(
        scalars=lambda _stmt: SimpleNamespace(all=lambda: users),
        flush=lambda: calls.append("flush"),
        commit=lambda: calls.append("commit"),
        rollback=lambda: calls.append("rollback"),
    )
    monkeypatch.setattr(seed, "write_audit_log", lambda _db, **kw: calls.append(kw["action"]))
    monkeypatch.setattr(seed, "_ensure_role_check_constraint", lambda _db: calls.append("constraint"))
    seed.normalize_account_roles(db)
    assert users[0].role == "ADMIN"
    assert calls == ["USER_ROLE_NORMALIZED", "flush", "constraint", "commit"]

    users[:] = [SimpleNamespace(id=3, role="admın"), SimpleNamespace(id=4, role="ſecurity")]
    calls.clear()
    with pytest.raises(seed.UnregisteredAccountRoleError) as refused:
        seed.normalize_account_roles(db)
    assert refused.value.user_ids == [3, 4]
    assert calls == ["rollback"]


# --- N7-3: every public example password is probed -----------------------------------------------------------------
def test_n7_3_the_startup_probe_finds_every_public_example_password():
    from passlib.hash import bcrypt

    assert PUBLIC_EXAMPLE_PASSWORDS == ("ChangeThisPassword!", "llm_finops", "Passw0rd!")
    for example in PUBLIC_EXAMPLE_PASSWORDS:
        assert seed._public_example_password_of(bcrypt.using(rounds=4).hash(example)) == example
    assert seed._public_example_password_of(bcrypt.using(rounds=4).hash("Hq7#vR2!mZp9@Lx-Kd")) is None


# --- N7-4: a migration refusal is a clean exit 1 ----------------------------------------------------------------------
def test_n7_4_migration_refusals_are_recognised():
    class UnregisteredRoleValuesError(RuntimeError):
        pass

    assert init_db._migration_refusal(UnregisteredRoleValuesError("users.role must be ...")) == "users.role must be ..."

    from sqlalchemy.exc import InternalError

    orig = SimpleNamespace(pgcode="P0001", diag=SimpleNamespace(message_primary="Refusing to migrate: ids 7"))
    assert init_db._migration_refusal(InternalError("stmt", {}, orig)) == "Refusing to migrate: ids 7"
    other = SimpleNamespace(pgcode="42P01", diag=SimpleNamespace(message_primary="relation does not exist"))
    assert init_db._migration_refusal(InternalError("stmt", {}, other)) is None
    assert init_db._migration_refusal(ValueError("other")) is None
    assert issubclass(init_db.MigrationRefusedError, seed.AccountSafetyError)


def test_alembic_logging_keeps_the_application_loggers():
    assert "disable_existing_loggers=False" in (BACKEND_DIR / "alembic" / "env.py").read_text(encoding="utf-8")
