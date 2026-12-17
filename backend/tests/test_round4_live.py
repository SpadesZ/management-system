# File Path: backend/tests/test_round4_live.py
# Timestamp: 2026-12-18T12:00:00+08:00
# Version: v0.1
# Round 4 of the S1 root-cause fix (M0 audit round 9), on a real PostgreSQL in production mode, with the auditors'
# reproductions. Each test makes its own database and login role and runs the real API with uvicorn.
#   1. Q9-1: a token issued before the account's credentials stopped counting as set in production (the upgrade
#      path from a release without the login check) is refused on every request, not only at login.
#   2. Q9-3: the credential_version trigger is checked by state, not by name: disabled, a no-op function, a trigger
#      of the same name running another function are repaired at startup (audited, earlier tokens ended); another
#      trigger on users or session_replication_role = replica refuse a production start (exit 1, no traceback).
#   3. Q9-4: abnormal alembic_version states refuse the start with a message (exit 1, no traceback, no advice to
#      run alembic stamp); an empty alembic_version is read like a missing one.
#   4. Q9-5: APP_ENV and app_env with different values refuse the start.
#   5. Q9-6: a refused start leaves no new seed admin, so a later DEFAULT_ADMIN_PASSWORD is the one applied.
#   6. R9-5: NUL characters and lone surrogates in a password get HTTP 422 (not 500), and no password is logged.

import json
import secrets
import urllib.error
import urllib.request

import pytest

from tests.test_account_password_policy_live import (
    EXAMPLE_ADMIN_PASSWORD,
    SEED_ADMIN_EMAIL,
    _admin_token,
    _audit_rows,
    _connect,
    _dev_env,
    _dev_init_db,
    _free_port,
    _login,
    _production_env,
    _refused_start,
    _request,
    _run,
    _scratch_database,
    _set_status,
    _start_api,
    _start_production,
    _stop,
    _strong_password,
    _wait_until_healthy,
)
from tests.test_round3_live import HEAD, _stop_with_output

pytestmark = pytest.mark.live

PROVENANCE_REVISION = "7a4c9e2d1b68"  # the revision before HEAD (HEAD adds credential_env / credential_policy_version)


def _assert_clean_refusal(code: int, output: str) -> None:
    assert code == 1, output[-3000:]
    assert "Traceback" not in output, output[-3000:]
    assert "alembic stamp" not in output, output[-3000:]


# --- 1. Q9-1 ------------------------------------------------------------------------------------------------------
def test_q9_1_a_token_of_an_account_not_set_in_production_is_refused_on_every_request():
    with _scratch_database() as (dbname, db_password, url):
        admin_password = _strong_password()
        api, port = _start_production(_production_env(url, db_password, admin_password))
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            assert _request(port, "GET", "/me", token=token)[0] == 200
            assert _request(port, "GET", "/users", token=token)[0] == 200
            # The state after an upgrade from a release that did not record provenance (the auditors' a1 path): the
            # account's credentials are not recorded as set in production, its token was issued before.
            with _connect(dbname).cursor() as cur:
                cur.execute("UPDATE users SET credential_env = NULL WHERE email = %s RETURNING credential_version",
                            (SEED_ADMIN_EMAIL,))
                version_after = cur.fetchone()[0]
            assert _request(port, "GET", "/me", token=token)[0] == 401
            assert _request(port, "GET", "/users", token=token)[0] == 401
            body = {"employee_no": "Q91-1", "name": "Late Admin", "email": "late.admin@example.com",
                    "password": _strong_password(), "role": "ADMIN", "department_id": 1}
            assert _request(port, "POST", "/users", token=token, body=body)[0] == 401
            # The refusal comes from the provenance check: credential_version did not change.
            with _connect(dbname).cursor() as cur:
                cur.execute("SELECT credential_version FROM users WHERE email = %s", (SEED_ADMIN_EMAIL,))
                assert cur.fetchone()[0] == version_after
                cur.execute("SELECT count(*) FROM users WHERE email = 'late.admin@example.com'")
                assert cur.fetchone()[0] == 0
            # Credentials set in development are refused the same way.
            with _connect(dbname).cursor() as cur:
                cur.execute("UPDATE users SET credential_env = 'development' WHERE email = %s", (SEED_ADMIN_EMAIL,))
            assert _request(port, "GET", "/me", token=token)[0] == 401
            with _connect(dbname).cursor() as cur:
                cur.execute("UPDATE users SET credential_env = 'production' WHERE email = %s", (SEED_ADMIN_EMAIL,))
            assert _request(port, "GET", "/me", token=token)[0] == 200
        finally:
            _stop(api)


# --- 2. Q9-3 ------------------------------------------------------------------------------------------------------
_NOOP_FUNCTION = (
    "CREATE OR REPLACE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RETURN NEW; END $$"
)
TRIGGER_TAMPERING = {
    "disabled": ["ALTER TABLE users DISABLE TRIGGER trg_users_credential_version"],
    "no_op_function": [_NOOP_FUNCTION.format(name="users_bump_credential_version")],
    "same_name_other_function": [
        _NOOP_FUNCTION.format(name="users_keep_row"),
        "DROP TRIGGER trg_users_credential_version ON users",
        "CREATE TRIGGER trg_users_credential_version BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION "
        "users_keep_row()",
    ],
    "after_insert_only": [
        "DROP TRIGGER trg_users_credential_version ON users",
        "CREATE TRIGGER trg_users_credential_version AFTER INSERT ON users FOR EACH ROW EXECUTE FUNCTION "
        "users_bump_credential_version()",
    ],
}


def _trigger_state(dbname: str) -> tuple:
    with _connect(dbname).cursor() as cur:
        cur.execute(
            "SELECT t.tgenabled, t.tgtype, p.proname FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid "
            "WHERE t.tgrelid = 'users'::regclass AND NOT t.tgisinternal"
        )
        return tuple(cur.fetchall())


@pytest.mark.parametrize("state", sorted(TRIGGER_TAMPERING))
def test_q9_3_a_trigger_that_would_not_run_is_repaired_at_startup_and_earlier_tokens_end(state):
    with _scratch_database() as (dbname, db_password, url):
        admin_password = _strong_password()
        prod_env = _production_env(url, db_password, admin_password)
        api, port = _start_production(prod_env)
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
        finally:
            _stop(api)
        expected = _trigger_state(dbname)
        with _connect(dbname).cursor() as cur:
            for statement in TRIGGER_TAMPERING[state]:
                cur.execute(statement)
        assert _trigger_state(dbname) != expected or state == "no_op_function"

        api, port = _start_production(prod_env)
        try:
            rows = _audit_rows(dbname, "USER_CREDENTIAL_VERSION_TRIGGER_REPAIRED")
            assert len(rows) == 1, rows
            assert rows[0][1]["accounts_with_tokens_ended"] >= 1
            # The token issued before the repair is ended (it may have outlived a reset while the trigger was off).
            assert _request(port, "GET", "/me", token=token)[0] == 401
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            assert _request(port, "GET", "/me", token=token)[0] == 200
            # The repaired trigger works: a password reset ends the token.
            done = _run(["-m", "app.cli", "reset-password", "--email", SEED_ADMIN_EMAIL], prod_env,
                        stdin=_strong_password() + "\n")
            assert done.returncode == 0, done.stdout + done.stderr
            assert _request(port, "GET", "/me", token=token)[0] == 401
        finally:
            _stop(api)
        assert _trigger_state(dbname) == expected
        # The next start finds nothing to repair.
        api, port = _start_production(prod_env)
        _stop(api)
        assert len(_audit_rows(dbname, "USER_CREDENTIAL_VERSION_TRIGGER_REPAIRED")) == 1


@pytest.mark.parametrize("state", ["other_trigger", "replica_role"])
def test_q9_3_another_trigger_or_replica_role_refuses_the_production_start(state):
    with _scratch_database() as (dbname, db_password, url):
        admin_password = _strong_password()
        prod_env = _production_env(url, db_password, admin_password)
        api, port = _start_production(prod_env)
        _stop(api)
        with _connect(dbname).cursor() as cur:
            if state == "other_trigger":
                cur.execute(_NOOP_FUNCTION.format(name="users_undo"))
                cur.execute("CREATE TRIGGER zz_users_undo BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION "
                            "users_undo()")
            else:
                cur.execute(f'ALTER DATABASE "{dbname}" SET session_replication_role = replica')
        code, output = _refused_start(prod_env)
        _assert_clean_refusal(code, output)
        assert "credential_version trigger" in output
        assert ("zz_users_undo" in output) if state == "other_trigger" else ("session_replication_role" in output)
        assert admin_password not in output and db_password not in output
        rows = _audit_rows(dbname, "STARTUP_REFUSED_CREDENTIAL_TRIGGER_STATE")
        assert len(rows) == 1, rows
        # Development starts and only warns (the developer's own database).
        api = _start_api(_dev_env(url, admin_password), port := _free_port())
        try:
            _wait_until_healthy(api, port)
        finally:
            _stop(api)


# --- 3. Q9-4 ------------------------------------------------------------------------------------------------------
def _migrated(url: str, revision: str = "head") -> None:
    done = _run(["-m", "alembic", "upgrade", revision], _dev_env(url))
    assert done.returncode == 0, done.stderr[-2000:]


ALEMBIC_STATES = {
    # stamped at HEAD but the schema is the previous revision's (the provenance columns are missing)
    "head_without_columns": (PROVENANCE_REVISION, [f"UPDATE alembic_version SET version_num = '{HEAD}'"], HEAD),
    # stamped at the previous revision but HEAD's columns exist
    "previous_with_columns": ("head", [f"UPDATE alembic_version SET version_num = '{PROVENANCE_REVISION}'"],
                              "credential_env"),
    "unknown_revision": ("head", ["UPDATE alembic_version SET version_num = 'ffffffffffff'"], "ffffffffffff"),
    "two_rows": ("head", [f"INSERT INTO alembic_version (version_num) VALUES ('{PROVENANCE_REVISION}')"],
                 "more than one"),
}


@pytest.mark.parametrize("state", sorted(ALEMBIC_STATES))
def test_q9_4_an_abnormal_alembic_version_refuses_the_start_cleanly(state):
    revision, statements, needle = ALEMBIC_STATES[state]
    with _scratch_database() as (dbname, db_password, url):
        _migrated(url, revision)
        with _connect(dbname).cursor() as cur:
            for statement in statements:
                cur.execute(statement)
            cur.execute("SELECT version_num FROM alembic_version ORDER BY version_num")
            before = cur.fetchall()
        code, output = _refused_start(_production_env(url, db_password, _strong_password()))
        _assert_clean_refusal(code, output)
        assert "Refusing to start" in output and needle in output, output[-3000:]
        with _connect(dbname).cursor() as cur:
            cur.execute("SELECT version_num FROM alembic_version ORDER BY version_num")
            assert cur.fetchall() == before  # nothing was stamped or upgraded


def test_q9_4_an_empty_alembic_version_is_read_like_a_missing_one():
    with _scratch_database() as (dbname, db_password, url):
        _migrated(url, PROVENANCE_REVISION)
        with _connect(dbname).cursor() as cur:
            cur.execute("DELETE FROM alembic_version")
        admin_password = _strong_password()
        api, port = _start_production(_production_env(url, db_password, admin_password))
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            assert _request(port, "GET", "/me", token=token)[0] == 200
        finally:
            _stop(api)
        with _connect(dbname).cursor() as cur:
            cur.execute("SELECT version_num FROM alembic_version")
            assert cur.fetchall() == [(HEAD,)]


def test_q9_4_an_inconsistent_empty_alembic_version_refuses_the_start_cleanly():
    with _scratch_database() as (dbname, db_password, url):
        _migrated(url)
        with _connect(dbname).cursor() as cur:
            cur.execute("DELETE FROM alembic_version")
            cur.execute("DROP TABLE usage_event_request_keys")
        code, output = _refused_start(_production_env(url, db_password, _strong_password()))
        _assert_clean_refusal(code, output)
        assert "usage_event_request_keys" in output


# --- 4. Q9-5 ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("order", ["upper_first", "lower_first"])
def test_q9_5_app_env_set_twice_with_different_values_refuses_the_start(order):
    with _scratch_database() as (_dbname, db_password, url):
        env = _production_env(url, db_password, _strong_password())
        del env["APP_ENV"]
        pairs = [("APP_ENV", "production"), ("app_env", "development")]
        for key, value in (pairs if order == "upper_first" else pairs[::-1]):
            env[key] = value
        code, output = _refused_start(env)
        assert code == 1, output[-3000:]
        assert "Traceback" not in output
        assert "APP_ENV is set more than once with different values" in output
        # The same value twice is not a conflict.
        env["app_env"] = "production"
        api, port = _start_production(env)
        _stop(api)


# --- 5. Q9-6 ------------------------------------------------------------------------------------------------------
def test_q9_6_a_refused_start_writes_no_seed_admin_and_the_later_password_applies():
    with _scratch_database() as (dbname, db_password, url):
        _dev_init_db(url)  # the old seed admin keeps the public example password
        first_password = _strong_password()
        prod_env = _production_env(url, db_password, first_password)
        prod_env["DEFAULT_ADMIN_EMAIL"] = "ops-admin@example.com"
        code, output = _refused_start(prod_env)
        assert code == 1, output[-3000:]
        assert "Traceback" not in output and first_password not in output
        with _connect(dbname).cursor() as cur:
            cur.execute("SELECT count(*) FROM users WHERE lower(email) = 'ops-admin@example.com'")
            assert cur.fetchone()[0] == 0  # before round 4 the new seed admin was committed here
        assert len(_audit_rows(dbname, "STARTUP_REFUSED_PUBLIC_EXAMPLE_PASSWORD")) >= 1

        # The operator deals with the old admin and chooses another password; that one applies.
        _set_status(dbname, [SEED_ADMIN_EMAIL], "DISABLED")
        second_password = _strong_password()
        prod_env["DEFAULT_ADMIN_PASSWORD"] = second_password
        api, port = _start_production(prod_env)
        try:
            _admin_token(port, "ops-admin@example.com", second_password)
            assert _login(port, "ops-admin@example.com", first_password)[0] == 401
            assert _login(port, SEED_ADMIN_EMAIL, EXAMPLE_ADMIN_PASSWORD)[0] != 200
        finally:
            output = _stop_with_output(api)
        assert "changed in production" not in output


# --- 6. R9-5 ------------------------------------------------------------------------------------------------------
def _raw_post(port: int, path: str, raw: bytes):
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=raw,
                                     headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(errors="replace")


def test_r9_5_nul_and_lone_surrogates_get_422_and_no_password_is_logged():
    with _scratch_database() as (_dbname, db_password, url):
        admin_password = _strong_password()
        api, port = _start_production(_production_env(url, db_password, admin_password))
        markers = []
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            for bad in ("\\u0000", "\\ud800", "\\udfff", "\\u0007", "\\u007f", "\\u0085"):
                marker = f"Zt4-{secrets.token_hex(8)}-Leak"
                markers.append(marker)
                password = f'"{marker}{bad}tail"'
                for path, body in (
                    ("/auth/login", f'{{"email": "{SEED_ADMIN_EMAIL}", "password": {password}}}'),
                    ("/auth/register", '{"employee_no": "R95-1", "name": "R Nine", "email": "r95@example.com", '
                                       f'"password": {password}, "department_id": 1}}'),
                ):
                    code, text = _raw_post(port, path, body.encode())
                    assert code == 422, (path, bad, code, text)
                    assert marker not in text
                    assert "invalid_characters" in text or "password" in text
                body = {"employee_no": "R95-2", "name": "R Nine", "email": "r95b@example.com", "role": "EMPLOYEE",
                        "department_id": 1}
                raw = json.dumps(body)[:-1] + f', "password": {password}}}'
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/users", data=raw.encode(), method="POST",
                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
                try:
                    urllib.request.urlopen(request, timeout=20)
                    raise AssertionError("accepted")
                except urllib.error.HTTPError as exc:
                    assert exc.code == 422, exc.read()
            assert _request(port, "GET", "/healthz")[0] == 200
        finally:
            output = _stop_with_output(api)
        for marker in markers:
            assert marker not in output
        assert " 500 " not in output and "Traceback" not in output
