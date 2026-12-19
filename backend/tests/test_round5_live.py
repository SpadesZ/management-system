# File Path: backend/tests/test_round5_live.py
# Timestamp: 2026-12-19T23:30:00+08:00
# Version: v0.2 (round 7: values drawn again until the other rules accept them; assertions unchanged)
# Round 5 of the S1 root-cause fix: the Owner decision of 2026-12-18, "administrator passwords have at least 16
# characters", on a real PostgreSQL in production mode. Each test makes its own database and login role and runs the
# real API with uvicorn. Every path where an ADMIN credential takes effect:
#   1. DEFAULT_ADMIN_PASSWORD at a production start (exit 1, no traceback, the value never printed).
#   2. POST /users with role ADMIN (and every spelling of it); other roles keep the earlier rules.
#   3. PATCH /users/{id} changing the role to ADMIN: refused unless the password is known to meet the rule.
#   4. Password change of an ADMIN through the API and through python -m app.cli reset-password.
#   5. Production login of an existing ADMIN with a shorter password: 403 AUTH_PASSWORD_CHANGE_REQUIRED, audited,
#      no token; the start lists such accounts.
#   6. Every authenticated request of an ADMIN whose stored password is not known to meet the rule: 401, also with a
#      token issued before the rule (the upgrade path).

import secrets
import string
import uuid

import pytest

from app.core.config import password_policy_issue

from tests.test_account_password_policy_live import (
    SEED_ADMIN_EMAIL,
    _FAST_BCRYPT,
    _admin_token,
    _audit_rows,
    _connect,
    _error_code,
    _free_port,
    _login,
    _production_env,
    _refused_start,
    _request,
    _run,
    _scratch_database,
    _start_api,
    _start_production,
    _stop,
    _strong_password,
    _wait_until_healthy,
)
from tests.test_round3_live import _stop_with_output

pytestmark = pytest.mark.live

RULE_WARNING = "not known to meet the administrator rule"


_ALPHABET = string.ascii_letters + string.digits + "!#%&*+-.:;=?@^_~"


def _length(n: int) -> str:
    """A random value of exactly n characters that every rule except the administrator length accepts (checked here
    with the same policy the API runs; random, never a real password)."""
    while True:
        value = "".join(secrets.choice(_ALPHABET) for _ in range(n))
        if password_policy_issue(value, role="EMPLOYEE") is None:
            return value


def _short() -> str:
    value = _length(15)
    assert len(value) == 15
    return value


def _attestation(dbname: str, email: str):
    with _connect(dbname).cursor() as cur:
        cur.execute("SELECT admin_rule_attestation FROM users WHERE email = %s", (email,))
        return cur.fetchone()[0]


def _role_and_version(dbname: str, email: str):
    with _connect(dbname).cursor() as cur:
        cur.execute("SELECT role, credential_version FROM users WHERE email = %s", (email,))
        return cur.fetchone()


def _create(port: int, token: str, *, email: str, password: str, role: str):
    body = {
        "employee_no": f"R5-{uuid.uuid4().hex[:10]}", "name": "Round Five", "email": email, "password": password,
        "role": role, "department_id": 1,
    }
    return _request(port, "POST", "/users", token=token, body=body)


def _user_id(dbname: str, email: str) -> int:
    with _connect(dbname).cursor() as cur:
        cur.execute("SELECT id FROM users WHERE email = %s", (email,))
        return cur.fetchone()[0]


def _insert_production_admin(dbname: str, email: str, password: str) -> int:
    """An ADMIN as an upgrade from the previous release leaves it: password set in production (provenance recorded),
    no attestation (the column is new)."""
    with _connect(dbname).cursor() as cur:
        cur.execute(
            "INSERT INTO users (employee_no, name, email, password_hash, department_id, role, status, credential_env, "
            "credential_policy_version) SELECT %s, 'Old Admin', %s, %s, min(id), 'ADMIN', 'ACTIVE', 'production', 4 "
            "FROM departments "
            "RETURNING id",
            (f"R5-{uuid.uuid4().hex[:10]}", email, _FAST_BCRYPT.hash(password)),
        )
        return cur.fetchone()[0]


def _token_issued_before_the_rule(env: dict, user_id: int) -> str:
    """A token signed with the production key and bound to the account's current credential_version, as the
    previous release issued it at login (it had no administrator rule)."""
    code = (
        "from app.core.security import security_manager as m\n"
        "from app.db.session import SessionLocal\n"
        "from app.models.entities import User\n"
        f"u = SessionLocal().get(User, {user_id})\n"
        "print(m.create_access_token(subject=str(u.id), additional_claims={'role': u.role, 'department_id': "
        "u.department_id, **m.bound_token_claims(u.credential_version)}))\n"
    )
    done = _run(["-c", code], env)
    assert done.returncode == 0, done.stderr[-2000:]
    return done.stdout.strip().splitlines()[-1]


# --- 1. DEFAULT_ADMIN_PASSWORD --------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "kind",
    ["ascii_15", "multibyte_15", "zero_width_padded_to_16", "combining_marks_padded_to_16", "ligature_nfkc_16"],
)
def test_default_admin_password_below_sixteen_characters_stops_the_production_start(kind):
    # Round 7: base[:11] or base[:13] of a random value can lose a character class, so the value is drawn again until
    # every other rule accepts it (as round 6 did for its own live values); the assertions below are unchanged.
    for _ in range(500):
        base = _short()
        value = {
            "ascii_15": base,
            "multibyte_15": base[:11] + "丐丑丒专",
            "zero_width_padded_to_16": base + "\u200b",
            "combining_marks_padded_to_16": base + "\u0332",
            "ligature_nfkc_16": base[:13] + "\ufb03",
        }[kind]
        if password_policy_issue(value, role="EMPLOYEE") is None:
            break
    # Every rule except the administrator length accepts the value, so the refusal shows the Owner rule.
    assert password_policy_issue(value, role="EMPLOYEE") is None, kind
    assert password_policy_issue(value, role="ADMIN") == "admin_min_length", kind
    with _scratch_database() as (dbname, db_password, url):
        code, output = _refused_start(_production_env(url, db_password, value))
        assert code == 1, output[-3000:]
        assert "Traceback" not in output, output[-3000:]
        assert "DEFAULT_ADMIN_PASSWORD is an administrator password and must be at least 16 characters" in output
        assert value not in output and base not in output
        with _connect(dbname).cursor() as cur:
            cur.execute("SELECT to_regclass('users') IS NOT NULL")
            if cur.fetchone()[0]:
                cur.execute("SELECT count(*) FROM users")
                assert cur.fetchone()[0] == 0


def test_default_admin_password_of_sixteen_characters_starts_and_is_recorded():
    value = _length(16)
    with _scratch_database() as (dbname, db_password, url):
        api, port = _start_production(_production_env(url, db_password, value))
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, value)
            assert _request(port, "GET", "/me", token=token)[0] == 200
            assert _attestation(dbname, SEED_ADMIN_EMAIL) is not None
        finally:
            output = _stop_with_output(api)
        assert RULE_WARNING not in output


# --- 2. create ------------------------------------------------------------------------------------------------------
def test_creating_an_admin_needs_sixteen_characters_and_other_roles_keep_their_rules():
    admin_password = _strong_password()
    with _scratch_database() as (dbname, db_password, url):
        api, port = _start_production(_production_env(url, db_password, admin_password))
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            for role in ("ADMIN", "admin", " Admin "):
                email = f"short.{uuid.uuid4().hex[:6]}@example.com"
                code, body = _create(port, token, email=email, password=_short(), role=role)
                assert code == 422 and body["detail"]["reason"] == "admin_min_length", (role, body)
                with _connect(dbname).cursor() as cur:
                    cur.execute("SELECT count(*) FROM users WHERE email = %s", (email,))
                    assert cur.fetchone()[0] == 0
            # 16 characters: created, recorded, can sign in and act.
            good = _length(16)
            code, body = _create(port, token, email="new.admin@example.com", password=good, role="ADMIN")
            assert code == 200, body
            assert _attestation(dbname, "new.admin@example.com") is not None
            new_token = _admin_token(port, "new.admin@example.com", good)
            assert _request(port, "GET", "/users", token=new_token)[0] == 200
            # Weak but long: still refused by the other rules.
            code, body = _create(port, token, email="weak.admin@example.com", password="Password1234567890!",
                                 role="ADMIN")
            assert code == 422 and body["detail"]["reason"] not in (None, "admin_min_length"), body
            # Other roles: 15 characters still accepted (no extra rule), registration too (EMPLOYEE).
            fifteen = _short()
            code, body = _create(port, token, email="employee15@example.com", password=fifteen, role="EMPLOYEE")
            assert code == 200, body
            assert _attestation(dbname, "employee15@example.com") is None
            assert _admin_token(port, "employee15@example.com", fifteen)
            code, body = _request(port, "POST", "/auth/register", body={
                "email": "reg15@example.com", "name": "Reg Fifteen", "password": _short()})
            assert code == 200, body
            assert _attestation(dbname, "reg15@example.com") is None
            # A registered password of 16 characters or more is recorded, so a later promotion keeps it.
            code, body = _request(port, "POST", "/auth/register", body={
                "email": "reg16@example.com", "name": "Reg Sixteen", "password": _length(16)})
            assert code == 200, body
            assert _attestation(dbname, "reg16@example.com") is not None
        finally:
            _stop(api)


# --- 3. role change -------------------------------------------------------------------------------------------------
def test_a_role_change_to_admin_needs_a_password_known_to_meet_the_rule():
    admin_password = _strong_password()
    with _scratch_database() as (dbname, db_password, url):
        api, port = _start_production(_production_env(url, db_password, admin_password))
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            fifteen = _short()
            assert _create(port, token, email="emp.short@example.com", password=fifteen, role="EMPLOYEE")[0] == 200
            target = _user_id(dbname, "emp.short@example.com")
            before = _role_and_version(dbname, "emp.short@example.com")
            # No new password, the stored one is not known to meet the rule: refused, nothing changed.
            for role in ("ADMIN", "admin"):
                code, body = _request(port, "PATCH", f"/users/{target}", token=token, body={"role": role})
                assert code == 422 and body["detail"]["reason"] == "admin_rule_not_verified", body
                assert _role_and_version(dbname, "emp.short@example.com") == before
            # A new password of 15 characters with the change: refused for the ADMIN role, nothing changed.
            code, body = _request(port, "PATCH", f"/users/{target}", token=token,
                                  body={"role": "ADMIN", "password": _short()})
            assert code == 422 and body["detail"]["reason"] == "admin_min_length", body
            assert _role_and_version(dbname, "emp.short@example.com") == before
            assert _admin_token(port, "emp.short@example.com", fifteen)  # old password unchanged
            # A new password of 16 characters with the change: accepted.
            sixteen = _length(16)
            code, body = _request(port, "PATCH", f"/users/{target}", token=token,
                                  body={"role": "ADMIN", "password": sixteen})
            assert code == 200 and body["role"] == "ADMIN", body
            promoted = _admin_token(port, "emp.short@example.com", sixteen)
            assert _request(port, "GET", "/users", token=promoted)[0] == 200

            # An employee whose password was checked in plain text and meets the rule is promoted without a reset.
            long_password = _length(20)
            assert _create(port, token, email="emp.long@example.com", password=long_password,
                           role="EMPLOYEE")[0] == 200
            assert _attestation(dbname, "emp.long@example.com") is not None
            other = _user_id(dbname, "emp.long@example.com")
            code, body = _request(port, "PATCH", f"/users/{other}", token=token, body={"role": "ADMIN"})
            assert code == 200 and body["role"] == "ADMIN", body
            assert _request(port, "GET", "/users", token=_admin_token(port, "emp.long@example.com",
                                                                     long_password))[0] == 200
        finally:
            _stop(api)


# --- 4. password change: API and CLI ---------------------------------------------------------------------------------
def test_an_admin_password_change_needs_sixteen_characters_in_the_api_and_the_cli():
    admin_password = _strong_password()
    with _scratch_database() as (dbname, db_password, url):
        env = _production_env(url, db_password, admin_password)
        api, port = _start_production(env)
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            first = _length(18)
            assert _create(port, token, email="ops.admin@example.com", password=first, role="ADMIN")[0] == 200
            target = _user_id(dbname, "ops.admin@example.com")
            short = _short()
            code, body = _request(port, "PATCH", f"/users/{target}", token=token, body={"password": short})
            assert code == 422 and body["detail"]["reason"] == "admin_min_length", body
            assert _admin_token(port, "ops.admin@example.com", first)
            second = _length(16)
            assert _request(port, "PATCH", f"/users/{target}", token=token, body={"password": second})[0] == 200
            assert _attestation(dbname, "ops.admin@example.com") is not None
            assert _request(port, "GET", "/me", token=_admin_token(port, "ops.admin@example.com", second))[0] == 200

            # CLI, production settings.
            done = _run(["-m", "app.cli", "reset-password", "--email", "ops.admin@example.com"], env,
                        stdin=short + "\n")
            assert done.returncode == 1 and "admin_min_length" in done.stderr, done.stderr
            assert short not in done.stdout + done.stderr
            assert _admin_token(port, "ops.admin@example.com", second)
            # CLI, development settings: the policy is checked in every environment, so also here.
            dev_env = {**env, "APP_ENV": "development"}
            done = _run(["-m", "app.cli", "reset-password", "--email", "ops.admin@example.com"], dev_env,
                        stdin=short + "\n")
            assert done.returncode == 1 and "admin_min_length" in done.stderr, done.stderr
            third = _length(17)
            done = _run(["-m", "app.cli", "reset-password", "--email", "ops.admin@example.com"], env,
                        stdin=third + "\n")
            assert done.returncode == 0, done.stderr
            assert _attestation(dbname, "ops.admin@example.com") is not None
            assert _request(port, "GET", "/users", token=_admin_token(port, "ops.admin@example.com", third))[0] == 200
            # Other roles: the CLI accepts 15 characters as before.
            assert _create(port, token, email="fin@example.com", password=_length(20), role="FINANCE")[0] == 200
            done = _run(["-m", "app.cli", "reset-password", "--email", "fin@example.com"], env, stdin=short + "\n")
            assert done.returncode == 0, done.stderr
        finally:
            _stop(api)


# --- 5. login and the startup listing --------------------------------------------------------------------------------
def test_an_existing_admin_with_a_shorter_password_gets_no_token_and_is_listed_at_startup():
    admin_password = _strong_password()
    with _scratch_database() as (dbname, db_password, url):
        env = _production_env(url, db_password, admin_password)
        api, port = _start_production(env)
        _stop(api)
        short, long_password = _short(), _length(24)
        short_id = _insert_production_admin(dbname, "old.short@example.com", short)
        _insert_production_admin(dbname, "old.long@example.com", long_password)
        api, port = _start_production(env)
        try:
            code, body = _login(port, "old.short@example.com", short)
            assert code == 403 and _error_code(body) == "AUTH_PASSWORD_CHANGE_REQUIRED", body
            assert "access_token" not in body
            rows = [meta for rid, meta in _audit_rows(dbname, "AUTH_LOGIN_PASSWORD_CHANGE_REQUIRED")
                    if rid == str(short_id)]
            assert rows and rows[-1]["reason"] == "admin_min_length" and rows[-1]["role"] == "ADMIN"
            assert short not in str(rows)
            # The account with a long password signs in; the login records it.
            assert _attestation(dbname, "old.long@example.com") is None
            assert _request(port, "GET", "/me", token=_admin_token(port, "old.long@example.com", long_password))[0] == 200
            assert _attestation(dbname, "old.long@example.com") is not None
        finally:
            output = _stop_with_output(api)
        assert RULE_WARNING in output
        listed = [line.strip() for line in output.splitlines() if line.startswith("  - ") and "(ADMIN)" in line]
        assert "- old.short@example.com (ADMIN)" in listed and "- old.long@example.com (ADMIN)" in listed
        assert SEED_ADMIN_EMAIL not in " ".join(listed)
        assert short not in output and long_password not in output
        # Next start: only the account that never signed in with a password meeting the rule is listed.
        api, port = _start_production(env)
        output = _stop_with_output(api)
        listed = [line.strip() for line in output.splitlines() if line.startswith("  - ") and "(ADMIN)" in line]
        assert listed == ["- old.short@example.com (ADMIN)"]
        # Recovery: the CLI with the production settings sets a password of 16 characters or more.
        new_password = _length(16)
        done = _run(["-m", "app.cli", "reset-password", "--email", "old.short@example.com"], env,
                    stdin=new_password + "\n")
        assert done.returncode == 0, done.stderr
        api, port = _start_production(env)
        try:
            assert _request(port, "GET", "/me", token=_admin_token(port, "old.short@example.com", new_password))[0] == 200
        finally:
            output = _stop_with_output(api)
        assert RULE_WARNING not in output


# --- 6. every request -----------------------------------------------------------------------------------------------
def test_every_request_of_an_admin_without_a_verified_password_is_refused():
    admin_password = _strong_password()
    with _scratch_database() as (dbname, db_password, url):
        env = _production_env(url, db_password, admin_password)
        api, port = _start_production(env)
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            assert _request(port, "GET", "/me", token=token)[0] == 200
            # The upgrade path: a token issued by the previous release for an ADMIN whose 15-character password was
            # set in production (no administrator rule then).
            short = _short()
            old_id = _insert_production_admin(dbname, "upgraded.admin@example.com", short)
            old_token = _token_issued_before_the_rule(env, old_id)
            body = {"employee_no": "R5-ESC", "name": "Escalated", "email": "escalated@example.com",
                    "password": _length(20), "role": "ADMIN", "department_id": 1}
            for method, path, payload in (("GET", "/me", None), ("GET", "/users", None), ("POST", "/users", body)):
                assert _request(port, method, path, token=old_token, body=payload)[0] == 401, (method, path)
            with _connect(dbname).cursor() as cur:
                cur.execute("SELECT count(*) FROM users WHERE email = 'escalated@example.com'")
                assert cur.fetchone()[0] == 0
            # The same kind of token for an EMPLOYEE is not affected by the administrator rule.
            assert _create(port, token, email="plain.employee@example.com", password=_short(),
                           role="EMPLOYEE")[0] == 200
            employee_token = _token_issued_before_the_rule(env, _user_id(dbname, "plain.employee@example.com"))
            assert _request(port, "GET", "/me", token=employee_token)[0] == 200

            # An attestation cleared (the state right after the migration added the column) or copied from another
            # account (SQL) ends the seed admin's token on the next request; nothing else changed.
            seed_value = _attestation(dbname, SEED_ADMIN_EMAIL)
            assert seed_value is not None
            with _connect(dbname).cursor() as cur:
                cur.execute("UPDATE users SET admin_rule_attestation = NULL WHERE email = %s", (SEED_ADMIN_EMAIL,))
            assert _request(port, "GET", "/me", token=token)[0] == 401
            with _connect(dbname).cursor() as cur:
                cur.execute("UPDATE users SET admin_rule_attestation = %s WHERE email = %s",
                            (seed_value, "upgraded.admin@example.com"))
            assert _request(port, "GET", "/me", token=old_token)[0] == 401
            # The next login checks the plain text and writes a new attestation; the new token works.
            fresh = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            assert _request(port, "GET", "/users", token=fresh)[0] == 200
            assert _attestation(dbname, SEED_ADMIN_EMAIL) == seed_value
        finally:
            _stop(api)


def test_a_password_written_without_the_plain_text_check_clears_the_attestation():
    """The mapper event: a change of password_hash that does not write a new attestation in the same flush leaves
    none (here an ORM write as a future code path could make it)."""
    admin_password = _strong_password()
    with _scratch_database() as (dbname, db_password, url):
        env = _production_env(url, db_password, admin_password)
        api, port = _start_production(env)
        _stop(api)
        assert _attestation(dbname, SEED_ADMIN_EMAIL) is not None
        code = (
            "from sqlalchemy import select\n"
            "from app.core.security import security_manager\n"
            "from app.db.session import SessionLocal\n"
            "from app.models.entities import User\n"
            "s = SessionLocal()\n"
            f"u = s.scalar(select(User).where(User.email == {SEED_ADMIN_EMAIL!r}))\n"
            f"u.password_hash = security_manager.hash_password({_short()!r})\n"
            "s.commit()\n"
        )
        done = _run(["-c", code], env)
        assert done.returncode == 0, done.stderr[-2000:]
        assert _attestation(dbname, SEED_ADMIN_EMAIL) is None
        port = _free_port()
        api = _start_api(env, port)
        _wait_until_healthy(api, port)
        output = _stop_with_output(api)
        assert RULE_WARNING in output and f"- {SEED_ADMIN_EMAIL} (ADMIN)" in output
