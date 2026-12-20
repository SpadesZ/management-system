# File Path: backend/tests/test_m1_runtime_roles_live.py
# Timestamp: 2026-12-20T22:00:00+08:00
# Version: v0.1
# M1 S4: a production-like start refuses a runtime database connection that could leave row-level security, and
# refuses a second tenant. SAI-MS v1.2.0-rc.3 appendix P P6.10 "database roles" (ms_app for the API, ms_worker for
# the worker, both NOBYPASSRLS and owning nothing), MS-BE-010, SAI 20.2 SI-3 (no second tenant before MS-BE-031
# and the cross-tenant tests pass). The table owner here is a non-superuser login, as in a real deployment.

import base64
import os
import secrets
import urllib.parse
import uuid

import pytest
from psycopg2 import sql
from sqlalchemy.engine import URL

from tests import m1_tenant_fixtures as fx

pytestmark = pytest.mark.live

START_API_CHECK = "from app.db.init_db import init_db; init_db()"
START_WORKER_CHECK = "from app.db.init_db import init_db; init_db(runtime='worker')"


def _url(login: str, password: str, dbname: str) -> str:
    p = fx.connection_params()
    return URL.create("postgresql+psycopg2", username=login, password=password, host=p["host"], port=p["port"],
                      database=dbname).render_as_string(hide_password=False)


@pytest.fixture(scope="module")
def deployment():
    """A database owned by a non-superuser migrator, migrated and seeded once in development, plus logins."""
    suffix = uuid.uuid4().hex[:10]
    owner, owner_pw = f"m1rr_owner_{suffix}", f"Ow7-{secrets.token_hex(12)}-Qz"
    dbname = f"m1rr_{suffix}"
    base = fx.connect(os.getenv("POSTGRES_DB", "llm_finops"))
    created: list[str] = []
    with base.cursor() as cur:
        # the four group roles are cluster objects; a non-superuser migrator may not create them (e1a4c7d2b901
        # refuses then), so the cluster administrator creates them first, as the runbook says
        cur.execute("""
            DO $$
            DECLARE r text;
            BEGIN
                FOREACH r IN ARRAY ARRAY['ms_app', 'ms_worker', 'ms_maintenance', 'ms_platform'] LOOP
                    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                        EXECUTE format('CREATE ROLE %I NOLOGIN NOSUPERUSER NOBYPASSRLS', r);
                    END IF;
                END LOOP;
            END $$""")
        cur.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s").format(sql.Identifier(owner)), (owner_pw,))
        created.append(owner)
        cur.execute(sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8' TEMPLATE template0").format(
            sql.Identifier(dbname), sql.Identifier(owner)))
    with fx.connect(dbname).cursor() as cur:
        cur.execute(fx.EXTENSIONS_SQL.read_text(encoding="utf-8"))
        cur.execute(sql.SQL("ALTER SCHEMA public OWNER TO {}").format(sql.Identifier(owner)))
    logins: dict[str, tuple[str, str]] = {}

    def login(name: str, clause: str) -> tuple[str, str]:
        role, password = f"m1rr_{name}_{suffix}", f"Lg5-{secrets.token_hex(12)}-Hn"
        with base.cursor() as cur:
            cur.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s " + clause).format(sql.Identifier(role)),
                        (password,))
        created.append(role)
        logins[name] = (role, password)
        return role, password

    try:
        seeded = fx.run_python(["-c", START_API_CHECK],
                               fx.dev_env(_url(owner, owner_pw, dbname), DEFAULT_ADMIN_PASSWORD="ChangeThisPassword!"))
        assert seeded.returncode == 0, seeded.stdout[-2000:] + seeded.stderr[-2000:]
        login("app", "IN ROLE ms_app")
        login("worker", "IN ROLE ms_worker")
        login("bypass", "BYPASSRLS IN ROLE ms_app")
        login("super", "SUPERUSER")
        login("ownermember", "IN ROLE ms_app, " + owner)  # can use the owner's privileges (RESET ROLE)
        yield {"db": dbname, "owner": (owner, owner_pw), "logins": logins}
    finally:
        with base.cursor() as cur:
            cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(dbname)))
            for role in reversed(created):
                cur.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
        base.close()


def _production_redis_url() -> str:
    current = urllib.parse.urlsplit(os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0"))
    return f"redis://:Rk7-{secrets.token_urlsafe(18)}@{current.hostname or '127.0.0.1'}:{current.port or 6379}/0"


def _production(deployment, **runtime) -> dict:
    owner, owner_pw = deployment["owner"]
    env = fx.dev_env(_url(owner, owner_pw, deployment["db"]))
    env.update({
        "APP_ENV": "production", "DEBUG": "false", "JWT_SECRET_KEY": secrets.token_urlsafe(48),
        "MASTER_ENCRYPTION_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode(),
        "DEFAULT_ADMIN_PASSWORD": f"Zt4-{secrets.token_hex(10)}-Pm", "POSTGRES_PASSWORD": owner_pw,
        "CORS_ALLOWED_ORIGINS": "https://finops.example.com",
        # M1 S2 (MS-D36): production requires a Redis password in REDIS_URL. Same host as the test Redis; these
        # start checks never reach Redis, so the generated password is not checked by the server.
        "REDIS_URL": _production_redis_url(),
    })
    for key in ("APP_DATABASE_URL", "WORKER_DATABASE_URL"):
        env.pop(key, None)
    env.update(runtime)
    return env


def _urls(deployment, app: str | None = "app", worker: str | None = "worker") -> dict:
    out = {}
    if app:
        out["APP_DATABASE_URL"] = _url(*deployment["logins"][app], deployment["db"])
    if worker:
        out["WORKER_DATABASE_URL"] = _url(*deployment["logins"][worker], deployment["db"])
    return out


def _start(deployment, script: str, **runtime):
    return fx.run_python(["-c", script], _production(deployment, **runtime), timeout=300)


def test_production_start_with_separate_runtime_logins_succeeds(deployment):
    for script in (START_API_CHECK, START_WORKER_CHECK):
        result = _start(deployment, script, **_urls(deployment))
        assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
        assert "not isolated" not in result.stderr


@pytest.mark.parametrize(
    ("script", "urls", "expected"),
    [
        (START_API_CHECK, {"app": None}, "APP_DATABASE_URL is not set"),
        (START_WORKER_CHECK, {"worker": None}, "WORKER_DATABASE_URL is not set"),
        (START_API_CHECK, {"app": "super"}, "the runtime login is a superuser"),
        (START_API_CHECK, {"app": "bypass"}, "the runtime login has BYPASSRLS"),
        (START_API_CHECK, {"app": "ownermember"}, "can use an owner's privileges"),
        (START_WORKER_CHECK, {"worker": "app"}, "runs as"),  # an ms_app login cannot become ms_worker
        (START_API_CHECK, {"app": "worker"}, "runs as"),
    ],
)
def test_production_start_refuses_a_runtime_login_that_could_leave_row_level_security(deployment, script, urls,
                                                                                       expected):
    chosen = {"app": "app", "worker": "worker", **urls}
    result = _start(deployment, script, **_urls(deployment, chosen["app"], chosen["worker"]))
    assert result.returncode != 0, result.stdout[-2000:] + result.stderr[-2000:]
    assert "Refusing to start" in result.stderr and expected in result.stderr, result.stderr[-2000:]
    for _login, password in deployment["logins"].values():
        assert password not in result.stdout + result.stderr


def test_production_start_with_the_owner_as_runtime_login_is_refused(deployment):
    owner, owner_pw = deployment["owner"]
    result = _start(deployment, START_API_CHECK, APP_DATABASE_URL=_url(owner, owner_pw, deployment["db"]),
                    WORKER_DATABASE_URL=_url(*deployment["logins"]["worker"], deployment["db"]))
    assert result.returncode != 0
    assert "Refusing to start" in result.stderr and "owns tables" in result.stderr, result.stderr[-2000:]


def test_production_start_refuses_a_second_tenant_and_a_missing_deployment_tenant(deployment):
    """SAI 20.2 SI-3: no second tenant may exist until MS-BE-031 and the cross-tenant tests pass."""
    second = "6d5f1c0e-3a1b-4c8e-9f00-0000000000c3"
    conn = fx.connect(deployment["db"])
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Second tenant')", (second,))
        result = _start(deployment, START_API_CHECK, **_urls(deployment))
        assert result.returncode != 0
        assert "Refusing to start" in result.stderr and "2 tenants exist" in result.stderr, result.stderr[-2000:]
        result = _start(deployment, START_API_CHECK, DEPLOYMENT_TENANT_ID=second, **_urls(deployment))
        assert result.returncode != 0 and "2 tenants exist" in result.stderr
    finally:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM tenants WHERE id = %s", (second,))
        conn.close()
    result = _start(deployment, START_API_CHECK, DEPLOYMENT_TENANT_ID="6d5f1c0e-3a1b-4c8e-9f00-0000000000d4",
                    **_urls(deployment))
    assert result.returncode != 0
    assert "the deployment tenant (DEPLOYMENT_TENANT_ID) does not exist" in result.stderr, result.stderr[-2000:]


def test_forced_row_level_security_applies_to_the_table_owner_too(deployment):
    """FORCE ROW LEVEL SECURITY (P6.10 step 7): the owner of the tables (the migrator, not a superuser) reads no row
    without a tenant, and no row of another tenant."""
    owner, owner_pw = deployment["owner"]
    conn = fx.connect(deployment["db"], autocommit=False, user=owner, password=owner_pw)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            assert cur.fetchone() == (False, False)
            cur.execute("SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND tablename = 'users' "
                        "AND tableowner = current_user")
            assert cur.fetchone()[0] == 1
        conn.rollback()
        with conn.cursor() as cur:
            with pytest.raises(Exception) as caught:
                cur.execute("SELECT count(*) FROM users")
            assert getattr(caught.value, "pgcode", None) in {"42704", "22P02"}
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('app.tenant_id', %s, true)", ("6d5f1c0e-3a1b-4c8e-9f00-0000000000e5",))
            cur.execute("SELECT count(*) FROM users")
            assert cur.fetchone()[0] == 0
            cur.execute("SELECT set_config('app.tenant_id', %s, true)", (fx.DEFAULT_TENANT_ID,))
            cur.execute("SELECT count(*) FROM users")
            assert cur.fetchone()[0] >= 1
        conn.rollback()
    finally:
        conn.close()
