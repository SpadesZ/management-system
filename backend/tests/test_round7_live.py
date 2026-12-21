# File Path: backend/tests/test_round7_live.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.2
# Round 7 of the S1 follow-up (M0 audit round 11), on a real PostgreSQL:
#   1. V11-1, U11-2: the token of a login carries the credential_version read in the same SELECT as the verified
#      hash. Deterministic: a test-only entry point (tests/login_barrier_app.py) commits a password reset inside the
#      login, right after the hash verified or right after the login's attestation commit, for the accounts whose
#      login takes no row lock (already attested, or too short to be attested) and for one that writes its
#      attestation, in production and in development. The token must be refused after the reset. A login that read
#      the version again after verifying (the mutation the auditors made) issues a token that still works: this test
#      then fails (negative control in the round-7 notes).
#   2. U11-3: a stored password hash that is not bcrypt, or malformed, gets 401 with no token (before: HTTP 500 and a
#      traceback), is audited, and the log has no traceback. The account works again after the reset-password CLI.
# The environment of every API process is built here from the scratch database's own role, never from the caller's
# POSTGRES_PASSWORD (CI exports one).

import os
import secrets
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pytest
from jose import jwt

from tests.test_account_password_policy_live import (
    BACKEND_DIR,
    SEED_ADMIN_EMAIL,
    _FAST_BCRYPT,
    _connect,
    _dev_env,
    _error_code,
    _free_port,
    _login,
    _production_env,
    _request,
    _run,
    _scratch_database,
    _start_production,
    _stop,
    _strong_password,
    _wait_until_healthy,
)
from tests.test_admin_seed_production_live import DEPLOYMENT_START
from tests.test_round3_live import _stop_with_output
from tests.test_round5_live import _attestation, _length, _role_and_version
from tests.test_round6_live import _insert_production_account

pytestmark = pytest.mark.live


def _start_barrier_api(env: dict, *, email: str, new_hash: str, point: str, workdir: Path):
    env = {
        **env,
        "LOGIN_BARRIER_EMAIL": email,
        "LOGIN_BARRIER_NEW_HASH": new_hash,
        "LOGIN_BARRIER_POINT": point,
        "LOGIN_BARRIER_ARM_FILE": str(workdir / "arm"),
        "LOGIN_BARRIER_FIRED_FILE": str(workdir / "fired"),
    }
    port = _free_port()
    # M1 follow-up (MS-D131): the migration job first, then the API without the migrator's credentials
    api = subprocess.Popen(
        [sys.executable, "-c", DEPLOYMENT_START, str(port), "tests.login_barrier_app:app"],
        cwd=BACKEND_DIR,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    _wait_until_healthy(api, port)
    return api, port


def _version(dbname: str, email: str) -> int:
    return _role_and_version(dbname, email)[1]


# --- 1. the token's credential_version (V11-1, U11-2) --------------------------------------------------------------
CASES = {
    # mode, role, password length, attested before the raced login, barrier point
    "production_attested_employee": ("production", "EMPLOYEE", 20, True, "after_verify"),
    "production_short_employee": ("production", "EMPLOYEE", 13, False, "after_verify"),
    "production_attested_security": ("production", "SECURITY", 24, True, "after_verify"),
    "production_attestation_commit_security": ("production", "SECURITY", 20, False, "after_commit"),
    "production_attestation_commit_employee": ("production", "EMPLOYEE", 18, False, "after_commit"),
    "development_employee": ("development", "EMPLOYEE", 20, False, "after_verify"),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_a_reset_inside_a_login_leaves_no_token_valid_for_the_new_credentials(case):
    mode, role, length, attested_first, point = CASES[case]
    admin_password = _strong_password()
    old_password, new_password = _length(length), _length(20)
    email = f"barrier.{case.replace('_', '-')}@example.com"
    with _scratch_database() as (dbname, db_password, url), tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        env = (
            _production_env(url, db_password, admin_password)
            if mode == "production"
            else _dev_env(url, admin_password)
        )
        if mode == "development":
            env["POSTGRES_PASSWORD"] = db_password  # the scratch role's, not the caller's
        api, port = _start_barrier_api(env, email=email, new_hash=_FAST_BCRYPT.hash(new_password), point=point,
                                       workdir=workdir)
        try:
            _insert_production_account(dbname, email, old_password, role)
            if attested_first:
                code, body = _login(port, email, old_password)
                assert code == 200, body
                assert _attestation(dbname, email) is not None
            else:
                assert _attestation(dbname, email) is None
            before = _version(dbname, email)
            (workdir / "arm").write_text("1", encoding="utf-8")
            code, body = _login(port, email, old_password)
            fired = (workdir / "fired").read_text(encoding="utf-8").split()
            # The barrier ran inside this login, at the requested point, and the reset raised the version.
            assert fired[0] == point and int(fired[1]) == before and int(fired[2]) > before, (case, fired)
            assert _version(dbname, email) == int(fired[2])
            assert code == 200, (case, code, body)  # verified before the reset; it is what the token carries that counts
            token = body["access_token"]
            claims = jwt.get_unverified_claims(token)
            assert claims["cv"] == before, (case, claims["cv"], before)
            assert _request(port, "GET", "/me", token=token)[0] == 401, case
            # The old password no longer logs in; the new one does, and its token works.
            assert _login(port, email, old_password)[0] == 401
            code, body = _login(port, email, new_password)
            assert code == 200, body
            assert jwt.get_unverified_claims(body["access_token"])["cv"] == _version(dbname, email)
            assert _request(port, "GET", "/me", token=body["access_token"])[0] == 200
        finally:
            output = _stop_with_output(api)
        assert "Traceback" not in output, output[-3000:]


# --- 2. a stored hash that is not bcrypt (U11-3) --------------------------------------------------------------------
JUNK_HASHES = {
    "not_a_hash": "not-a-password-hash",
    "empty": "",
    "md5_crypt": "$1$abcdefgh$" + "A" * 22,
    "bcrypt_cut_short": "$2b$12$" + "A" * 30,
    "bcrypt_salt_only": "$2b$04$" + "a" * 22,
}


def _audit_reasons(dbname: str, user_id: int) -> list[str]:
    with _connect(dbname).cursor() as cur:
        cur.execute(
            "SELECT metadata_json FROM audit_logs WHERE action = 'AUTH_LOGIN_STORED_HASH_UNUSABLE' "
            "AND resource_id = %s ORDER BY id",
            (str(user_id),),
        )
        return [row[0]["reason"] for row in cur.fetchall()]


@pytest.mark.parametrize("mode", ["production", "development"])
def test_a_stored_hash_that_is_not_bcrypt_gets_401_audited_and_no_traceback(mode):
    admin_password = _strong_password()
    password = _length(20)
    with _scratch_database() as (dbname, db_password, url):
        if mode == "production":
            env = _production_env(url, db_password, admin_password)
        else:
            env = _dev_env(url, admin_password)
            env["POSTGRES_PASSWORD"] = db_password
        api, port = _start_production(env)
        try:
            expected = []
            for kind, junk in JUNK_HASHES.items():
                email = f"junk.{kind.replace('_', '-')}@example.com"
                user_id = _insert_production_account(dbname, email, password, "SECURITY")
                with _connect(dbname).cursor() as cur:
                    cur.execute("UPDATE users SET password_hash = %s WHERE id = %s", (junk, user_id))
                code, body = _login(port, email, password)
                assert code == 401 and _error_code(body) == "AUTH_INVALID_CREDENTIALS", (kind, code, body)
                assert "access_token" not in str(body)
                reasons = _audit_reasons(dbname, user_id)
                assert reasons == [
                    "missing" if kind == "empty" else "malformed" if kind.startswith("bcrypt_") else "unknown_scheme"
                ], (kind, reasons)
                expected.append((email, user_id))
            # The service keeps working, and an account with such a hash is repaired by the reset-password CLI.
            assert _login(port, SEED_ADMIN_EMAIL, admin_password)[0] == 200
            email, user_id = expected[0]
            new_password = _length(20)
            done = _run(["-m", "app.cli", "reset-password", "--email", email], env, stdin=new_password + "\n")
            assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
            code, body = _login(port, email, new_password)
            assert code == 200, body
            assert _request(port, "GET", "/me", token=body["access_token"])[0] == 200
        finally:
            output = _stop_with_output(api)
        assert "Traceback" not in output, output[-3000:]
        assert "UnknownHashError" not in output
        assert "the stored password hash cannot be verified" in output
        assert password not in output and password[:7] not in output
        for junk in JUNK_HASHES.values():
            if junk:
                assert junk not in output
