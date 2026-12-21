# File Path: backend/tests/test_admin_seed_production_live.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.3
# MS-D52 regression test on a real PostgreSQL (repair cycle 5, audit J N1). A database first used in
# development holds the seed admin with the public example password. Starting the API in production mode
# with strong settings must not leave that password working:
#   1. another active ADMIN account with the example password -> the API refuses to start, exit code 1,
#      the account is named, no traceback;
#   2. only the seed admin has it -> the API starts, the configured DEFAULT_ADMIN_PASSWORD logs in (200)
#      and the example password is refused (401).
# The test makes its own database and login role (the configured user must be allowed to CREATE DATABASE
# and CREATE ROLE, as in CI and compose) and drops both.

import base64
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import psycopg2
import pytest
from psycopg2 import sql

pytestmark = pytest.mark.live

BACKEND_DIR = Path(__file__).resolve().parents[1]
EXTENSIONS_SQL = BACKEND_DIR.parent / "infra" / "postgres-init" / "001_extensions.sql"
EXAMPLE_ADMIN_PASSWORD = "ChangeThisPassword!"
SEED_ADMIN_EMAIL = "admin@example.com"


def _connection_params() -> dict:
    host = os.getenv("POSTGRES_HOST", "localhost")
    if host in {"postgres", "db", "postgresql"}:
        host = "localhost"
    return {
        "host": host,
        "port": int(os.getenv("POSTGRES_PORT", "5432")),
        "user": os.getenv("POSTGRES_USER", "llm_finops"),
        "password": os.getenv("POSTGRES_PASSWORD", "llm_finops"),
    }


def _connect(dbname: str, **overrides):
    params = {**_connection_params(), **overrides}
    conn = psycopg2.connect(dbname=dbname, **params)
    conn.autocommit = True
    return conn


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# M1 S4: production-like starts need runtime logins in ms_app and ms_worker (APP_DATABASE_URL, WORKER_DATABASE_URL;
# SAI P6.10, app/db/runtime_roles.py). One pair per test process, created on first use and dropped at exit.
_RUNTIME_LOGINS: dict[str, tuple[str, str]] = {}
RUNTIME_URL_VARS = {"APP_DATABASE_URL", "WORKER_DATABASE_URL"}


def _runtime_logins() -> dict[str, tuple[str, str]]:
    if not _RUNTIME_LOGINS:
        import atexit

        suffix = f"{os.getpid()}_{uuid.uuid4().hex[:6]}"
        admin = _connect(os.getenv("POSTGRES_DB", "llm_finops"))
        with admin.cursor() as cur:
            for group in ("ms_app", "ms_worker"):
                login, password = f"{group}_t{suffix}", f"Rq8-{secrets.token_hex(12)}-Wm"
                cur.execute(
                    sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s IN ROLE {}").format(
                        sql.Identifier(login), sql.Identifier(group)
                    ),
                    (password,),
                )
                _RUNTIME_LOGINS[group] = (login, password)
        admin.close()

        def _drop() -> None:
            try:
                conn = _connect(os.getenv("POSTGRES_DB", "llm_finops"))
                with conn.cursor() as cur:
                    for login, _password in _RUNTIME_LOGINS.values():
                        cur.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(login)))
                conn.close()
            except Exception:  # noqa: BLE001 - best effort at interpreter exit
                pass

        atexit.register(_drop)
    return _RUNTIME_LOGINS


def _runtime_urls(database_url: str) -> dict:
    """APP_DATABASE_URL and WORKER_DATABASE_URL for the database of database_url."""
    from sqlalchemy.engine import make_url

    url = make_url(database_url)
    logins = _runtime_logins()
    return {
        name: url.set(username=logins[group][0], password=logins[group][1]).render_as_string(hide_password=False)
        for name, group in (("APP_DATABASE_URL", "ms_app"), ("WORKER_DATABASE_URL", "ms_worker"))
    }


def _base_env(database_url: str) -> dict:
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in {"DATABASE_URL", "APP_ENV"} | RUNTIME_URL_VARS
    }
    env.update({"DATABASE_URL": database_url, "PYTHONPATH": str(BACKEND_DIR), "DEFAULT_ADMIN_EMAIL": SEED_ADMIN_EMAIL})
    return env


def _production_env(database_url: str, db_password: str, admin_password: str) -> dict:
    env = _base_env(database_url)
    env.update(
        {
            "APP_ENV": "production",
            "DEBUG": "false",
            "JWT_SECRET_KEY": secrets.token_urlsafe(48),
            "MASTER_ENCRYPTION_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode(),
            "DEFAULT_ADMIN_PASSWORD": admin_password,
            "POSTGRES_PASSWORD": db_password,
            "CORS_ALLOWED_ORIGINS": "https://finops.example.com",
            **_runtime_urls(database_url),
            # M1 slice S2 (MS-D36): production requires a Redis password in REDIS_URL. Same host as the test Redis;
            # these tests never reach Redis (no gateway call), so the password is not checked by the server.
            "REDIS_URL": _production_redis_url(),
        }
    )
    return env


def _production_redis_url() -> str:
    current = urllib.parse.urlsplit(os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0"))
    host = current.hostname or "127.0.0.1"
    port = current.port or 6379
    return f"redis://:Rk7-{secrets.token_urlsafe(18)}@{host}:{port}/0"


# M1 follow-up (MS-D131, SAI P6.10): the API no longer migrates or seeds; a start of the system is the migration job
# (python -m app.migrate, with DATABASE_URL) followed by the API, which outside development gets neither
# DATABASE_URL nor POSTGRES_PASSWORD (it refuses to start with them), only APP_DATABASE_URL. Docker Compose does the
# same (service "migrate", then "backend"). _start_api runs both as one process: when the job refuses, its exit code
# and output are the start's, as they were when the API ran the same steps itself.
MIGRATOR_ONLY_VARS = ("DATABASE_URL", "POSTGRES_PASSWORD")
DEPLOYMENT_START = """
import os, subprocess, sys
job = subprocess.run([sys.executable, "-m", "app.migrate"])
if job.returncode != 0:
    sys.exit(job.returncode)
env = dict(os.environ)
if env.get("APP_ENV", "").strip().lower() not in {"development", "dev", "local", "test"}:
    for name in list(env):
        if name.upper() in {MIGRATOR_ONLY}:
            del env[name]
app = sys.argv[2] if len(sys.argv) > 2 else "app.main:app"
os.execve(sys.executable, [sys.executable, "-m", "uvicorn", app, "--host", "127.0.0.1", "--port", sys.argv[1]], env)
""".replace("{MIGRATOR_ONLY}", repr(set(MIGRATOR_ONLY_VARS)))


def _start_api(env: dict, port: int, *, migrate: bool = True) -> subprocess.Popen:
    """The migration job, then the API (migrate=False: the API alone, on a database migrated before)."""
    if migrate:
        args = [sys.executable, "-c", DEPLOYMENT_START, str(port)]
    else:
        args = [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)]
    return subprocess.Popen(
        args,
        cwd=BACKEND_DIR,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _login(port: int, email: str, password: str) -> int:
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/auth/login",
        data=json.dumps({"email": email, "password": password}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


def _wait_until_healthy(api: subprocess.Popen, port: int, timeout: float = 120) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if api.poll() is not None:
            raise AssertionError(f"API exited with {api.returncode}: {api.stdout.read()[-3000:]}")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2):
                return
        except OSError:
            time.sleep(1)
    raise AssertionError("API did not become healthy")


def test_production_start_never_keeps_the_public_admin_password():
    base_db = os.getenv("POSTGRES_DB", "llm_finops")
    suffix = uuid.uuid4().hex[:12]
    test_db = f"kd_seed_{suffix}"
    role = f"kd_seed_role_{suffix}"
    role_password = f"Kq7-{secrets.token_hex(12)}-Vx"
    admin_password = f"Zt4-{secrets.token_hex(10)}-Pm"
    params = _connection_params()

    admin = _connect(base_db)
    try:
        with admin.cursor() as cur:
            cur.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s").format(sql.Identifier(role)), (role_password,))
            cur.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(test_db), sql.Identifier(role)))
        with _connect(test_db).cursor() as cur:
            cur.execute(EXTENSIONS_SQL.read_text(encoding="utf-8"))
            cur.execute(sql.SQL("ALTER SCHEMA public OWNER TO {}").format(sql.Identifier(role)))

        database_url = f"postgresql+psycopg2://{role}:{role_password}@{params['host']}:{params['port']}/{test_db}"

        # Development run: seeds admin@example.com with the public example password.
        dev_env = _base_env(database_url)
        dev_env.update({"APP_ENV": "development", "DEFAULT_ADMIN_PASSWORD": EXAMPLE_ADMIN_PASSWORD})
        seeded = subprocess.run(
            [sys.executable, "-m", "app.migrate"],
            cwd=BACKEND_DIR, env=dev_env, capture_output=True, text=True, timeout=300,
        )
        assert seeded.returncode == 0, seeded.stdout[-2000:] + seeded.stderr[-2000:]

        # A second ADMIN account that also has the example password (copied hash).
        with _connect(test_db).cursor() as cur:
            cur.execute(
                "INSERT INTO users (employee_no, name, email, password_hash, department_id, role, status) "
                "SELECT 'ADMIN0002', 'Second admin', 'second-admin@example.com', password_hash, department_id, "
                "'ADMIN', 'ACTIVE' FROM users WHERE email = %s",
                (SEED_ADMIN_EMAIL,),
            )

        prod_env = _production_env(database_url, role_password, admin_password)

        port = _free_port()
        refused = _start_api(prod_env, port)
        try:
            output = refused.communicate(timeout=180)[0]
        finally:
            refused.kill()
        assert refused.returncode == 1, output[-3000:]
        assert "still use the public example password" in output
        assert "second-admin@example.com" in output
        assert "Traceback" not in output
        assert role_password not in output and admin_password not in output

        with _connect(test_db).cursor() as cur:
            cur.execute("UPDATE users SET status = 'DISABLED' WHERE email = 'second-admin@example.com'")

        port = _free_port()
        api = _start_api(prod_env, port)
        try:
            _wait_until_healthy(api, port)
            assert _login(port, SEED_ADMIN_EMAIL, admin_password) == 200
            assert _login(port, SEED_ADMIN_EMAIL, EXAMPLE_ADMIN_PASSWORD) == 401
        finally:
            api.terminate()
            try:
                api.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                api.kill()
    finally:
        with admin.cursor() as cur:
            cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(test_db)))
            cur.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
        admin.close()


def test_a_production_api_started_without_a_successful_migration_job_is_still_refused():
    """M1 follow-up (MS-D131): the seed runs only in the migration job now. An operator who starts the API although
    the job was refused (or never ran in production) does not get an API that serves an account with the public
    example password: the API repeats the seed's refusals with its runtime login (app.db.seed.verify_account_safety),
    and it is never given DATABASE_URL."""
    base_db = os.getenv("POSTGRES_DB", "llm_finops")
    suffix = uuid.uuid4().hex[:12]
    test_db = f"kd_seedrt_{suffix}"
    role = f"kd_seedrt_role_{suffix}"
    role_password = f"Kq7-{secrets.token_hex(12)}-Vx"
    admin_password = f"Zt4-{secrets.token_hex(10)}-Pm"
    params = _connection_params()
    admin = _connect(base_db)
    try:
        with admin.cursor() as cur:
            cur.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s").format(sql.Identifier(role)), (role_password,))
            cur.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(test_db), sql.Identifier(role)))
        with _connect(test_db).cursor() as cur:
            cur.execute(EXTENSIONS_SQL.read_text(encoding="utf-8"))
            cur.execute(sql.SQL("ALTER SCHEMA public OWNER TO {}").format(sql.Identifier(role)))
        database_url = f"postgresql+psycopg2://{role}:{role_password}@{params['host']}:{params['port']}/{test_db}"
        dev_env = _base_env(database_url)
        dev_env.update({"APP_ENV": "development", "DEFAULT_ADMIN_PASSWORD": EXAMPLE_ADMIN_PASSWORD})
        seeded = subprocess.run([sys.executable, "-m", "app.migrate"], cwd=BACKEND_DIR, env=dev_env,
                                capture_output=True, text=True, timeout=300)
        assert seeded.returncode == 0, seeded.stdout[-2000:] + seeded.stderr[-2000:]

        runtime_env = _production_env(database_url, role_password, admin_password)
        for name in MIGRATOR_ONLY_VARS:
            runtime_env.pop(name, None)
        port = _free_port()
        refused = _start_api(runtime_env, port, migrate=False)
        try:
            output = refused.communicate(timeout=180)[0]
        finally:
            refused.kill()
        assert refused.returncode == 1, output[-3000:]
        assert "still use the public example password" in output and SEED_ADMIN_EMAIL in output
        assert "Traceback" not in output and "Running upgrade" not in output
        assert role_password not in output and admin_password not in output
        with _connect(test_db).cursor() as cur:
            cur.execute("SELECT count(*) FROM audit_logs WHERE action = 'STARTUP_REFUSED_PUBLIC_EXAMPLE_PASSWORD'")
            assert cur.fetchone()[0] == 1

        # the production migration job replaces the seed admin's example password; then the API starts alone
        job = subprocess.run([sys.executable, "-m", "app.migrate"], cwd=BACKEND_DIR,
                             env=_production_env(database_url, role_password, admin_password),
                             capture_output=True, text=True, timeout=300)
        assert job.returncode == 0, job.stdout[-2000:] + job.stderr[-2000:]
        port = _free_port()
        api = _start_api(runtime_env, port, migrate=False)
        try:
            _wait_until_healthy(api, port)
            assert _login(port, SEED_ADMIN_EMAIL, admin_password) == 200
            assert _login(port, SEED_ADMIN_EMAIL, EXAMPLE_ADMIN_PASSWORD) == 401
        finally:
            api.terminate()
            try:
                api.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                api.kill()

        # the same API given the migrator's credentials does not start
        given = _production_env(database_url, role_password, admin_password)
        port = _free_port()
        refused = _start_api(given, port, migrate=False)
        try:
            output = refused.communicate(timeout=180)[0]
        finally:
            refused.kill()
        assert refused.returncode == 1
        assert "DATABASE_URL and POSTGRES_PASSWORD must not be set for the api" in output
        assert role_password not in output
    finally:
        with admin.cursor() as cur:
            cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(test_db)))
            cur.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
