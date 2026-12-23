# File Path: backend/tests/test_m1_runtime_roles_live.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.2
# M1 S4: a production-like start refuses a runtime database connection that could leave row-level security, and
# refuses a second tenant. SAI-MS v1.2.0-rc.3 appendix P P6.10 "database roles" (ms_app for the API, ms_worker for
# the worker, both NOBYPASSRLS and owning nothing), MS-BE-010, SAI 20.2 SI-3 (no second tenant before MS-BE-031
# and the cross-tenant tests pass). The table owner here is a non-superuser login, as in a real deployment.
# M1 follow-up: the runtime start no longer migrates (MS-D131, auditor W M-2: start_runtime; the migration job is
# python -m app.migrate), refuses the migrator's credentials and an outdated schema, and refuses a login that is a
# member of another role (W L-2); the database itself refuses a second tenant (W L-1, revision e6f9b2c7a456).
# M1 audit Z: role attributes (REPLICATION, CREATEROLE, CREATEDB) and ADMIN OPTION on the login or a role it can
# switch to (Z-1, MS-D145); a login that owns only one table (Z-2, mutant Z18); the start check answers only for
# the transaction's own tenant (Z-3, MS-D146, revision e9c2f5a1b890); a login in ms_platform only is refused with
# its role problems, not as an older schema (Z-5, MS-D147).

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

# The database start of each runtime process as its entry point runs it (app/main.py, app/worker.py,
# app/maintenance.py): settings checked for that kind of process, then start_runtime; a refusal exits with code 1.
START_TEMPLATE = """
import sys
from app.core.config import load_settings_or_exit
load_settings_or_exit(process={kind!r})
from app.db.runtime_roles import start_runtime
from app.db.seed import AccountSafetyError
try:
    start_runtime({kind!r})
except AccountSafetyError as exc:
    print(str(exc), file=sys.stderr)
    sys.exit(1)
print("started")
"""
START_API_CHECK = START_TEMPLATE.format(kind="api")
START_WORKER_CHECK = START_TEMPLATE.format(kind="worker")
START_MAINTENANCE_CHECK = START_TEMPLATE.format(kind="maintenance")
MIGRATION_JOB = ["-m", "app.migrate"]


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
        seeded = fx.run_python(MIGRATION_JOB,
                               fx.dev_env(_url(owner, owner_pw, dbname), DEFAULT_ADMIN_PASSWORD="ChangeThisPassword!"))
        assert seeded.returncode == 0, seeded.stdout[-2000:] + seeded.stderr[-2000:]
        login("app", "IN ROLE ms_app")
        login("worker", "IN ROLE ms_worker")
        login("maintenance", "IN ROLE ms_maintenance")
        login("bypass", "BYPASSRLS IN ROLE ms_app")
        login("super", "SUPERUSER")
        login("ownermember", "IN ROLE ms_app, " + owner)  # can use the owner's privileges (RESET ROLE)
        login("appplatform", "IN ROLE ms_app, ms_platform")  # auditor W L-2
        login("appmaintenance", "IN ROLE ms_app, ms_maintenance")
        login("workerplatform", "IN ROLE ms_worker, ms_platform")
        # audit Z-1: role attributes a runtime login never needs, on the login or on a role it can switch to
        login("replication", "REPLICATION IN ROLE ms_app")
        login("createrole", "CREATEROLE IN ROLE ms_app")
        login("createdb", "CREATEDB IN ROLE ms_app")
        login("workerreplication", "REPLICATION IN ROLE ms_worker")
        login("maintcreaterole", "CREATEROLE IN ROLE ms_maintenance")
        login("adminoption", "")
        group = f"m1rr_grp_{suffix}"
        with base.cursor() as cur:
            cur.execute(sql.SQL("GRANT ms_app TO {} WITH ADMIN OPTION").format(
                sql.Identifier(logins["adminoption"][0])))
            cur.execute(sql.SQL("CREATE ROLE {} NOLOGIN REPLICATION IN ROLE ms_app").format(sql.Identifier(group)))
        created.append(group)
        login("viagroup", "IN ROLE " + group)
        # audit Z-5: a login in ms_platform only may not run the start check function
        login("platform", "IN ROLE ms_platform")
        # audit Z-2 (mutant Z18): a login that owns one table and neither schema public nor the database
        login("tableowner", "IN ROLE ms_app")
        with fx.connect(dbname).cursor() as cur:
            cur.execute("CREATE TABLE public.m1rr_z2_owned (id integer)")
            cur.execute(sql.SQL("ALTER TABLE public.m1rr_z2_owned OWNER TO {}").format(
                sql.Identifier(logins["tableowner"][0])))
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


ADMIN_PASSWORD = f"Zt4-{secrets.token_hex(10)}-Pm"


def _production(deployment, *, migrator: bool = False, **runtime) -> dict:
    """Production settings. migrator=True: the migration job's (DATABASE_URL, POSTGRES_PASSWORD); otherwise a
    runtime process's, which has neither (MS-D131) unless a test adds them."""
    owner, owner_pw = deployment["owner"]
    env = fx.dev_env(_url(owner, owner_pw, deployment["db"]))
    env.update({
        "APP_ENV": "production", "DEBUG": "false", "JWT_SECRET_KEY": secrets.token_urlsafe(48),
        "MASTER_ENCRYPTION_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode(),
        "DEFAULT_ADMIN_PASSWORD": ADMIN_PASSWORD, "POSTGRES_PASSWORD": owner_pw,
        "CORS_ALLOWED_ORIGINS": "https://finops.example.com",
        # M1 S2 (MS-D36): production requires a Redis password in REDIS_URL. Same host as the test Redis; these
        # start checks never reach Redis, so the generated password is not checked by the server.
        "REDIS_URL": _production_redis_url(),
    })
    for key in ("APP_DATABASE_URL", "WORKER_DATABASE_URL", "MAINTENANCE_DATABASE_URL"):
        env.pop(key, None)
    if not migrator:
        for key in ("DATABASE_URL", "POSTGRES_PASSWORD"):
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


def _migrate(deployment, **extra):
    return fx.run_python(MIGRATION_JOB, _production(deployment, migrator=True, **_urls(deployment), **extra),
                         timeout=300)


def test_production_migration_job_then_runtime_starts_succeed(deployment):
    """MS-D131: the migration job (with DATABASE_URL) settles the production seed; then each runtime process starts
    with its runtime login only."""
    job = _migrate(deployment)
    assert job.returncode == 0, job.stdout[-2000:] + job.stderr[-2000:]
    for script in (START_API_CHECK, START_WORKER_CHECK):
        result = _start(deployment, script, **_urls(deployment))
        assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
        assert "not isolated" not in result.stderr and "started" in result.stdout
    maintenance = _start(deployment, START_MAINTENANCE_CHECK,
                         MAINTENANCE_DATABASE_URL=_url(*deployment["logins"]["maintenance"], deployment["db"]))
    assert maintenance.returncode == 0, maintenance.stdout[-2000:] + maintenance.stderr[-2000:]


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
        # auditor W L-2: a login that is also a member of another role could RESET ROLE into its privileges
        (START_API_CHECK, {"app": "appplatform"}, "member of roles other than ms_app (ms_platform)"),
        (START_API_CHECK, {"app": "appmaintenance"}, "member of roles other than ms_app (ms_maintenance)"),
        (START_WORKER_CHECK, {"worker": "workerplatform"}, "member of roles other than ms_worker (ms_platform)"),
        # audit Z-1 (MS-D145): pg_basebackup with a REPLICATION login copied every tenant's rows; CREATEROLE with
        # ADMIN OPTION could grant ms_app to another login or drop it
        (START_API_CHECK, {"app": "replication"}, "(REPLICATION); a runtime login needs none of"),
        (START_API_CHECK, {"app": "createrole"}, "(CREATEROLE); a runtime login needs none of"),
        (START_API_CHECK, {"app": "createdb"}, "(CREATEDB); a runtime login needs none of"),
        (START_WORKER_CHECK, {"worker": "workerreplication"}, "(REPLICATION); a runtime login needs none of"),
        (START_API_CHECK, {"app": "adminoption"}, "holds ADMIN OPTION on roles (ms_app)"),
        (START_API_CHECK, {"app": "viagroup"}, "(REPLICATION); a runtime login needs none of"),
        # audit Z-2 (mutant Z18): owning one table is enough to leave row-level security on it
        (START_API_CHECK, {"app": "tableowner"}, "owns tables or schema public"),
        # audit Z-5 (MS-D147): refused for what it is, not as "an older schema"
        (START_API_CHECK, {"app": "platform"}, "may not run public.ms_runtime_tenant_start_facts(), so it is not "
                                               "running as ms_app"),
    ],
)
def test_production_start_refuses_a_runtime_login_that_could_leave_row_level_security(deployment, script, urls,
                                                                                       expected):
    chosen = {"app": "app", "worker": "worker", **urls}
    result = _start(deployment, script, **_urls(deployment, chosen["app"], chosen["worker"]))
    assert result.returncode != 0, result.stdout[-2000:] + result.stderr[-2000:]
    assert "Refusing to start" in result.stderr and expected in result.stderr, result.stderr[-2000:]
    assert "older schema" not in result.stderr, result.stderr[-2000:]
    for _login, password in deployment["logins"].values():
        assert password not in result.stdout + result.stderr


def test_production_maintenance_start_refuses_a_login_with_a_role_attribute(deployment):
    """Audit Z-1 for the maintenance job (ms_maintenance): a CREATEROLE login is refused like the API's."""
    result = _start(deployment, START_MAINTENANCE_CHECK,
                    MAINTENANCE_DATABASE_URL=_url(*deployment["logins"]["maintcreaterole"], deployment["db"]))
    assert result.returncode == 1, result.stdout[-2000:] + result.stderr[-2000:]
    assert "(CREATEROLE); a runtime login needs none of" in result.stderr, result.stderr[-2000:]


@pytest.mark.parametrize("attribute", ["REPLICATION", "CREATEROLE", "CREATEDB"])
def test_production_start_refuses_a_runtime_role_with_a_role_attribute(deployment, attribute):
    """Audit Z-1: the role the login switches to (SET ROLE ms_app) must have none of these attributes either."""
    base = fx.connect(os.getenv("POSTGRES_DB", "llm_finops"))
    try:
        with base.cursor() as cur:
            cur.execute(sql.SQL("ALTER ROLE ms_app {}").format(sql.SQL(attribute)))
        try:
            result = _start(deployment, START_API_CHECK, **_urls(deployment))
        finally:
            with base.cursor() as cur:
                cur.execute(sql.SQL("ALTER ROLE ms_app {}").format(sql.SQL("NO" + attribute)))
    finally:
        base.close()
    assert result.returncode == 1, result.stdout[-2000:] + result.stderr[-2000:]
    assert f"ms_app ({attribute}); a runtime login needs none of" in result.stderr, result.stderr[-2000:]
    again = _start(deployment, START_API_CHECK, **_urls(deployment))
    assert again.returncode == 0, again.stdout[-2000:] + again.stderr[-2000:]


def _as_login(deployment, name: str):
    login, password = deployment["logins"][name]
    return fx.connect(deployment["db"], autocommit=False, user=login, password=password)


def test_the_start_check_answers_only_for_the_transactions_own_tenant(deployment):
    """Audit Z-3 (MS-D146, revision e9c2f5a1b890): ms_runtime_start_facts(uuid) told any runtime login whether any
    tenant id exists (tenant A's ms_app asked for tenant B's id and got true). The runtime roles may no longer run
    it; ms_runtime_tenant_start_facts() takes no tenant and answers for app.tenant_id only, and only to ms_app and
    ms_worker logins (ms_maintenance gets NULL)."""
    absent = "6d5f1c0e-3a1b-4c8e-9f00-0000000000f6"
    for name, role in (("app", "ms_app"), ("worker", "ms_worker"), ("maintenance", "ms_maintenance")):
        conn = _as_login(deployment, name)
        try:
            with conn.cursor() as cur:
                cur.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(role)))
                for tenant in (fx.DEFAULT_TENANT_ID, absent):
                    with pytest.raises(Exception) as caught:
                        cur.execute("SELECT * FROM public.ms_runtime_start_facts(%s)", (tenant,))
                    assert getattr(caught.value, "pgcode", None) == "42501", (name, caught.value)
                    conn.rollback()
                    cur.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(role)))
                cur.execute("SELECT tenant_exists FROM public.ms_runtime_tenant_start_facts()")
                assert cur.fetchone()[0] is None, name  # no tenant in this transaction
                answers = []
                for tenant in (fx.DEFAULT_TENANT_ID, absent):
                    cur.execute("SELECT set_config('app.tenant_id', %s, true)", (tenant,))
                    cur.execute("SELECT schema_revision, tenant_exists, single_tenant_guard "
                                "FROM public.ms_runtime_tenant_start_facts()")
                    answers.append(cur.fetchone())
            conn.rollback()
        finally:
            conn.close()
        head = answers[0][0]
        assert head == "eb2e5c8d3a12" and all(row[0] == head and row[2] is True for row in answers), answers
        if role == "ms_maintenance":
            assert [row[1] for row in answers] == [None, None], answers
        else:
            assert [row[1] for row in answers] == [True, False], (name, answers)
    with fx.connect(deployment["db"]).cursor() as cur:
        cur.execute("SELECT pronargs, prosecdef FROM pg_proc WHERE oid = "
                    "'public.ms_runtime_tenant_start_facts()'::regprocedure")
        assert cur.fetchone() == (0, True)
        cur.execute("SELECT has_function_privilege('public', 'public.ms_runtime_tenant_start_facts()', 'EXECUTE'), "
                    "has_function_privilege('ms_platform', 'public.ms_runtime_tenant_start_facts()', 'EXECUTE')")
        assert cur.fetchone() == (False, False)


def test_production_start_with_the_owner_as_runtime_login_is_refused(deployment):
    owner, owner_pw = deployment["owner"]
    result = _start(deployment, START_API_CHECK, APP_DATABASE_URL=_url(owner, owner_pw, deployment["db"]),
                    WORKER_DATABASE_URL=_url(*deployment["logins"]["worker"], deployment["db"]))
    assert result.returncode != 0
    assert "Refusing to start" in result.stderr and "owns tables" in result.stderr, result.stderr[-2000:]


def test_the_database_refuses_a_second_tenant_for_every_role(deployment):
    """Auditor W L-1, SAI 20.2 SI-3 in the database (revision e6f9b2c7a456): ms_platform could INSERT a second tenant
    at run time, and only the next start noticed. Now the INSERT fails for ms_platform, the table owner and a
    superuser alike."""
    second = "6d5f1c0e-3a1b-4c8e-9f00-0000000000c3"
    owner, owner_pw = deployment["owner"]
    with fx.runtime_login("ms_platform") as (platform_login, platform_pw):
        for user, password in ((platform_login, platform_pw), (owner, owner_pw), (None, None)):
            overrides = {} if user is None else {"user": user, "password": password}
            conn = fx.connect(deployment["db"], **overrides)
            try:
                with conn.cursor() as cur:
                    with pytest.raises(Exception) as caught:
                        cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Second tenant')", (second,))
                    assert getattr(caught.value, "pgcode", None) == "23505", (user, caught.value)
                    assert "tenants_si3_single_tenant" in str(caught.value)
            finally:
                conn.close()
    with fx.connect(deployment["db"]).cursor() as cur:
        cur.execute("SELECT count(*) FROM tenants")
        assert cur.fetchone()[0] == 1


def test_production_start_refuses_a_second_tenant_and_a_missing_deployment_tenant(deployment):
    """SAI 20.2 SI-3: no second tenant may exist until MS-BE-031 and the cross-tenant tests pass. Where the database
    guard was removed (by its owner), the migration job refuses a second tenant and the runtime start refuses the
    missing guard; a deployment tenant that does not exist is refused by both."""
    second = "6d5f1c0e-3a1b-4c8e-9f00-0000000000c3"
    conn = fx.connect(deployment["db"])
    try:
        with conn.cursor() as cur:
            cur.execute("DROP INDEX tenants_si3_single_tenant")
            cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Second tenant')", (second,))
        job = _migrate(deployment)
        assert job.returncode == 1, job.stdout[-2000:] + job.stderr[-2000:]
        assert "Refusing to start" in job.stderr and "2 tenants exist" in job.stderr, job.stderr[-2000:]
        result = _start(deployment, START_API_CHECK, **_urls(deployment))
        assert result.returncode == 1
        assert "does not refuse a second tenant" in result.stderr, result.stderr[-2000:]
        result = _start(deployment, START_WORKER_CHECK, DEPLOYMENT_TENANT_ID=second, **_urls(deployment))
        assert result.returncode == 1 and "does not refuse a second tenant" in result.stderr
    finally:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM tenants WHERE id = %s", (second,))
            cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS tenants_si3_single_tenant ON public.tenants ((true))")
        conn.close()
    missing = "6d5f1c0e-3a1b-4c8e-9f00-0000000000d4"
    result = _start(deployment, START_API_CHECK, DEPLOYMENT_TENANT_ID=missing, **_urls(deployment))
    assert result.returncode == 1
    assert "the deployment tenant (DEPLOYMENT_TENANT_ID) does not exist" in result.stderr, result.stderr[-2000:]
    job = _migrate(deployment, DEPLOYMENT_TENANT_ID=missing)
    assert job.returncode == 1
    assert "the deployment tenant (DEPLOYMENT_TENANT_ID) does not exist" in job.stderr, job.stderr[-2000:]


@pytest.mark.parametrize("script", [START_API_CHECK, START_WORKER_CHECK, START_MAINTENANCE_CHECK])
@pytest.mark.parametrize("given", [("DATABASE_URL",), ("POSTGRES_PASSWORD",), ("DATABASE_URL", "POSTGRES_PASSWORD")])
def test_a_production_runtime_process_refuses_the_migrators_credentials(deployment, script, given):
    """MS-D131 (auditor W M-2, SAI P6.10): the API, the worker and the maintenance job refuse to start when they
    are given DATABASE_URL or POSTGRES_PASSWORD, before any connection; the values are never printed."""
    owner, owner_pw = deployment["owner"]
    extra = {"DATABASE_URL": _url(owner, owner_pw, deployment["db"]), "POSTGRES_PASSWORD": owner_pw}
    runtime = {**_urls(deployment),
               "MAINTENANCE_DATABASE_URL": _url(*deployment["logins"]["maintenance"], deployment["db"])}
    result = _start(deployment, script, **runtime, **{name: extra[name] for name in given})
    assert result.returncode == 1, result.stdout[-2000:] + result.stderr[-2000:]
    assert "Refusing to start with APP_ENV='production'" in result.stderr
    assert f"{' and '.join(given)} must not be set for the" in result.stderr, result.stderr[-2000:]
    assert "started" not in result.stdout and "Traceback" not in result.stderr
    assert owner_pw not in result.stdout + result.stderr


def test_a_runtime_process_never_opens_the_migrators_connection():
    """MS-D131: in any environment, a process declared as a runtime process cannot get the migrator's engine."""
    probe = (
        "from app.core.config import load_settings_or_exit\n"
        "load_settings_or_exit(process='api')\n"
        "from app.db import session\n"
        "try:\n"
        "    session.get_migrator_engine()\n"
        "except session.MigratorInRuntimeProcessError as exc:\n"
        "    print('refused:', exc)\n"
    )
    result = fx.run_python(["-c", probe], fx.dev_env(fx.superuser_url(os.getenv("POSTGRES_DB", "llm_finops"))))
    assert result.returncode == 0, result.stderr[-2000:]
    assert "refused: the api process never connects as the migrator" in result.stdout


def test_a_runtime_start_refuses_a_schema_that_is_not_at_its_revision_in_every_environment(deployment):
    """MS-D131: the API no longer migrates, so it must not run on an older schema (the migration job has not run)."""
    owner, owner_pw = deployment["owner"]
    downgraded = fx.run_python(["-m", "alembic", "downgrade", "e5e8a1b6f345"],
                               fx.dev_env(_url(owner, owner_pw, deployment["db"])))
    assert downgraded.returncode == 0, downgraded.stderr[-2000:]
    try:
        for env in (_production(deployment, **_urls(deployment)),
                    {**fx.dev_env(_url(owner, owner_pw, deployment["db"])), **_urls(deployment)}):
            result = fx.run_python(["-c", START_API_CHECK], env, timeout=300)
            assert result.returncode == 1, result.stdout[-2000:] + result.stderr[-2000:]
            assert "the database schema is at an older schema" in result.stderr, result.stderr[-2000:]
            assert "this release needs revision eb2e5c8d3a12" in result.stderr  # the head (audit AA)
        with fx.connect(deployment["db"]).cursor() as cur:
            cur.execute("SELECT version_num FROM alembic_version")
            assert cur.fetchone()[0] == "e5e8a1b6f345"  # the runtime start migrated nothing
    finally:
        job = _migrate(deployment)
        assert job.returncode == 0, job.stdout[-2000:] + job.stderr[-2000:]
    with fx.connect(deployment["db"]).cursor() as cur:
        cur.execute("UPDATE alembic_version SET version_num = 'f0000000beef'")
    try:
        result = _start(deployment, START_API_CHECK, **_urls(deployment))
        assert result.returncode == 1 and "revision f0000000beef" in result.stderr, result.stderr[-2000:]
    finally:
        with fx.connect(deployment["db"]).cursor() as cur:
            cur.execute("UPDATE alembic_version SET version_num = 'eb2e5c8d3a12'")  # back to the head


def test_the_maintenance_job_runs_as_ms_maintenance_and_is_audited(deployment):
    """MS-D131: partition maintenance moved out of the API start into python -m app.maintenance, which runs as
    ms_maintenance (P6.10) and creates the partitions through the audited maintenance functions."""
    login = _url(*deployment["logins"]["maintenance"], deployment["db"])
    with fx.connect(deployment["db"]).cursor() as cur:
        cur.execute("SELECT count(*) FROM platform_audit_logs WHERE function_name = 'maint_create_partition'")
        before = cur.fetchone()[0]
    result = fx.run_python(["-m", "app.maintenance"], _production(deployment, MAINTENANCE_DATABASE_URL=login),
                           timeout=300)
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    assert "partition maintenance done" in result.stdout
    with fx.connect(deployment["db"]).cursor() as cur:
        cur.execute("SELECT count(*), array_agg(DISTINCT actor) FROM platform_audit_logs "
                    "WHERE function_name = 'maint_create_partition'")
        count, actors = cur.fetchone()
        assert count == before + 4 and deployment["logins"]["maintenance"][0] in actors
    refused = fx.run_python(["-m", "app.maintenance"],
                            _production(deployment, MAINTENANCE_DATABASE_URL=_url(*deployment["logins"]["app"],
                                                                                  deployment["db"])), timeout=300)
    assert refused.returncode == 1 and "runs as" in refused.stderr, refused.stderr[-2000:]


def test_the_maintenance_job_reports_a_registry_entry_changed_behind_the_trigger(deployment):
    """Audit AA F3 (MS-D151, eb2e5c8d3a12): a superuser with session_replication_role = replica changes an initial
    registry entry's definition (the trigger does not run); the maintenance job recomputes the hashes and exits 1
    with the finding, and passes again once the entry is back."""
    login = _url(*deployment["logins"]["maintenance"], deployment["db"])

    def tamper(definition_sql: str) -> None:
        conn = fx.connect(deployment["db"], autocommit=False)
        try:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL session_replication_role = replica")
                cur.execute("UPDATE resource_registry_entries SET definition_json = " + definition_sql + " "
                            "WHERE registry_kind = 'RESOURCE_KIND' AND code = 'API' AND version_no = 1")
                assert cur.rowcount == 1
            conn.commit()
        finally:
            conn.close()

    with fx.connect(deployment["db"]).cursor() as cur:
        cur.execute("SELECT definition_json::text FROM resource_registry_entries WHERE registry_kind = "
                    "'RESOURCE_KIND' AND code = 'API' AND version_no = 1")
        original = cur.fetchone()[0]
    tamper("definition_json || '{\"tampered\": true}'")
    try:
        found = fx.run_python(["-m", "app.maintenance"], _production(deployment, MAINTENANCE_DATABASE_URL=login),
                              timeout=300)
        assert found.returncode == 1, found.stdout[-2000:] + found.stderr[-2000:]
        assert "partition maintenance done" in found.stdout  # the partitions are still maintained
        assert "registry check failed" in found.stderr and '"hash_mismatch": [' in found.stderr, found.stderr[-2000:]
        assert '"initial_missing_or_changed": ["API"]' in found.stderr, found.stderr[-2000:]
    finally:
        tamper("'" + original.replace("'", "''") + "'::jsonb")
    passed = fx.run_python(["-m", "app.maintenance"], _production(deployment, MAINTENANCE_DATABASE_URL=login),
                           timeout=300)
    assert passed.returncode == 0 and "registry check passed (6 entries)" in passed.stdout, passed.stderr[-2000:]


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
