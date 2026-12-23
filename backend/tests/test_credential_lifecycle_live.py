# File Path: backend/tests/test_credential_lifecycle_live.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.3
# Round 2 of the S1 root-cause fix (M0 audit round 7), on a real PostgreSQL in production mode, with the auditors'
# exact inputs. Each test makes its own database and login role and runs the real API with uvicorn.
#   1. M-N2, N7-5: a token issued by a development run, or by an earlier release, is refused in production.
#   2. M-N3: a password change, reset (CLI), role change and deactivation end every earlier token.
#   3. M-N4: an extra role_permissions row never grants anything and stops a production start.
#   4. M-N1, N7-1, M-N6, N7-2: context words, other-language and breached passwords are refused at the settings
#      check, create, register, CLI and login (the login check uses the account's email and name).
#   5. N7-3, N7-7: the startup probe finds every public example password; the seed admin match never moves the
#      configured password onto an EMPLOYEE whose email differs only in case.
#   6. M-N5, N7-8, N7-4: a stamped database is normalised with the ASCII rule and gets the CHECK constraint; a
#      Unicode look-alike role stops the start with exit code 1 and a message, also from the previous head.
#   7. N7-8: the offline (--sql) upgrade gives the same result as the online one.

import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import psycopg2
import psycopg2.errors
import pytest
from jose import jwt

from app.core import config

from tests.test_account_password_policy_live import (
    EXAMPLE_ADMIN_PASSWORD,
    PREVIOUS_HEAD,
    SEED_ADMIN_EMAIL,
    _FAST_BCRYPT,
    _admin_token,
    _audit_rows,
    _connect,
    _dev_env,
    _dev_init_db,
    _error_code,
    _insert_department,
    _insert_user,
    _listed_accounts,
    _login,
    _migrate_to_previous_head,
    _production_env,
    _refused_start,
    _request,
    _run,
    _scratch_database,
    _start_api,
    _start_production,
    _stop,
    _strong_password,
    _free_port,
    _wait_until_healthy,
)

pytestmark = pytest.mark.live

AUDITOR_SLOW_INPUT = "]9&$]@){+$}56496})l+'=)98$k[wl'%x)7x2(|&<|86'&w6W&6%6x=4]$|1110>3!>4|}4!"


def _user_id(dbname: str, email: str) -> int:
    with _connect(dbname).cursor() as cur:
        cur.execute("SELECT id FROM users WHERE email = %s", (email,))
        return cur.fetchone()[0]


def _credential_version(dbname: str, email: str) -> int:
    with _connect(dbname).cursor() as cur:
        cur.execute("SELECT credential_version FROM users WHERE email = %s", (email,))
        return cur.fetchone()[0]


def _department_id(port: int) -> int:
    return _request(port, "GET", "/auth/register/options")[1]["departments"][0]["id"]


def _create_user(port: int, token: str, *, email: str, name: str, password: str, role: str):
    return _request(
        port, "POST", "/users", token=token,
        body={"employee_no": f"LC{uuid.uuid4().hex[:8]}", "name": name, "email": email, "password": password,
              "department_id": _department_id(port), "role": role},
    )


def test_m_n2_development_and_earlier_release_tokens_are_refused_in_production():
    with _scratch_database() as (dbname, db_password, url):
        admin_password = _strong_password()
        prod_env = _production_env(url, db_password, admin_password)
        # README quick start: a strong JWT_SECRET_KEY in .env, APP_ENV=development, the example admin password.
        dev_env = {**_dev_env(url), "JWT_SECRET_KEY": prod_env["JWT_SECRET_KEY"]}
        port = _free_port()
        api = _start_api(dev_env, port)
        try:
            _wait_until_healthy(api, port)
            dev_token = _admin_token(port, SEED_ADMIN_EMAIL, EXAMPLE_ADMIN_PASSWORD)
            assert _request(port, "GET", "/users", token=dev_token)[0] == 200
        finally:
            _stop(api)

        admin_id = _user_id(dbname, SEED_ADMIN_EMAIL)
        # A token as earlier releases issued it (user id, expiry, role), signed with the same secret.
        old_release_token = jwt.encode(
            {"sub": str(admin_id), "exp": datetime.now(UTC) + timedelta(hours=8), "role": "ADMIN", "department_id": 1},
            prod_env["JWT_SECRET_KEY"],
            algorithm="HS256",
        )
        api, port = _start_production(prod_env)
        try:
            for token in (dev_token, old_release_token):
                assert _request(port, "GET", "/users", token=token)[0] == 401
                code, _ = _create_user(
                    port, token, email=f"{uuid.uuid4().hex[:8]}@example.com", name="Escalation", role="ADMIN",
                    password=_strong_password(),
                )
                assert code == 401
            assert _login(port, SEED_ADMIN_EMAIL, EXAMPLE_ADMIN_PASSWORD)[0] == 401
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            assert _request(port, "GET", "/users", token=token)[0] == 200
        finally:
            _stop(api)


def test_m_n3_password_reset_role_change_and_deactivation_end_earlier_tokens():
    with _scratch_database() as (dbname, db_password, url):
        _dev_init_db(url)
        admin_password = _strong_password()
        prod_env = _production_env(url, db_password, admin_password)
        api, port = _start_production(prod_env)
        try:
            admin_token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            email, password = "sec-lifecycle@example.com", _strong_password()
            code, created = _create_user(port, admin_token, email=email, name="Sec Lifecycle", password=password,
                                         role="SECURITY")
            assert code == 200, created
            user_id = created["id"]
            versions = [_credential_version(dbname, email)]

            def fresh_token() -> str:
                token = _admin_token(port, email, password)
                assert _request(port, "GET", "/me", token=token)[0] == 200
                return token

            # Password changed by an administrator (the auditor's M-N3 repro).
            token = fresh_token()
            old_password, password = password, _strong_password()
            assert _request(port, "PATCH", f"/users/{user_id}", token=admin_token, body={"password": password})[0] == 200
            assert _login(port, email, old_password)[0] == 401
            assert _request(port, "GET", "/me", token=token)[0] == 401
            versions.append(_credential_version(dbname, email))

            # Role change.
            token = fresh_token()
            assert _request(port, "PATCH", f"/users/{user_id}", token=admin_token, body={"role": "AUDITOR"})[0] == 200
            assert _request(port, "GET", "/me", token=token)[0] == 401
            versions.append(_credential_version(dbname, email))

            # Deactivation, then reactivation: the earlier token stays refused.
            token = fresh_token()
            for status in ("DISABLED", "ACTIVE"):
                assert _request(port, "PATCH", f"/users/{user_id}", token=admin_token, body={"status": status})[0] == 200
            assert _request(port, "GET", "/me", token=token)[0] == 401
            versions.append(_credential_version(dbname, email))

            # The recovery CLI.
            token = fresh_token()
            password = _strong_password()
            done = _run(["-m", "app.cli", "reset-password", "--email", email], prod_env, stdin=password + "\n")
            assert done.returncode == 0, done.stderr
            assert _request(port, "GET", "/me", token=token)[0] == 401
            versions.append(_credential_version(dbname, email))

            # Plain SQL is covered by the database trigger too.
            token = fresh_token()
            with _connect(dbname).cursor() as cur:
                cur.execute("UPDATE users SET password_hash = %s WHERE id = %s", (_FAST_BCRYPT.hash(password), user_id))
                cur.execute("UPDATE users SET credential_version = 1 WHERE id = %s", (user_id,))  # cannot go back
            assert _request(port, "GET", "/me", token=token)[0] == 401
            versions.append(_credential_version(dbname, email))
            fresh_token()

            assert versions == sorted(set(versions)) and versions[0] == 1, versions
            assert _request(port, "GET", "/users", token=admin_token)[0] == 200  # the admin's own token is unaffected
        finally:
            _stop(api)


def test_m_n4_an_extra_role_permission_never_grants_and_stops_a_production_start():
    with _scratch_database() as (dbname, db_password, url):
        _dev_init_db(url)
        admin_password = _strong_password()
        prod_env = _production_env(url, db_password, admin_password)
        api, port = _start_production(prod_env)
        try:
            admin_token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            email, password = "employee-drift@example.com", _strong_password()
            code, created = _request(
                port, "POST", "/auth/register", body={"name": "Employee Drift", "email": email, "password": password}
            )
            assert code == 200, created
            employee_token = _admin_token(port, email, password)
            # GET /users is open to every role, limited to the caller's scope; the scope must not widen.
            visible = _request(port, "GET", "/users", token=employee_token)[1]["meta"]["total"]
            with _connect(dbname).cursor() as cur:  # the auditor's M-N4 setup
                cur.execute(
                    "INSERT INTO role_permissions (role_id, permission_id) SELECT r.id, p.id FROM roles r, permissions p "
                    "WHERE r.code = 'EMPLOYEE' AND p.code = 'role.admin'"
                )
            code, body = _request(port, "GET", "/users", token=employee_token)
            assert code == 200 and body["meta"]["total"] == visible
            code, _ = _create_user(port, employee_token, email="drift-admin@example.com", name="Drift Admin",
                                   role="ADMIN", password=_strong_password())
            assert code == 403
            assert _request(port, "GET", "/users", token=admin_token)[0] == 200
        finally:
            _stop(api)

        status, output = _refused_start(prod_env)
        assert status == 1, output[-3000:]
        assert "not allowed: EMPLOYEE -> role.admin" in output and "Traceback" not in output
        assert [rid for rid, _ in _audit_rows(dbname, "STARTUP_REFUSED_ROLE_PERMISSION_DRIFT")] == [
            "EMPLOYEE:role.admin"
        ]
        with _connect(dbname).cursor() as cur:
            cur.execute(
                "DELETE FROM role_permissions USING roles r, permissions p WHERE role_permissions.role_id = r.id AND "
                "role_permissions.permission_id = p.id AND r.code = 'EMPLOYEE' AND p.code = 'role.admin'"
            )
        api, port = _start_production(prod_env)
        _stop(api)


def test_m_n1_n7_1_context_and_other_language_passwords_are_refused_everywhere():
    with _scratch_database() as (dbname, db_password, url):
        _dev_init_db(url)
        department_id = _insert_department(dbname, "Context")
        with _connect(dbname).cursor() as cur:  # created by a development run, where no policy applies
            _insert_user(cur, employee_no="CTX1", email="alice.chen@corp.example", role="FINANCE",
                         password="Alice-Chen-2026", department_id=department_id)
            cur.execute("UPDATE users SET name = 'Alice Chen' WHERE email = 'alice.chen@corp.example'")

        # Settings check (startup): the auditors' DEFAULT_ADMIN_PASSWORD values.
        for weak in ("System-Admin-2026", "Ji32k7au4a83"):
            status, output = _refused_start(_production_env(url, db_password, weak))
            assert status == 1 and "DEFAULT_ADMIN_PASSWORD" in output and weak not in output, output[-2000:]

        admin_password = _strong_password()
        prod_env = _production_env(url, db_password, admin_password)
        api, port = _start_production(prod_env)
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            refusals = {}
            for name, email, password in (
                ("Alice Chen", "alice.c@corp.example", "Alice-Chen-2026"),
                ("Quintrell Vasquez", "q.vasquez@corp.example", "Quintrell-Vasquez-2026"),
                ("Ops Admin", "ops@corp.example", "Ji32k7au4a83"),
                ("Ops Admin", "ops@corp.example", "Пароль2026!!"),
                ("Ops Admin", "ops@corp.example", "Contraseña2026!"),
                ("Ops Admin", "ops@corp.example", "CorrectHorseBatteryStaple1"),
            ):
                code, body = _create_user(port, token, email=email, name=name, password=password, role="ADMIN")
                assert code == 422 and _error_code(body) == "PASSWORD_POLICY_VIOLATION", (password, body)
                refusals[password] = body["detail"]["reason"]
            assert refusals["Alice-Chen-2026"] == "context_words"
            assert refusals["Ji32k7au4a83"] == "password_word"
            for name, email, password in (("Bob Wang", "bob.wang@corp.example", "Bob.Wang.2026!"),
                                          ("Ji User", "ji@corp.example", "Ji32k7au4a83")):
                code, body = _request(port, "POST", "/auth/register",
                                      body={"name": name, "email": email, "password": password})
                assert code == 422 and _error_code(body) == "PASSWORD_POLICY_VIOLATION", body

            cli = _run(["-m", "app.cli", "reset-password", "--email", SEED_ADMIN_EMAIL], prod_env,
                       stdin="System-Admin-2026\n")
            # Round 4: the breached-list rule now refuses it first ("systemadmin" with the separators removed, the one
            # normaliser of R9-2), so the reason may be either rule; it must still be a context-word password for the
            # seed admin (the round-2 property this line checked), now asserted directly.
            assert cli.returncode == 1 and ("context_words" in cli.stderr or "(rule: breached)" in cli.stderr), cli.stderr
            assert config.is_context_word_password("System-Admin-2026", (SEED_ADMIN_EMAIL, "System Admin"))

            # M-N6: the login check uses the account's own name: "Alice-Chen-2026" is refused for Alice Chen.
            code, body = _login(port, "alice.chen@corp.example", "Alice-Chen-2026")
            assert code == 403 and _error_code(body) == "AUTH_PASSWORD_CHANGE_REQUIRED", body
            reasons = [meta["reason"] for _, meta in _audit_rows(dbname, "AUTH_LOGIN_PASSWORD_CHANGE_REQUIRED")]
            assert reasons == ["context_words"]

            # N7-2: the auditor's slow input, eight anonymous registrations at once (14.2 s at efe857e).
            results = []

            def register(number: int) -> None:
                results.append(_request(port, "POST", "/auth/register", body={
                    "name": "Slow Input", "email": f"slow{number}@corp.example", "password": AUDITOR_SLOW_INPUT})[0])

            started = time.perf_counter()
            threads = [threading.Thread(target=register, args=(number,)) for number in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            elapsed = time.perf_counter() - started
            assert results == [200] * 8
            assert elapsed < 10, elapsed
        finally:
            _stop(api)


def test_n7_3_n7_7_every_public_example_password_is_found_and_the_seed_match_is_admin_only():
    with _scratch_database() as (dbname, db_password, url):
        _dev_init_db(url)
        department_id = _insert_department(dbname, "Examples")
        with _connect(dbname).cursor() as cur:
            _insert_user(cur, employee_no="EX1", email="sec-db@example.com", role="SECURITY", password="llm_finops",
                         department_id=department_id)
            _insert_user(cur, employee_no="EX2", email="fin-smoke@example.com", role="FINANCE", password="Passw0rd!",
                         department_id=department_id)
            employee_id = _insert_user(cur, employee_no="EX3", email="Admin@example.com", role="EMPLOYEE",
                                       password=EXAMPLE_ADMIN_PASSWORD, department_id=department_id)
            cur.execute("SELECT password_hash FROM users WHERE id = %s", (employee_id,))
            employee_hash = cur.fetchone()[0]
        admin_password = _strong_password()
        status, output = _refused_start(_production_env(url, db_password, admin_password))
        assert status == 1, output[-3000:]
        assert sorted(_listed_accounts(output)) == ["Admin@example.com", "fin-smoke@example.com", "sec-db@example.com"]
        with _connect(dbname).cursor() as cur:
            cur.execute("SELECT password_hash FROM users WHERE id = %s", (employee_id,))
            assert cur.fetchone()[0] == employee_hash  # the employee keeps its own password
        # Round 4 (Q9-6): a refused start writes no account, so the seed admin's example password is replaced by the
        # first start that is not refused, not by the refused one (before round 4 the refused start committed it).
        assert _audit_rows(dbname, "SEED_ADMIN_PASSWORD_REPLACED") == []
        with _connect(dbname).cursor() as cur:
            cur.execute("UPDATE users SET status = 'DISABLED' WHERE email = ANY(%s)",
                        (["Admin@example.com", "fin-smoke@example.com", "sec-db@example.com"],))
        api, port = _start_production(_production_env(url, db_password, admin_password))
        try:
            _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            assert _login(port, SEED_ADMIN_EMAIL, EXAMPLE_ADMIN_PASSWORD)[0] == 401
        finally:
            _stop(api)
        replaced = [rid for rid, _ in _audit_rows(dbname, "SEED_ADMIN_PASSWORD_REPLACED")]
        assert replaced == [str(_user_id(dbname, SEED_ADMIN_EMAIL))]


def test_n7_7_an_employee_whose_email_differs_only_in_case_is_never_the_seed_admin():
    with _scratch_database() as (dbname, db_password, url):
        _dev_init_db(url)
        department_id = _insert_department(dbname, "Case")
        with _connect(dbname).cursor() as cur:
            employee_id = _insert_user(cur, employee_no="CS1", email="boss@example.com", role="EMPLOYEE",
                                       password=EXAMPLE_ADMIN_PASSWORD, department_id=department_id)
            cur.execute("SELECT password_hash FROM users WHERE id = %s", (employee_id,))
            employee_hash = cur.fetchone()[0]
        env = {**_production_env(url, db_password, _strong_password()), "DEFAULT_ADMIN_EMAIL": "Boss@example.com"}
        status, output = _refused_start(env)
        assert status == 1, output[-3000:]
        assert "boss@example.com" in _listed_accounts(output)
        with _connect(dbname).cursor() as cur:
            cur.execute("SELECT password_hash, role FROM users WHERE id = %s", (employee_id,))
            assert cur.fetchone() == (employee_hash, "EMPLOYEE")
        assert str(employee_id) not in {rid for rid, _ in _audit_rows(dbname, "SEED_ADMIN_PASSWORD_REPLACED")}


def _drop_stamp_and_constraint(dbname: str) -> None:
    """Turn a migrated database into one that init_db treats as a legacy schema (it stamps instead of migrating)."""
    with _connect(dbname).cursor() as cur:
        cur.execute("DROP TABLE alembic_version")
        cur.execute("ALTER TABLE users DROP CONSTRAINT ck_users_role_registered")


def test_stamped_database_gets_ascii_normalisation_and_the_constraint_and_lookalikes_stop_the_start():
    with _scratch_database() as (dbname, db_password, url):
        _dev_init_db(url)
        _drop_stamp_and_constraint(dbname)
        department_id = _insert_department(dbname, "Stamped")
        with _connect(dbname).cursor() as cur:
            spaced = _insert_user(cur, employee_no="ST1", email="spaced@example.com", role=" security\t",
                                  password=_strong_password(), department_id=department_id)
        prod_env = _production_env(url, db_password, _strong_password())
        api, _port = _start_production(prod_env)
        _stop(api)
        with _connect(dbname).cursor() as cur:
            cur.execute("SELECT role FROM users WHERE id = %s", (spaced,))
            assert cur.fetchone()[0] == "SECURITY"
            cur.execute("SELECT count(*) FROM pg_constraint WHERE conname = 'ck_users_role_registered'")
            assert cur.fetchone()[0] == 1
        assert str(spaced) in {rid for rid, _ in _audit_rows(dbname, "USER_ROLE_NORMALIZED")}
        assert len(_audit_rows(dbname, "USER_ROLE_CHECK_ADDED")) == 1

        _drop_stamp_and_constraint(dbname)
        with _connect(dbname).cursor() as cur:
            dotless = _insert_user(cur, employee_no="ST2", email="dotless@example.com", role="admın",
                                   password=_strong_password(), department_id=department_id)
        status, output = _refused_start(prod_env)
        assert status == 1, output[-3000:]
        assert "Refusing to migrate" in output and str(dotless) in output and "Traceback" not in output
        with _connect(dbname).cursor() as cur:
            cur.execute("SELECT role FROM users WHERE id = %s", (dotless,))
            assert cur.fetchone()[0] == "admın"  # nothing was guessed


@pytest.mark.parametrize("role", ["ADMIN​", "admın", "ſecurity"])
def test_n7_4_refusal_from_the_previous_head_is_exit_1_with_the_user_ids(role):
    with _scratch_database() as (dbname, db_password, url):
        _migrate_to_previous_head(url)
        department_id = _insert_department(dbname, "Previous head")
        with _connect(dbname).cursor() as cur:
            user_id = _insert_user(cur, employee_no="PH1", email="lookalike@example.com", role=role,
                                   password=_strong_password(), department_id=department_id)
        status, output = _refused_start(_production_env(url, db_password, _strong_password()))
        assert status == 1, output[-3000:]
        assert "Refusing to migrate" in output and f": {user_id}." in output and "Traceback" not in output
        with _connect(dbname).cursor() as cur:
            cur.execute("SELECT version_num FROM alembic_version")
            assert cur.fetchone()[0] == PREVIOUS_HEAD  # nothing was migrated


def test_offline_sql_upgrade_gives_the_online_result():
    with _scratch_database() as (dbname, _db_password, url):
        _migrate_to_previous_head(url)
        department_id = _insert_department(dbname, "Offline")
        with _connect(dbname).cursor() as cur:
            spaced = _insert_user(cur, employee_no="OF1", email="spaced@example.com", role=" admin ",
                                  password=_strong_password(), department_id=department_id)
            dotless = _insert_user(cur, employee_no="OF2", email="dotless@example.com", role="admın",
                                   password=_strong_password(), department_id=department_id)
        script = _run(["-m", "alembic", "upgrade", f"{PREVIOUS_HEAD}:head", "--sql"], _dev_env(url))
        assert script.returncode == 0, script.stderr[-2000:]
        assert script.stdout.index("Refusing to migrate") < script.stdout.index("5b7e2c9d4a13")
        conn = psycopg2.connect(url.replace("postgresql+psycopg2", "postgresql"))
        try:
            with pytest.raises(psycopg2.errors.RaiseException) as refused:
                with conn.cursor() as cur:
                    cur.execute(script.stdout)
            assert f": {dotless}." in str(refused.value)
            conn.rollback()
            with conn.cursor() as cur:
                cur.execute("UPDATE users SET role = 'Admin' WHERE id = %s", (dotless,))
                cur.execute(script.stdout)
            conn.commit()
            with conn.cursor() as cur:
                # M1 S4: users has FORCE ROW LEVEL SECURITY, which applies to the owner (this login) too; its rows
                # belong to the default tenant.
                cur.execute("SELECT set_config('app.tenant_id', '6d5f1c0e-3a1b-4c8e-9f00-000000000001', false)")
                cur.execute("SELECT id, role FROM users WHERE id IN (%s, %s) ORDER BY id", (spaced, dotless))
                assert cur.fetchall() == [(spaced, "ADMIN"), (dotless, "ADMIN")]
                cur.execute("SELECT count(*) FROM pg_constraint WHERE conname = 'ck_users_role_registered'")
                assert cur.fetchone()[0] == 1
                cur.execute("SELECT credential_version FROM users WHERE id = %s", (spaced,))
                assert cur.fetchone()[0] >= 1
                cur.execute("SELECT version_num FROM alembic_version")
                # the head (round 3 added 8c3f5a1e9d27 after 7a4c9e2d1b68, round 5 added b5e7d2c4a961 after it, M1
                # S3/S4 added e1a4c7d2b901..e5e8a1b6f345, the M1 follow-up e6f9b2c7a456, M1 S7 e7a0c3d8b567, M1 S8 e8b1d4f0a789, audit Z
                # e9c2f5a1b890, audit AA ea1d4b7c2f01 and eb2e5c8d3a12)
                assert cur.fetchone()[0] == "eb2e5c8d3a12"
        finally:
            conn.close()
