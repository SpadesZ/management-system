# File Path: backend/tests/test_account_password_policy_live.py
# Timestamp: 2026-12-16T12:00:00+08:00
# Version: v0.1
# Root-cause fix of the repeated M0 S1 failures (RC-A..RC-D), on a real PostgreSQL in production mode.
# Each test makes its own database and login role (the configured user must be allowed to CREATE DATABASE and
# CREATE ROLE, as in CI and compose), runs the real API with uvicorn, and drops both afterwards.
#
#   1. Matrix: 6 roles x 4 spellings of the role (canonical, lowercase, surrounding spaces, mixed case) x 2
#      lifecycles (always active; deactivated then reactivated through the admin API) x 5 passwords (the public
#      example password and four weak non-example passwords) = 240 accounts. None may receive a token; every
#      refusal is audited; stored roles are normalised by the migration and new variants cannot be stored.
#   2..4. The three round-6 reproductions (owner repro.py, b1037cb): role variants with the example password,
#      a development seed with "admin123", and a changed DEFAULT_ADMIN_EMAIL (exit code 3 before the fix).
#   5. Create, update and register refuse weak passwords in production; the reset-password CLI is the recovery
#      path and is itself policy-checked and audited.
# M0_EVIDENCE_DIR, when set, receives a JSON file with the matrix results.

import json
import os
import secrets
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from contextlib import contextmanager
from pathlib import Path

import psycopg2
import psycopg2.errors
import pytest
from passlib.hash import bcrypt as bcrypt_hash
from psycopg2 import sql

from tests.test_admin_seed_production_live import (
    BACKEND_DIR,
    EXAMPLE_ADMIN_PASSWORD,
    EXTENSIONS_SQL,
    SEED_ADMIN_EMAIL,
    _base_env,
    _connect,
    _connection_params,
    _free_port,
    _production_env,
    _start_api,
    _wait_until_healthy,
)

pytestmark = pytest.mark.live

PREVIOUS_HEAD = "d8f1a37c4b2e"  # the last revision before users.role became canonical (5b7e2c9d4a13)
ROLES = ("ADMIN", "SECURITY", "FINANCE", "MANAGER", "EMPLOYEE", "AUDITOR")
SPELLINGS = {
    "canonical": lambda role: role,
    "lowercase": lambda role: role.lower(),
    "spaces": lambda role: f"  {role} ",
    "mixed": lambda role: role[0] + role[1:].lower(),
}
LIFECYCLES = ("active", "reactivated")
WEAK_PASSWORDS = ("admin123", "Batman-2026!", "Summer2026!!", "Password!Password!")
PASSWORDS = (EXAMPLE_ADMIN_PASSWORD,) + WEAK_PASSWORDS
# Fast hashes for the fixture accounts only (bcrypt with 4 rounds verifies like any other bcrypt hash).
_FAST_BCRYPT = bcrypt_hash.using(rounds=4)


def _strong_password() -> str:
    return f"Zt4-{secrets.token_hex(10)}-Pm"


@contextmanager
def _scratch_database():
    """A new database owned by a new login role; yields (dbname, role password, DATABASE_URL)."""
    base_db = os.getenv("POSTGRES_DB", "llm_finops")
    suffix = uuid.uuid4().hex[:12]
    dbname, role = f"rc_{suffix}", f"rc_role_{suffix}"
    role_password = f"Kq7-{secrets.token_hex(12)}-Vx"
    params = _connection_params()
    admin = _connect(base_db)
    try:
        with admin.cursor() as cur:
            cur.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s").format(sql.Identifier(role)), (role_password,))
            cur.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(dbname), sql.Identifier(role)))
        with _connect(dbname).cursor() as cur:
            cur.execute(EXTENSIONS_SQL.read_text(encoding="utf-8"))
            cur.execute(sql.SQL("ALTER SCHEMA public OWNER TO {}").format(sql.Identifier(role)))
        url = f"postgresql+psycopg2://{role}:{role_password}@{params['host']}:{params['port']}/{dbname}"
        yield dbname, role_password, url
    finally:
        with admin.cursor() as cur:
            cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(dbname)))
            cur.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
        admin.close()


def _dev_env(url: str, admin_password: str = EXAMPLE_ADMIN_PASSWORD) -> dict:
    env = _base_env(url)
    env.update({"APP_ENV": "development", "DEFAULT_ADMIN_PASSWORD": admin_password})
    return env


def _run(args: list[str], env: dict, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, *args], cwd=BACKEND_DIR, env=env, input=stdin, capture_output=True, text=True, timeout=300
    )


def _dev_init_db(url: str, admin_password: str = EXAMPLE_ADMIN_PASSWORD) -> None:
    result = _run(["-c", "from app.db.init_db import init_db; init_db()"], _dev_env(url, admin_password))
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]


def _migrate_to_previous_head(url: str) -> None:
    result = _run(["-m", "alembic", "upgrade", PREVIOUS_HEAD], _dev_env(url))
    assert result.returncode == 0, result.stderr[-2000:]


def _start_production(env: dict) -> tuple[subprocess.Popen, int]:
    port = _free_port()
    api = _start_api(env, port)
    _wait_until_healthy(api, port)
    return api, port


def _stop(api: subprocess.Popen) -> None:
    api.terminate()
    try:
        api.communicate(timeout=30)
    except subprocess.TimeoutExpired:
        api.kill()


def _refused_start(env: dict) -> tuple[int, str]:
    api = _start_api(env, _free_port())
    try:
        output = api.communicate(timeout=180)[0]
    finally:
        api.kill()
    return api.returncode, output


def _request(port: int, method: str, path: str, *, token: str | None = None, body: dict | None = None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=None if body is None else json.dumps(body).encode(),
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw or b"null")
        except ValueError:
            return exc.code, raw.decode(errors="replace")


def _login(port: int, email: str, password: str):
    return _request(port, "POST", "/auth/login", body={"email": email, "password": password})


def _admin_token(port: int, email: str, password: str) -> str:
    status, body = _login(port, email, password)
    assert status == 200, body
    return body["access_token"]


def _error_code(body) -> str | None:
    if isinstance(body, dict) and isinstance(body.get("detail"), dict):
        return body["detail"].get("error_code")
    return None


def _insert_department(dbname: str, name: str) -> int:
    with _connect(dbname).cursor() as cur:
        cur.execute(
            "INSERT INTO departments (name, monthly_budget_usd, status) VALUES (%s, 1000, 'ACTIVE') RETURNING id",
            (name,),
        )
        return cur.fetchone()[0]


def _insert_user(cur, *, employee_no: str, email: str, role: str, password: str, department_id: int) -> int:
    cur.execute(
        "INSERT INTO users (employee_no, name, email, password_hash, department_id, role, status) "
        "VALUES (%s, %s, %s, %s, %s, %s, 'ACTIVE') RETURNING id",
        (employee_no, f"Account {employee_no}", email, _FAST_BCRYPT.hash(password), department_id, role),
    )
    return cur.fetchone()[0]


def _audit_rows(dbname: str, action: str) -> list[tuple[str, dict]]:
    with _connect(dbname).cursor() as cur:
        cur.execute("SELECT resource_id, metadata_json FROM audit_logs WHERE action = %s ORDER BY id", (action,))
        return [(row[0], row[1]) for row in cur.fetchall()]


def _set_status(dbname: str, emails: list[str], status: str) -> None:
    with _connect(dbname).cursor() as cur:
        cur.execute("UPDATE users SET status = %s WHERE email = ANY(%s)", (status, emails))


def _listed_accounts(output: str) -> list[str]:
    return [line.strip()[2:].split(" (")[0] for line in output.splitlines() if line.startswith("  - ")]


def _write_evidence(name: str, data) -> None:
    directory = os.getenv("M0_EVIDENCE_DIR")
    if directory:
        Path(directory).mkdir(parents=True, exist_ok=True)
        (Path(directory) / name).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")


def test_matrix_every_role_spelling_and_lifecycle_with_weak_passwords_gets_no_token():
    with _scratch_database() as (dbname, db_password, url):
        # Accounts written before the fix: the schema of the previous head stores any role text.
        _migrate_to_previous_head(url)
        department_id = _insert_department(dbname, "Matrix")
        accounts = []
        with _connect(dbname).cursor() as cur:
            number = 0
            for role in ROLES:
                for spelling, spell in SPELLINGS.items():
                    for lifecycle in LIFECYCLES:
                        for index, password in enumerate(PASSWORDS):
                            number += 1
                            email = f"m{number:03d}-{role.lower()}-{spelling}-{lifecycle}-p{index}@example.com"
                            stored = spell(role)
                            user_id = _insert_user(
                                cur, employee_no=f"MX{number:04d}", email=email, role=stored, password=password,
                                department_id=department_id,
                            )
                            accounts.append(
                                {
                                    "id": user_id, "email": email, "role": role, "stored_role": stored,
                                    "spelling": spelling, "lifecycle": lifecycle, "password": password,
                                    "example": password == EXAMPLE_ADMIN_PASSWORD,
                                }
                            )
        assert len(accounts) == 240
        assert len({(a["role"], a["spelling"]) for a in accounts}) == 24

        # Development run: migration 5b7e2c9d4a13 normalises the roles, the seed creates admin@example.com with the
        # example password.
        _dev_init_db(url)
        with _connect(dbname).cursor() as cur:
            cur.execute("SELECT id, role FROM users WHERE email LIKE 'm%%@example.com'")
            stored_roles = dict(cur.fetchall())
            assert {stored_roles[a["id"]] for a in accounts} == set(ROLES)
            for account in accounts:
                assert stored_roles[account["id"]] == account["role"], account
            cur.execute("SELECT count(*) FROM pg_constraint WHERE conname = 'ck_users_role_registered'")
            assert cur.fetchone()[0] == 1
            # New variants cannot be stored any more, also not by SQL that bypasses the application.
            for variant in ("admin", " ADMIN", "Admin", "ROOT"):
                with pytest.raises(psycopg2.errors.CheckViolation):
                    _insert_user(
                        cur, employee_no=f"BAD{uuid.uuid4().hex[:6]}", email=f"{uuid.uuid4().hex[:8]}@example.com",
                        role=variant, password=_strong_password(), department_id=department_id,
                    )
        normalized_audit = {resource_id for resource_id, _ in _audit_rows(dbname, "USER_ROLE_NORMALIZED")}
        assert normalized_audit == {str(a["id"]) for a in accounts if a["spelling"] != "canonical"}

        admin_password = _strong_password()
        prod_env = _production_env(url, db_password, admin_password)

        # Production start 1: every active account with the public example password stops the start (all roles,
        # all spellings, both lifecycles: 48 accounts). The seed admin is moved to the configured password.
        status, output = _refused_start(prod_env)
        example_emails = sorted(a["email"] for a in accounts if a["example"])
        assert status == 1, output[-3000:]
        assert "still use the public example password" in output
        assert "Traceback" not in output
        assert admin_password not in output and db_password not in output and EXAMPLE_ADMIN_PASSWORD not in output
        assert sorted(_listed_accounts(output)) == example_emails
        refused_audit = {resource_id for resource_id, _ in _audit_rows(dbname, "STARTUP_REFUSED_PUBLIC_EXAMPLE_PASSWORD")}
        assert refused_audit == {str(a["id"]) for a in accounts if a["example"]}
        first_refusal = {"exit_code": status, "listed": len(_listed_accounts(output)), "log_tail": output[-1500:]}

        # The operator deactivates them, as the message says; the start then succeeds.
        _set_status(dbname, example_emails, "DISABLED")
        api, port = _start_production(prod_env)
        results = []
        try:
            assert _login(port, SEED_ADMIN_EMAIL, EXAMPLE_ADMIN_PASSWORD)[0] in (401, 403)
            admin_token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            # Lifecycle "reactivated": deactivate and reactivate through the admin API.
            for account in accounts:
                if account["lifecycle"] != "reactivated":
                    continue
                for new_status in ("DISABLED", "ACTIVE"):
                    code, body = _request(
                        port, "PATCH", f"/users/{account['id']}", token=admin_token, body={"status": new_status}
                    )
                    assert code == 200, body
            for account in accounts:
                code, body = _login(port, account["email"], account["password"])
                got_token = isinstance(body, dict) and bool(body.get("access_token"))
                results.append(
                    {
                        "id": account["id"], "role": account["role"], "spelling": account["spelling"],
                        "lifecycle": account["lifecycle"], "password_kind": "example" if account["example"] else
                        account["password"], "status": code, "error_code": _error_code(body), "token": got_token,
                    }
                )
        finally:
            _stop(api)

        assert not any(result["token"] for result in results)
        disabled = [r for r in results if r["lifecycle"] == "active" and r["password_kind"] == "example"]
        refused = [r for r in results if r not in disabled]
        assert len(disabled) == 24 and all(r["status"] == 401 for r in disabled)  # still deactivated
        assert len(refused) == 216
        assert all(r["status"] == 403 and r["error_code"] == "AUTH_PASSWORD_CHANGE_REQUIRED" for r in refused)
        login_audit = _audit_rows(dbname, "AUTH_LOGIN_PASSWORD_CHANGE_REQUIRED")
        assert sorted(int(resource_id) for resource_id, _ in login_audit) == sorted(r["id"] for r in refused)
        roles_by_id = {a["id"]: a["role"] for a in accounts}
        assert all(meta["role"] == roles_by_id[int(resource_id)] for resource_id, meta in login_audit)

        # The reactivated accounts with the example password are active again: the next production start refuses.
        status, output = _refused_start(prod_env)
        assert status == 1, output[-3000:]
        assert sorted(_listed_accounts(output)) == sorted(
            a["email"] for a in accounts if a["example"] and a["lifecycle"] == "reactivated"
        )

        _write_evidence(
            "matrix-results.json",
            {
                "accounts": len(accounts),
                "role_spelling_combinations": 24,
                "first_production_start": first_refusal,
                "second_refusal_exit_code": status,
                "logins": results,
                "audit_login_refusals": len(login_audit),
                "audit_role_normalized": len(normalized_audit),
            },
        )


def test_round6_repro_role_variants_with_the_example_password():
    """Owner repro scenario A: accounts stored as "admin", " ADMIN" and "SECURITY" with the example password signed
    in and called GET /users in production. Now: normalised, the start is refused and names them; after a
    reactivation the login is refused (403, no token)."""
    with _scratch_database() as (dbname, db_password, url):
        _migrate_to_previous_head(url)
        department_id = _insert_department(dbname, "Repro A")
        variants = {"lower@example.com": "admin", "spaced@example.com": " ADMIN", "sec@example.com": "SECURITY"}
        with _connect(dbname).cursor() as cur:
            for number, (email, role) in enumerate(variants.items(), start=1):
                _insert_user(
                    cur, employee_no=f"R6{number}", email=email, role=role, password=EXAMPLE_ADMIN_PASSWORD,
                    department_id=department_id,
                )
        _dev_init_db(url)
        prod_env = _production_env(url, db_password, admin_password := _strong_password())
        status, output = _refused_start(prod_env)
        assert status == 1 and sorted(_listed_accounts(output)) == sorted(variants), output[-3000:]
        assert "(ADMIN)" in output and "(SECURITY)" in output

        _set_status(dbname, list(variants), "DISABLED")
        api, port = _start_production(prod_env)
        try:
            admin_token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            code, body = _request(port, "GET", "/users?page_size=200", token=admin_token)
            assert code == 200
            by_email = {item["email"]: item for item in body["items"]}
            assert by_email["lower@example.com"]["role"] == "ADMIN"
            assert by_email["spaced@example.com"]["role"] == "ADMIN"
            for email in variants:
                code, body = _request(
                    port, "PATCH", f"/users/{by_email[email]['id']}", token=admin_token, body={"status": "ACTIVE"}
                )
                assert code == 200, body
                code, body = _login(port, email, EXAMPLE_ADMIN_PASSWORD)
                assert code == 403 and _error_code(body) == "AUTH_PASSWORD_CHANGE_REQUIRED", body
                assert "access_token" not in json.dumps(body)
            assert _login(port, SEED_ADMIN_EMAIL, EXAMPLE_ADMIN_PASSWORD)[0] == 401
        finally:
            _stop(api)


def test_round6_repro_development_seed_with_a_weak_admin_password_and_cli_recovery():
    """Owner repro scenario B: a development seed with "admin123" could sign in in production. Now: 403 and audited.
    The reset-password CLI is the recovery path: it refuses a weak password and accepts a strong one."""
    with _scratch_database() as (dbname, db_password, url):
        _dev_init_db(url, admin_password="admin123")
        admin_password = _strong_password()
        prod_env = _production_env(url, db_password, admin_password)
        api, port = _start_production(prod_env)
        try:
            code, body = _login(port, SEED_ADMIN_EMAIL, "admin123")
            assert code == 403 and _error_code(body) == "AUTH_PASSWORD_CHANGE_REQUIRED", body
            # The configured password is not forced onto an account whose password is not a public example: an
            # administrator may have changed it on purpose. The operator resets it with the CLI.
            assert _login(port, SEED_ADMIN_EMAIL, admin_password)[0] == 401
            assert len(_audit_rows(dbname, "AUTH_LOGIN_PASSWORD_CHANGE_REQUIRED")) == 1

            cli = ["-m", "app.cli", "reset-password", "--email", SEED_ADMIN_EMAIL.upper()]
            for weak in ("Batman-2026!", "admin123", "Summer2026!!", EXAMPLE_ADMIN_PASSWORD):
                refused = _run(cli, prod_env, stdin=weak + "\n")
                assert refused.returncode == 1, refused.stdout + refused.stderr
                assert "Refused:" in refused.stderr and weak not in refused.stdout + refused.stderr
            assert _audit_rows(dbname, "USER_PASSWORD_RESET") == []
            new_password = _strong_password()
            done = _run(cli, prod_env, stdin=new_password + "\n")
            assert done.returncode == 0, done.stdout + done.stderr
            assert new_password not in done.stdout + done.stderr
            assert len(_audit_rows(dbname, "USER_PASSWORD_RESET")) == 1

            token = _admin_token(port, SEED_ADMIN_EMAIL, new_password)
            assert _request(port, "GET", "/users", token=token)[0] == 200
        finally:
            _stop(api)


def test_round6_repro_changed_default_admin_email_does_not_crash_the_start():
    """Owner repro scenario C: changing DEFAULT_ADMIN_EMAIL after a development seed made the production start exit
    with code 3 (unique violation on employee_no ADMIN0001). Now the old seed admin with the example password is
    named and the start refused with code 1; once it is deactivated the new seed admin gets ADMIN0002."""
    with _scratch_database() as (dbname, db_password, url):
        _dev_init_db(url)
        admin_password = _strong_password()
        prod_env = _production_env(url, db_password, admin_password)
        prod_env["DEFAULT_ADMIN_EMAIL"] = "ops-admin@example.com"
        status, output = _refused_start(prod_env)
        assert status == 1, output[-3000:]
        assert _listed_accounts(output) == [SEED_ADMIN_EMAIL]
        assert "UniqueViolation" not in output and "Traceback" not in output

        _set_status(dbname, [SEED_ADMIN_EMAIL], "DISABLED")
        api, port = _start_production(prod_env)
        try:
            _admin_token(port, "ops-admin@example.com", admin_password)
        finally:
            _stop(api)
        with _connect(dbname).cursor() as cur:
            cur.execute("SELECT email, employee_no FROM users WHERE employee_no LIKE 'ADMIN%%' ORDER BY employee_no")
            assert cur.fetchall() == [(SEED_ADMIN_EMAIL, "ADMIN0001"), ("ops-admin@example.com", "ADMIN0002")]


def test_changed_default_admin_email_with_a_strong_old_admin_starts_directly():
    with _scratch_database() as (dbname, db_password, url):
        old_password = _strong_password()
        _dev_init_db(url, admin_password=old_password)
        admin_password = _strong_password()
        prod_env = _production_env(url, db_password, admin_password)
        prod_env["DEFAULT_ADMIN_EMAIL"] = "Second.Admin@example.com"
        api, port = _start_production(prod_env)
        try:
            _admin_token(port, "Second.Admin@example.com", admin_password)
            # Round 3 (O8-1): the old admin's password was set by the development run (where no account password is
            # checked and anyone can act as the seed admin), so production refuses it until it is set again here.
            # Before round 3 this line asserted that it signed in, which was the O8-1 defect.
            code, body = _login(port, SEED_ADMIN_EMAIL, old_password)
            assert code == 403 and _error_code(body) == "AUTH_PASSWORD_CHANGE_REQUIRED", body
            done = _run(["-m", "app.cli", "reset-password", "--email", SEED_ADMIN_EMAIL], prod_env,
                        stdin=old_password + "\n")
            assert done.returncode == 0, done.stdout + done.stderr
            _admin_token(port, SEED_ADMIN_EMAIL, old_password)
        finally:
            _stop(api)
        # A second start does not add a third admin (the lookup ignores the case of the email).
        prod_env["DEFAULT_ADMIN_EMAIL"] = "second.admin@EXAMPLE.com"
        api, port = _start_production(prod_env)
        _stop(api)
        with _connect(dbname).cursor() as cur:
            cur.execute("SELECT employee_no FROM users WHERE employee_no LIKE 'ADMIN%%' ORDER BY employee_no")
            assert [row[0] for row in cur.fetchall()] == ["ADMIN0001", "ADMIN0002"]


def test_production_create_update_and_register_refuse_weak_passwords_and_unregistered_roles():
    with _scratch_database() as (dbname, db_password, url):
        _dev_init_db(url)
        admin_password = _strong_password()
        api, port = _start_production(_production_env(url, db_password, admin_password))
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            code, body = _request(port, "GET", "/auth/register/options")
            department_id = body["departments"][0]["id"]
            base = {"name": "Policy Check", "department_id": department_id}
            for role in ("ADMIN", " security ", "auditor"):
                for weak in WEAK_PASSWORDS + (EXAMPLE_ADMIN_PASSWORD,):
                    payload = {
                        **base, "employee_no": f"PC{uuid.uuid4().hex[:6]}", "email": f"{uuid.uuid4().hex[:8]}@example.com",
                        "password": weak, "role": role,
                    }
                    code, body = _request(port, "POST", "/users", token=token, body=payload)
                    assert code == 422 and _error_code(body) == "PASSWORD_POLICY_VIOLATION", (role, weak, body)
            code, body = _request(
                port, "POST", "/users", token=token,
                body={**base, "employee_no": "PC-ROOT", "email": "root-role@example.com", "password": _strong_password(),
                      "role": "root"},
            )
            assert code == 422, body
            strong = _strong_password()
            code, created = _request(
                port, "POST", "/users", token=token,
                body={**base, "employee_no": "PC-SEC", "email": "sec-policy@example.com", "password": strong,
                      "role": " security "},
            )
            assert code == 200 and created["role"] == "SECURITY", created
            code, body = _request(port, "PATCH", f"/users/{created['id']}", token=token, body={"password": "Batman-2026!"})
            assert code == 422 and _error_code(body) == "PASSWORD_POLICY_VIOLATION", body
            code, body = _request(port, "PATCH", f"/users/{created['id']}", token=token, body={"role": "Admin "})
            assert code == 200 and body["role"] == "ADMIN", body
            code, body = _request(port, "PATCH", f"/users/{created['id']}", token=token, body={"role": "superuser"})
            assert code == 422, body
            code, body = _request(
                port, "POST", "/auth/register",
                body={"name": "Self Service", "email": "self@example.com", "password": "Summer2026!!"},
            )
            assert code == 422 and _error_code(body) == "PASSWORD_POLICY_VIOLATION", body
            code, body = _request(
                port, "POST", "/auth/register",
                body={"name": "Self Service", "email": "self@example.com", "password": _strong_password()},
            )
            assert code == 200 and body["role"] == "EMPLOYEE", body
            assert _login(port, "sec-policy@example.com", strong)[0] == 200
        finally:
            _stop(api)
