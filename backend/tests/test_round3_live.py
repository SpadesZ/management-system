# File Path: backend/tests/test_round3_live.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.3
# Round 3 of the S1 root-cause fix (M0 audit round 8), on a real PostgreSQL in production mode, with the auditors'
# reproductions. Each test makes its own database and login role and runs the real API with uvicorn.
#   1. O8-1: an ADMIN account (or a new seed admin password) written by a development run, where anyone can sign in
#      with the example admin password, gets no token in production (HTTP 403, audited) until its password is set in
#      production; the reset-password CLI run with the production settings is the promotion path, run with the
#      development settings it is not.
#   2. O8-1, O8-3: the seed admin. Its credentials are recorded as set in production when its password is the
#      configured DEFAULT_ADMIN_PASSWORD; otherwise the start says that DEFAULT_ADMIN_PASSWORD is not applied.
#   3. O8-2, P8-1, P8-2, P8-3, P8-4: weak passwords of each class are refused at the settings check (exit 1, no
#      traceback), at create and register (422, never 500) and by the CLI.
#   4. P8-5: a database without the credential_version trigger gets it back at startup.
#   5. P8-6: a schema of an earlier revision without alembic_version is upgraded to head; an inconsistent one stops
#      the start with exit code 1 and a message.

import uuid

import pytest

from app.core.config import MIN_PASSWORD_GUESSES_LOG10
from app.core.password_composition import composition_guesses_log10
from tests.test_account_password_policy_live import (
    EXAMPLE_ADMIN_PASSWORD,
    SEED_ADMIN_EMAIL,
    _admin_token,
    _audit_rows,
    _connect,
    _dev_env,
    _dev_init_db,
    _error_code,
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
    _free_port,
    _wait_until_healthy,
)

pytestmark = pytest.mark.live

HEAD = "eb2e5c8d3a12"  # the head (audit AA ea1d4b7c2f01, eb2e5c8d3a12; audit Z e9c2f5a1b890; round 5 added b5e7d2c4a961 after 8c3f5a1e9d27; M1 S3/S4 added e1a4c7d2b901..e5e8a1b6f345; the M1 follow-up e6f9b2c7a456; M1 S7 e7a0c3d8b567; M1 S8 e8b1d4f0a789)


def _department_id(port: int) -> int:
    return _request(port, "GET", "/auth/register/options")[1]["departments"][0]["id"]


def _create_user(port: int, token: str, *, email: str, password: str, role: str, name: str = "Round Three"):
    body = {
        "employee_no": f"R3-{uuid.uuid4().hex[:10]}", "name": name, "email": email, "password": password, "role": role,
        "department_id": _department_id(port),
    }
    return _request(port, "POST", "/users", token=token, body=body)


def _provenance(dbname: str, email: str) -> tuple[str | None, int | None]:
    with _connect(dbname).cursor() as cur:
        cur.execute("SELECT credential_env, credential_policy_version FROM users WHERE email = %s", (email,))
        return cur.fetchone()


def _stop_with_output(api) -> str:
    api.terminate()
    try:
        return api.communicate(timeout=30)[0]
    except Exception:  # noqa: BLE001
        api.kill()
        return api.communicate()[0]


def _dev_session(url: str, port_env: dict | None = None):
    port = _free_port()
    api = _start_api(port_env or _dev_env(url), port)
    _wait_until_healthy(api, port)
    return api, port


def _assert_change_required(dbname: str, port: int, email: str, password: str) -> None:
    code, body = _login(port, email, password)
    assert code == 403 and _error_code(body) == "AUTH_PASSWORD_CHANGE_REQUIRED", body
    assert "access_token" not in body


# --- 1. O8-1: accounts written by a development run --------------------------------------------------------------
def test_o8_1_an_admin_created_in_development_gets_no_token_in_production_until_promoted():
    with _scratch_database() as (dbname, db_password, url):
        # README flow: development with the example admin password; anyone can sign in as the seed admin.
        api, port = _dev_session(url)
        backdoor_email, backdoor_password = "backdoor.admin@example.com", _strong_password()
        try:
            dev_token = _admin_token(port, SEED_ADMIN_EMAIL, EXAMPLE_ADMIN_PASSWORD)
            code, created = _create_user(port, dev_token, email=backdoor_email, password=backdoor_password, role="ADMIN")
            assert code == 200, created
        finally:
            _stop(api)
        assert _provenance(dbname, backdoor_email) == ("development", None)

        admin_password = _strong_password()
        prod_env = _production_env(url, db_password, admin_password)
        api, port = _start_production(prod_env)
        try:
            _assert_change_required(dbname, port, backdoor_email, backdoor_password)
            # The configured seed admin works (its example password was replaced by this production start).
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            assert _provenance(dbname, SEED_ADMIN_EMAIL)[0] == "production"
            # A wrong password stays 401 (the 403 needs the right password, MS-D90).
            assert _login(port, backdoor_email, _strong_password())[0] == 401
            rows = [meta for _rid, meta in _audit_rows(dbname, "AUTH_LOGIN_PASSWORD_CHANGE_REQUIRED")]
            assert rows and rows[-1]["reason"] == "credential_not_set_in_production", rows
            assert rows[-1]["credential_env"] == "development"

            # The CLI run with the development settings does not promote the account.
            done = _run(["-m", "app.cli", "reset-password", "--email", backdoor_email], _dev_env(url),
                        stdin=backdoor_password + "\n")
            assert done.returncode == 0, done.stderr
            assert "APP_ENV=development" in done.stdout
            _assert_change_required(dbname, port, backdoor_email, backdoor_password)

            # Run with the production settings it does: the operator sets the password in production.
            new_password = _strong_password()
            done = _run(["-m", "app.cli", "reset-password", "--email", backdoor_email], prod_env,
                        stdin=new_password + "\n")
            assert done.returncode == 0, done.stderr
            assert "APP_ENV=production" in done.stdout
            assert _provenance(dbname, backdoor_email)[0] == "production"
            assert _provenance(dbname, backdoor_email)[1] >= 3
            _admin_token(port, backdoor_email, new_password)

            # An administrator setting the password in production promotes too.
            other_email, other_password = "dev.security@example.com", _strong_password()
            code, created = _create_user(port, token, email=other_email, password=other_password, role="SECURITY")
            assert code == 200, created
            assert _provenance(dbname, other_email)[0] == "production"
            _admin_token(port, other_email, other_password)
        finally:
            output = _stop_with_output(api)
        # The start listed the account that cannot sign in.
        assert backdoor_email in output and "were not set in a production-like environment" in output


def test_o8_1_a_seed_admin_password_changed_in_development_is_not_trusted_and_the_start_says_so():
    with _scratch_database() as (dbname, db_password, url):
        api, port = _dev_session(url)
        attacker_password = _strong_password()
        try:
            dev_token = _admin_token(port, SEED_ADMIN_EMAIL, EXAMPLE_ADMIN_PASSWORD)
            with _connect(dbname).cursor() as cur:
                cur.execute("SELECT id FROM users WHERE email = %s", (SEED_ADMIN_EMAIL,))
                admin_id = cur.fetchone()[0]
            code, body = _request(port, "PATCH", f"/users/{admin_id}", token=dev_token,
                                  body={"password": attacker_password})
            assert code == 200, body
        finally:
            _stop(api)

        admin_password = _strong_password()
        prod_env = _production_env(url, db_password, admin_password)
        api, port = _start_production(prod_env)
        try:
            _assert_change_required(dbname, port, SEED_ADMIN_EMAIL, attacker_password)
            assert _login(port, SEED_ADMIN_EMAIL, admin_password)[0] == 401  # not applied, and the start says so
            rows = _audit_rows(dbname, "SEED_ADMIN_PASSWORD_NOT_APPLIED")
            assert len(rows) == 1 and rows[0][1]["reason"] == "credential_not_set_in_production", rows
            done = _run(["-m", "app.cli", "reset-password", "--email", SEED_ADMIN_EMAIL], prod_env,
                        stdin=admin_password + "\n")
            assert done.returncode == 0, done.stderr
            _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
        finally:
            output = _stop_with_output(api)
        assert "DEFAULT_ADMIN_PASSWORD is not applied" in output
        assert "reset-password" in output


def test_o8_1_a_role_raised_in_development_is_not_trusted_in_production():
    with _scratch_database() as (dbname, db_password, url):
        admin_password = _strong_password()
        prod_env = _production_env(url, db_password, admin_password)
        _dev_init_db(url)
        api, port = _start_production(prod_env)
        employee_email, employee_password = "employee.r3@example.com", _strong_password()
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            code, created = _create_user(port, token, email=employee_email, password=employee_password, role="EMPLOYEE")
            assert code == 200, created
            _admin_token(port, employee_email, employee_password)
        finally:
            _stop(api)
        assert _provenance(dbname, employee_email)[0] == "production"
        # A development run on the same database (the seed admin there has the production password, so this is an
        # operator); the role change is written where no policy applies.
        api, port = _dev_session(url, {**_dev_env(url), "DEFAULT_ADMIN_PASSWORD": admin_password})
        try:
            dev_token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            with _connect(dbname).cursor() as cur:
                cur.execute("SELECT id FROM users WHERE email = %s", (employee_email,))
                user_id = cur.fetchone()[0]
            assert _request(port, "PATCH", f"/users/{user_id}", token=dev_token, body={"role": "ADMIN"})[0] == 200
        finally:
            _stop(api)
        assert _provenance(dbname, employee_email)[0] == "development"
        api, port = _start_production(prod_env)
        try:
            _assert_change_required(dbname, port, employee_email, employee_password)
        finally:
            _stop(api)


# --- 2. O8-1, O8-3: the seed admin --------------------------------------------------------------------------------
def test_o8_3_seed_admin_with_the_configured_password_is_recorded_and_a_changed_one_is_reported():
    with _scratch_database() as (dbname, db_password, url):
        admin_password = _strong_password()
        prod_env = _production_env(url, db_password, admin_password)
        api, port = _start_production(prod_env)
        _stop(api)
        # A row from before provenance was recorded (NULL) whose password is the configured one.
        with _connect(dbname).cursor() as cur:
            cur.execute("UPDATE users SET credential_env = NULL, credential_policy_version = NULL WHERE email = %s",
                        (SEED_ADMIN_EMAIL,))
        api, port = _start_production(prod_env)
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            assert len(_audit_rows(dbname, "SEED_ADMIN_CREDENTIALS_SET_IN_PRODUCTION")) == 1
            with _connect(dbname).cursor() as cur:
                cur.execute("SELECT id FROM users WHERE email = %s", (SEED_ADMIN_EMAIL,))
                admin_id = cur.fetchone()[0]
            changed = _strong_password()
            assert _request(port, "PATCH", f"/users/{admin_id}", token=token, body={"password": changed})[0] == 200
        finally:
            _stop(api)
        api, port = _start_production(prod_env)
        try:
            assert _login(port, SEED_ADMIN_EMAIL, admin_password)[0] == 401
            _admin_token(port, SEED_ADMIN_EMAIL, changed)
        finally:
            output = _stop_with_output(api)
        # Round 4 (Q9-6): the message no longer claims the password "was changed in production" (it may be the
        # DEFAULT_ADMIN_PASSWORD of an earlier start); it says where the password was set and that the current value
        # does not sign in to this account.
        assert "changed in production" not in output
        assert "set in a production-like environment, that is not the current DEFAULT_ADMIN_PASSWORD" in output
        assert "does not sign in to this account" in output


# --- 3. weak passwords of each class -------------------------------------------------------------------------------
WEAK_BY_CLASS = {
    "O8-2": "Default-Pass-2026",
    "P8-1": "Fenerbahçe2026!!",
    "P8-2": "nimdA-metsyS-2026",
    "P8-3": "Straße2026!!",
    "P8-4": "Pаsswоrd2026!",
}


@pytest.mark.parametrize("finding", sorted(WEAK_BY_CLASS))
def test_weak_default_admin_password_stops_the_production_start_with_a_message(finding):
    with _scratch_database() as (_dbname, db_password, url):
        env = _production_env(url, db_password, WEAK_BY_CLASS[finding])
        code, output = _refused_start(env)
        assert code == 1, output[-2000:]
        assert "DEFAULT_ADMIN_PASSWORD" in output
        assert "Traceback" not in output
        assert WEAK_BY_CLASS[finding] not in output


def test_weak_passwords_are_refused_at_create_register_and_cli_never_with_500():
    with _scratch_database() as (dbname, db_password, url):
        admin_password = _strong_password()
        prod_env = _production_env(url, db_password, admin_password)
        api, port = _start_production(prod_env)
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            weak = list(WEAK_BY_CLASS.values()) + ["Welcome-Home-2026!", "Hello-World-2026!", "ẞTRASSE-2026!!"]
            for password in weak:
                email = f"r3-{uuid.uuid4().hex[:8]}@example.com"
                code, body = _create_user(port, token, email=email, password=password, role="ADMIN")
                assert code == 422 and _error_code(body) == "PASSWORD_POLICY_VIOLATION", (password, body)
                code, body = _request(port, "POST", "/auth/register", body={
                    "name": "Round Three", "email": email, "password": password, "department_id": _department_id(port),
                })
                assert code == 422 and _error_code(body) == "PASSWORD_POLICY_VIOLATION", (password, body)
                assert body["detail"]["reason"] != "check_failed"
            done = _run(["-m", "app.cli", "reset-password", "--email", SEED_ADMIN_EMAIL], prod_env,
                        stdin="Welcome-Home-2026!\n")
            # Round 4: the breached-list rule now refuses it first ("welcomehome" with the separator removed, the one
            # normaliser of R9-2); the composition estimate that this line checked must still refuse it on its own.
            assert done.returncode == 1 and ("(rule: common_words)" in done.stderr
                                             or "(rule: breached)" in done.stderr), done.stderr
            assert composition_guesses_log10("Welcome-Home-2026!") < MIN_PASSWORD_GUESSES_LOG10
            # A strong password with ß is accepted (P8-3 was an error, not a rule).
            strong = f"Zt4-{uuid.uuid4().hex[:12]}-ßq"
            code, body = _request(port, "POST", "/auth/register", body={
                "name": "Round Three", "email": "strasse.r3@example.com", "password": strong,
                "department_id": _department_id(port),
            })
            assert code == 200, body
        finally:
            _stop(api)


# --- 4. P8-5: the credential_version trigger -----------------------------------------------------------------------
def test_p8_5_a_database_without_the_trigger_gets_it_back_at_startup():
    with _scratch_database() as (dbname, db_password, url):
        admin_password = _strong_password()
        prod_env = _production_env(url, db_password, admin_password)
        api, port = _start_production(prod_env)
        _stop(api)
        with _connect(dbname).cursor() as cur:
            cur.execute("DROP TRIGGER trg_users_credential_version ON users")
            cur.execute("SELECT version_num FROM alembic_version")
            assert cur.fetchone()[0] == HEAD
        api, port = _start_production(prod_env)
        try:
            assert len(_audit_rows(dbname, "USER_CREDENTIAL_VERSION_TRIGGER_ADDED")) == 1
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            assert _request(port, "GET", "/me", token=token)[0] == 200
            done = _run(["-m", "app.cli", "reset-password", "--email", SEED_ADMIN_EMAIL], prod_env,
                        stdin=_strong_password() + "\n")
            assert done.returncode == 0, done.stderr
            assert _request(port, "GET", "/me", token=token)[0] == 401
        finally:
            _stop(api)
        with _connect(dbname).cursor() as cur:
            cur.execute("SELECT count(*) FROM pg_trigger WHERE tgname = 'trg_users_credential_version'")
            assert cur.fetchone()[0] == 1
        # The next start finds it and adds nothing.
        api, port = _start_production(prod_env)
        _stop(api)
        assert len(_audit_rows(dbname, "USER_CREDENTIAL_VERSION_TRIGGER_ADDED")) == 1


# --- 5. P8-6: a schema without alembic_version ---------------------------------------------------------------------
@pytest.mark.parametrize("revision", ["d8f1a37c4b2e", "5b7e2c9d4a13", "6f1d3b8a2c57", "7a4c9e2d1b68"])
def test_p8_6_an_earlier_schema_without_alembic_version_is_upgraded_to_head(revision):
    with _scratch_database() as (dbname, db_password, url):
        done = _run(["-m", "alembic", "upgrade", revision], _dev_env(url))
        assert done.returncode == 0, done.stderr[-2000:]
        with _connect(dbname).cursor() as cur:
            cur.execute("DROP TABLE alembic_version")
        admin_password = _strong_password()
        api, port = _start_production(_production_env(url, db_password, admin_password))
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            assert _request(port, "GET", "/me", token=token)[0] == 200
        finally:
            _stop(api)
        with _connect(dbname).cursor() as cur:
            cur.execute("SELECT version_num FROM alembic_version")
            assert cur.fetchone()[0] == HEAD
            cur.execute("SELECT count(*) FROM pg_trigger WHERE tgname = 'trg_users_credential_version'")
            assert cur.fetchone()[0] == 1
            cur.execute("SELECT count(*) FROM pg_constraint WHERE conname = 'ck_users_role_registered'")
            assert cur.fetchone()[0] == 1


def test_p8_6_an_inconsistent_schema_without_alembic_version_stops_the_start_with_a_message():
    with _scratch_database() as (dbname, db_password, url):
        done = _run(["-m", "alembic", "upgrade", "head"], _dev_env(url))
        assert done.returncode == 0, done.stderr[-2000:]
        with _connect(dbname).cursor() as cur:
            cur.execute("DROP TABLE alembic_version")
            cur.execute("DROP TABLE usage_event_request_keys")
        code, output = _refused_start(_production_env(url, db_password, _strong_password()))
        assert code == 1, output[-3000:]
        assert "inconsistent" in output and "usage_event_request_keys" in output
        assert "Traceback" not in output
        with _connect(dbname).cursor() as cur:
            cur.execute("SELECT to_regclass('alembic_version')")
            assert cur.fetchone()[0] is None  # nothing was stamped
