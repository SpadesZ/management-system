# File Path: backend/tests/test_round6_live.py
# Timestamp: 2026-12-19T02:00:00+08:00
# Version: v0.1
# Round 6 of the S1 root-cause fix (M0 audit round 10), on a real PostgreSQL in production mode:
#   1. T10-1, T10-2, T10-3: the administrator length counts what is shown (a musical symbol that NFC decomposes counts
#      once, blank characters count as none) at the production start, POST /users and the reset-password CLI; a
#      private-use character is refused for every role.
#   2. S10-1: a login with the old password that overlaps a password reset gets no token that works after the reset
#      (deterministic: the reset is held open in a transaction until the login waits for its row lock).
#   3. S10-3: a role change to ADMIN and a new 12-character password for the same account, sent together, never leave
#      an ADMIN whose password is not known to meet the rule (deterministic, as in 2).
#   4. T10-5 (mutant T-M24): after an upgrade cleared the seed admin's attestation, the production start writes it again
#      (no login needed, the account is not listed).

import secrets
import threading
import time
import uuid

import psycopg2
import pytest

from app.core.config import password_policy_issue

from tests.test_account_password_policy_live import (
    SEED_ADMIN_EMAIL,
    _FAST_BCRYPT,
    _admin_token,
    _connect,
    _connection_params,
    _error_code,
    _login,
    _production_env,
    _refused_start,
    _request,
    _run,
    _scratch_database,
    _start_production,
    _stop,
    _strong_password,
)
from tests.test_round3_live import _stop_with_output
from tests.test_round5_live import (
    _ALPHABET,
    RULE_WARNING,
    _attestation,
    _create,
    _length,
    _role_and_version,
    _user_id,
)

pytestmark = pytest.mark.live

MUSICAL_SYMBOL = chr(0x1D164)  # NFC: a base and two spacing marks; round 5 counted 3
HANGUL_FILLER = "\u3164"


def _random_text(n: int) -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(n))


def _passing_other_rules(build, role: str = "EMPLOYEE") -> str:
    """A value from build() that every rule but the administrator length accepts (random, never a real password).
    The administrator length is checked after every other rule, so a value another rule refuses would be refused for
    that rule's reason; such values are drawn again."""
    for _ in range(500):
        value = build()
        if password_policy_issue(value, role=role) is None:
            return value
    raise AssertionError("no generated value passed the other rules")


SHORT_VALUES = {
    "musical_symbol_15": lambda: _random_text(14) + MUSICAL_SYMBOL,  # 15 typed characters, round 5 counted 17
    "musical_symbols_12": lambda: _random_text(10) + MUSICAL_SYMBOL * 2,  # 12 typed characters, round 5 counted 16
    "hangul_filler_15": lambda: _random_text(15) + HANGUL_FILLER,  # 15 shown characters and an invisible filler
    "hangul_fillers_15": lambda: _random_text(15) + HANGUL_FILLER * 4,
    "blanks_15": lambda: _random_text(15) + "\u2800\u2028\u2029",  # Braille blank, line and paragraph separator
    "spaces_15": lambda: (lambda b: b[:7] + "  " + b[7:])(_random_text(15)),  # 15 characters and two spaces
}


def _locking_connection(dbname: str):
    params = _connection_params()
    conn = psycopg2.connect(dbname=dbname, **params)
    conn.autocommit = False
    return conn


def _waiting_backends(dbname: str) -> int:
    """Backends of this database that wait for a lock."""
    with _connect(dbname).cursor() as cur:
        cur.execute(
            "SELECT count(DISTINCT l.pid) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
            "WHERE NOT l.granted AND a.datname = %s",
            (dbname,),
        )
        return cur.fetchone()[0]


def _wait_for_waiters(dbname: str, count: int, threads: list[threading.Thread], timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _waiting_backends(dbname) >= count:
            return
        if not any(thread.is_alive() for thread in threads):
            return  # the requests did not wait (the assertions below then decide)
        time.sleep(0.05)
    raise AssertionError(f"fewer than {count} requests waited for the row lock")


def _in_thread(results: dict, key: str, function, *args, **kwargs) -> threading.Thread:
    def run():
        results[key] = function(*args, **kwargs)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def _insert_production_account(dbname: str, email: str, password: str, role: str) -> int:
    """An account as the previous release leaves it after the upgrade: set in production, no attestation."""
    with _connect(dbname).cursor() as cur:
        cur.execute(
            "INSERT INTO users (employee_no, name, email, password_hash, department_id, role, status, credential_env, "
            "credential_policy_version) SELECT %s, 'Race Account', %s, %s, min(id), %s, 'ACTIVE', 'production', 5 "
            "FROM departments RETURNING id",
            (f"R6-{uuid.uuid4().hex[:10]}", email, _FAST_BCRYPT.hash(password), role),
        )
        return cur.fetchone()[0]


# --- 1. what counts ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["musical_symbol_15", "musical_symbols_12", "hangul_filler_15", "spaces_15"])
def test_default_admin_password_short_in_shown_characters_stops_the_production_start(kind):
    value = _passing_other_rules(SHORT_VALUES[kind])
    assert password_policy_issue(value, role="ADMIN") == "admin_min_length", kind
    with _scratch_database() as (dbname, db_password, url):
        code, output = _refused_start(_production_env(url, db_password, value))
        assert code == 1, output[-3000:]
        assert "Traceback" not in output
        assert "DEFAULT_ADMIN_PASSWORD is an administrator password and must be at least 16 characters" in output
        assert value not in output and value[:7] not in output


def test_the_api_and_the_cli_count_shown_characters_and_refuse_private_use_characters():
    admin_password = _strong_password()
    with _scratch_database() as (dbname, db_password, url):
        env = _production_env(url, db_password, admin_password)
        api, port = _start_production(env)
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            for kind in ("musical_symbol_15", "musical_symbols_12", "hangul_fillers_15", "blanks_15"):
                value = _passing_other_rules(SHORT_VALUES[kind])
                code, body = _create(port, token, email=f"a{uuid.uuid4().hex[:8]}@example.com", password=value,
                                     role="ADMIN")
                assert code == 422 and body["detail"]["reason"] == "admin_min_length", (kind, body)
            # 16 typed characters, one of them the musical symbol: accepted, recorded, signs in.
            good = _passing_other_rules(lambda: _random_text(15) + MUSICAL_SYMBOL, role="ADMIN")
            code, body = _create(port, token, email="music.admin@example.com", password=good, role="ADMIN")
            assert code == 200, body
            assert _attestation(dbname, "music.admin@example.com") is not None
            assert _request(port, "GET", "/me", token=_admin_token(port, "music.admin@example.com", good))[0] == 200
            # A private-use or unassigned character: refused for every role by the request schema (HTTP 422, the
            # value is not echoed), also at the login.
            for role, char in (("ADMIN", "\ue000"), ("EMPLOYEE", "\ue000"), ("EMPLOYEE", "\u0378")):
                value = _length(20) + char
                code, body = _create(port, token, email=f"p{uuid.uuid4().hex[:8]}@example.com", password=value,
                                     role=role)
                assert code == 422, body
                assert "unassigned or private-use" in str(body) and value not in str(body), body
            code, body = _login(port, SEED_ADMIN_EMAIL, admin_password + "\ue000")
            assert code == 422 and admin_password not in str(body), body
            # The CLI, production settings.
            done = _run(["-m", "app.cli", "reset-password", "--email", "music.admin@example.com"], env,
                        stdin=_passing_other_rules(SHORT_VALUES["musical_symbol_15"]) + "\n")
            assert done.returncode == 1 and "admin_min_length" in done.stderr, done.stderr
            assert _admin_token(port, "music.admin@example.com", good)
        finally:
            _stop(api)


# --- 2. login and reset at the same time (S10-1) -----------------------------------------------------------------------
@pytest.mark.parametrize("role", ["EMPLOYEE", "SECURITY", "ADMIN"])
def test_a_login_with_the_old_password_during_a_reset_gets_no_token_valid_after_it(role):
    admin_password = _strong_password()
    with _scratch_database() as (dbname, db_password, url):
        env = _production_env(url, db_password, admin_password)
        api, port = _start_production(env)
        try:
            old_password, new_password = _length(20), _length(20)
            email = f"race.{role.lower()}@example.com"
            user_id = _insert_production_account(dbname, email, old_password, role)
            assert _attestation(dbname, email) is None  # the login will write it
            reset = _locking_connection(dbname)
            try:
                with reset.cursor() as cur:  # the reset, held open: it has the row lock
                    cur.execute("UPDATE users SET password_hash = %s WHERE id = %s",
                                (_FAST_BCRYPT.hash(new_password), user_id))
                results: dict = {}
                login = _in_thread(results, "login", _login, port, email, old_password)
                _wait_for_waiters(dbname, 1, [login])
                reset.commit()
            finally:
                reset.close()
            login.join(timeout=60)
            code, body = results["login"]
            if code == 200:  # a token for the old password must not outlive the reset
                assert _request(port, "GET", "/me", token=body["access_token"])[0] == 401, role
            assert code == 401 and _error_code(body) == "AUTH_INVALID_CREDENTIALS", (role, code, body)
            assert _attestation(dbname, email) is None
            # The new password works and is recorded.
            assert _request(port, "GET", "/me", token=_admin_token(port, email, new_password))[0] == 200
            assert _attestation(dbname, email) is not None
            assert _login(port, email, old_password)[0] == 401
        finally:
            _stop(api)


def test_a_login_that_does_not_overlap_a_reset_keeps_working():
    """The token is bound to the version read with the verified hash; with no concurrent change it is the current one."""
    admin_password = _strong_password()
    with _scratch_database() as (dbname, db_password, url):
        api, port = _start_production(_production_env(url, db_password, admin_password))
        try:
            password = _length(20)
            _insert_production_account(dbname, "calm@example.com", password, "SECURITY")
            token = _admin_token(port, "calm@example.com", password)
            assert _request(port, "GET", "/me", token=token)[0] == 200
            assert _attestation(dbname, "calm@example.com") is not None
            with _connect(dbname).cursor() as cur:
                cur.execute("UPDATE users SET password_hash = %s WHERE email = 'calm@example.com'",
                            (_FAST_BCRYPT.hash(_length(20)),))
            assert _request(port, "GET", "/me", token=token)[0] == 401
        finally:
            _stop(api)


# --- 3. role change and password change at the same time (S10-3) -------------------------------------------------------
def test_a_role_change_to_admin_and_a_short_password_sent_together_never_leave_a_short_admin():
    admin_password = _strong_password()
    with _scratch_database() as (dbname, db_password, url):
        env = _production_env(url, db_password, admin_password)
        api, port = _start_production(env)
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            outcomes = []
            for attempt in range(3):
                email = f"promote.{attempt}@example.com"
                long_password, short = _length(20), _length(12)
                assert _create(port, token, email=email, password=long_password, role="EMPLOYEE")[0] == 200
                assert _attestation(dbname, email) is not None  # a promotion without a new password is allowed
                target = _user_id(dbname, email)
                holder = _locking_connection(dbname)
                try:
                    with holder.cursor() as cur:  # holds the row so both requests reach it before either commits
                        cur.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (target,))
                    results: dict = {}
                    threads = [
                        _in_thread(results, "role", _request, port, "PATCH", f"/users/{target}", token=token,
                                   body={"role": "ADMIN"}),
                        _in_thread(results, "password", _request, port, "PATCH", f"/users/{target}", token=token,
                                   body={"password": short}),
                    ]
                    _wait_for_waiters(dbname, 2, threads)
                    holder.commit()
                finally:
                    holder.close()
                for thread in threads:
                    thread.join(timeout=60)
                role, _version = _role_and_version(dbname, email)
                statuses = sorted((results["role"][0], results["password"][0]))
                outcomes.append((role, statuses))
                # The invariant: never ADMIN with a password not known to meet the administrator rule.
                if role == "ADMIN":
                    assert _attestation(dbname, email) is not None, results
                # One of the two is refused (whichever comes second), with the rule named.
                assert statuses == [200, 422], results
                refused = results["role"] if results["role"][0] == 422 else results["password"]
                assert refused[1]["detail"]["reason"] in ("admin_rule_not_verified", "admin_min_length"), refused
                if role == "ADMIN":
                    assert _login(port, email, short)[0] == 401
                    assert _request(port, "GET", "/me", token=_admin_token(port, email, long_password))[0] == 200
                else:
                    assert _request(port, "GET", "/me", token=_admin_token(port, email, short))[0] == 200
            assert outcomes
        finally:
            _stop(api)


def test_a_role_change_to_admin_and_a_short_password_from_the_cli_sent_together_never_leave_a_short_admin():
    """The reset-password CLI locks the row as PATCH does: it reads the role the account has when it writes."""
    admin_password = _strong_password()
    with _scratch_database() as (dbname, db_password, url):
        env = _production_env(url, db_password, admin_password)
        api, port = _start_production(env)
        try:
            token = _admin_token(port, SEED_ADMIN_EMAIL, admin_password)
            email, long_password, short = "promote.cli@example.com", _length(20), _length(12)
            assert _create(port, token, email=email, password=long_password, role="EMPLOYEE")[0] == 200
            target = _user_id(dbname, email)
            holder = _locking_connection(dbname)
            try:
                with holder.cursor() as cur:
                    cur.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (target,))
                results: dict = {}
                patch = _in_thread(results, "role", _request, port, "PATCH", f"/users/{target}", token=token,
                                   body={"role": "ADMIN"})
                _wait_for_waiters(dbname, 1, [patch])  # the role change waits first, so it gets the row first
                cli = _in_thread(results, "cli", _run, ["-m", "app.cli", "reset-password", "--email", email], env,
                                 stdin=short + "\n")
                _wait_for_waiters(dbname, 2, [patch, cli])
                holder.commit()
            finally:
                holder.close()
            patch.join(timeout=60)
            cli.join(timeout=120)
            assert results["role"][0] == 200, results["role"]
            assert _role_and_version(dbname, email)[0] == "ADMIN"
            done = results["cli"]
            assert done.returncode == 1 and "admin_min_length" in done.stderr, (done.returncode, done.stderr[-2000:])
            assert _attestation(dbname, email) is not None
            assert _login(port, email, short)[0] == 401
            assert _request(port, "GET", "/me", token=_admin_token(port, email, long_password))[0] == 200
        finally:
            _stop(api)


# --- 4. the start records the seed admin again (T-M24) -----------------------------------------------------------------
def test_the_production_start_records_the_seed_admin_again_after_an_upgrade_cleared_it():
    admin_password = _strong_password()
    with _scratch_database() as (dbname, db_password, url):
        env = _production_env(url, db_password, admin_password)
        api, port = _start_production(env)
        _stop(api)
        with _connect(dbname).cursor() as cur:  # the state after an upgrade that ends round-5 attestations
            cur.execute("UPDATE users SET admin_rule_attestation = NULL WHERE email = %s", (SEED_ADMIN_EMAIL,))
        version_before = _role_and_version(dbname, SEED_ADMIN_EMAIL)[1]
        api, port = _start_production(env)
        try:
            # Written by the start itself, before any login, without changing the credential version.
            assert _attestation(dbname, SEED_ADMIN_EMAIL) is not None
            assert _role_and_version(dbname, SEED_ADMIN_EMAIL)[1] == version_before
        finally:
            output = _stop_with_output(api)
        listed = [line.strip() for line in output.splitlines() if line.startswith("  - ") and "(ADMIN)" in line]
        assert SEED_ADMIN_EMAIL not in " ".join(listed)
        assert RULE_WARNING not in output
