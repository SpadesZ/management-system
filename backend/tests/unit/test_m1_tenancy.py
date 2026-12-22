# File Path: backend/tests/unit/test_m1_tenancy.py
# Timestamp: 2026-12-20T22:00:00+08:00
# Version: v0.1
# M1 S3/S4 offline checks (SAI-MS v1.2.0-rc.3 MS-BE-010, P6.10): the tenant of a unit of work, the t:{tenant_id}:
# prefix of every Redis key (static scan of every key construction point), the tenants/{tenant_id}/ file prefix,
# the platform-table list shared by the code and the migrations, and the production checks of the runtime URLs.

import ast
import re
import secrets
import uuid
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from app.core import config
from app.core.config import Settings, find_insecure_settings
from app.db import tenancy

APP_DIR = Path(__file__).resolve().parents[2] / "app"
VERSIONS_DIR = Path(__file__).resolve().parents[2] / "alembic" / "versions"
TENANT_A = uuid.UUID("6d5f1c0e-3a1b-4c8e-9f00-0000000000a1")
TENANT_B = uuid.UUID("6d5f1c0e-3a1b-4c8e-9f00-0000000000b2")


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in ("APP_ENV", "DATABASE_URL", "APP_DATABASE_URL", "WORKER_DATABASE_URL", "DEPLOYMENT_TENANT_ID",
                 "POSTGRES_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    # M1 S2 (MS-D37): a process without APP_ENV refuses to start, so the development default is set explicitly.
    monkeypatch.setenv("APP_ENV", "development")
    config.get_settings.cache_clear()
    yield
    config.get_settings.cache_clear()


# --- the tenant of a unit of work ------------------------------------------------------------------------------------
def test_tenant_context_sets_and_restores_the_tenant():
    assert tenancy.context_tenant() is None
    with tenancy.tenant_context(str(TENANT_A)) as outer:
        assert outer == TENANT_A and tenancy.current_tenant_id(default_to_deployment=False) == TENANT_A
        with tenancy.tenant_context(TENANT_B):
            assert tenancy.current_tenant_id() == TENANT_B
        assert tenancy.current_tenant_id() == TENANT_A
    assert tenancy.context_tenant() is None


def test_work_without_a_tenant_fails_closed_where_no_default_applies():
    with pytest.raises(tenancy.TenantContextError):
        tenancy.current_tenant_id(default_to_deployment=False)
    with pytest.raises(tenancy.TenantContextError):
        with tenancy.tenant_context(TENANT_A):
            pass
        tenancy.current_tenant_id(default_to_deployment=False)


def test_the_api_default_is_the_deployment_tenant():
    assert tenancy.current_tenant_id() == tenancy.DEFAULT_TENANT_ID
    assert str(tenancy.DEFAULT_TENANT_ID) == Settings().deployment_tenant_id


def test_a_tenant_that_is_not_a_uuid_is_refused():
    with pytest.raises(ValueError):
        with tenancy.tenant_context("6d5f1c0e; DROP TABLE users"):
            pass


# --- Redis keys (MS-BE-010: every key starts with t:{tenant_id}:) ------------------------------------------------------
def test_redis_keys_carry_the_tenant_prefix():
    with tenancy.tenant_context(TENANT_B):
        assert tenancy.redis_key("ratelimit", "user:1", "202612201200") == f"t:{TENANT_B}:ratelimit:user:1:202612201200"
    assert tenancy.redis_key("x", tenant_id=TENANT_A) == f"t:{TENANT_A}:x"
    with pytest.raises(ValueError):
        tenancy.redis_key(tenant_id=TENANT_A)


REDIS_COMMANDS = {
    "append", "decr", "decrby", "delete", "exists", "expire", "expireat", "get", "getdel", "getex", "getset", "hdel",
    "hget", "hgetall", "hincrby", "hset", "hsetnx", "incr", "incrby", "incrbyfloat", "lpush", "lrange", "ltrim",
    "mget", "persist", "pexpire", "psetex", "rpush", "sadd", "set", "setex", "setnx", "smembers", "srem", "ttl",
    "unlink", "zadd", "zrange", "zrangebyscore", "zrem", "zremrangebyscore", "eval", "evalsha", "scan_iter", "keys",
}


def _redis_modules() -> list[Path]:
    return [path for path in APP_DIR.rglob("*.py") if "get_redis_client" in path.read_text(encoding="utf-8")
            and path.name != "redis_client.py"]


def test_every_redis_key_is_built_by_redis_key():
    """Static scan of every Redis key construction point: in each module that talks to Redis, the key argument of
    every Redis command is a redis_key(...) call or a local name assigned only from one."""
    modules = _redis_modules()
    assert modules, "no module uses Redis: this scan would prove nothing"
    findings = []
    for path in modules:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            from_redis_key = set()
            other = set()
            for node in ast.walk(function):
                if isinstance(node, ast.Assign):
                    is_key = (isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
                              and node.value.func.id == "redis_key")
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            (from_redis_key if is_key else other).add(target.id)
            for node in ast.walk(function):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr in REDIS_COMMANDS):
                    continue
                if not node.args:
                    findings.append(f"{path.name}:{node.lineno} {node.func.attr} without a key argument")
                    continue
                key = node.args[0]
                ok = (isinstance(key, ast.Call) and isinstance(key.func, ast.Name) and key.func.id == "redis_key") or (
                    isinstance(key, ast.Name) and key.id in from_redis_key and key.id not in other
                )
                if not ok:
                    findings.append(f"{path.name}:{node.lineno} {node.func.attr}({ast.unparse(key)})")
    assert findings == []


def test_the_redis_scan_detects_a_key_without_the_prefix(tmp_path):
    """Negative control of the scan above: the M0 form of the rate-limit key is reported."""
    source = (
        "def check(scope_key, bucket):\n"
        "    redis_key = f'ratelimit:{scope_key}:{bucket}'\n"
        "    client = get_redis_client()\n"
        "    client.incr(redis_key)\n"
    )
    tree = ast.parse(source)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr in REDIS_COMMANDS]
    assigned_from_call = {
        t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
        and isinstance(n.value.func, ast.Name) and n.value.func.id == "redis_key" for t in n.targets
    }
    assert [c.args[0].id for c in calls if c.args[0].id not in assigned_from_call] == ["redis_key"]


# --- files (MS-BE-010: tenants/{tenant_id}/) -------------------------------------------------------------------------
def test_tenant_files_live_under_the_tenant_prefix(tmp_path):
    root = tenancy.tenant_file_dir(tmp_path, TENANT_A)
    assert root == tmp_path / "tenants" / str(TENANT_A)
    root.mkdir(parents=True)
    own = root / "export_1.csv"
    own.write_text("x")
    assert tenancy.path_belongs_to_tenant(own, tmp_path, TENANT_A)
    assert not tenancy.path_belongs_to_tenant(own, tmp_path, TENANT_B)
    assert not tenancy.path_belongs_to_tenant(root / ".." / str(TENANT_B) / "x.csv", tmp_path, TENANT_A)
    assert not tenancy.path_belongs_to_tenant(tmp_path / "export_1.csv", tmp_path, TENANT_A)
    other = tenancy.tenant_file_dir(tmp_path, TENANT_B)
    other.mkdir(parents=True)
    (root / "link").symlink_to(other)
    assert not tenancy.path_belongs_to_tenant(root / "link" / "x.csv", tmp_path, TENANT_A)


def test_the_export_service_writes_under_the_jobs_tenant():
    source = (APP_DIR / "services" / "export_service.py").read_text(encoding="utf-8")
    assert "tenant_file_dir(settings.export_dir, tenant)" in source
    assert "Path(settings.export_dir)" not in source


# --- one list of platform tables -------------------------------------------------------------------------------------
# Platform tables added by a later M1 revision (by the revision that creates them): each revision names the platform
# tables that exist at that revision, no more and no fewer (historical revisions are never edited).
PLATFORM_TABLES_ADDED_BY = {"resource_registry_entries": "e8b1d4f0a789"}


def test_the_migrations_and_the_code_name_the_same_platform_tables():
    paths = sorted(VERSIONS_DIR.glob("e*_m1_*.py"))  # the M1 revision ids e1... to e8... sort in chain order
    order = [path.name.split("_", 1)[0] for path in paths]
    assert set(PLATFORM_TABLES_ADDED_BY.values()) <= set(order)
    for path, revision in zip(paths, order):
        expected = {
            table for table in tenancy.PLATFORM_TABLES
            if table not in PLATFORM_TABLES_ADDED_BY or order.index(PLATFORM_TABLES_ADDED_BY[table]) <= order.index(revision)
        }
        text = path.read_text(encoding="utf-8")
        match = re.search(r'PLATFORM_TABLES_SQL = \(\s*"ARRAY\[(.*?)\]"\s*\)', text, re.S)
        assert match, path.name
        names = set(re.findall(r"'([a-z_]+)'", match.group(1).replace('"', "")))
        assert names == expected, path.name
    # the newest revision names every platform table of the code
    assert names == set(tenancy.PLATFORM_TABLES)


def test_the_migrations_and_the_code_name_the_same_default_tenant():
    for path in sorted(VERSIONS_DIR.glob("e*_m1_*.py")):
        text = path.read_text(encoding="utf-8")
        if "DEFAULT_TENANT_ID =" in text:
            assert f'DEFAULT_TENANT_ID = "{tenancy.DEFAULT_TENANT_ID}"' in text, path.name


# --- production checks of the runtime URLs ----------------------------------------------------------------------------
def _strong() -> str:
    # generated per run, so no fixed credential-looking value is committed
    return f"Rt-{secrets.token_hex(12)}-Ap"


def _url(user: str, password: str, query: str = "") -> str:
    return "postgresql+psycopg2://" + user + ":" + password + "@db:5432/llm_finops" + query


def _production(**overrides) -> Settings:
    values = {
        "app_env": "production",
        "debug": False,
        "jwt_secret_key": "j" + uuid.uuid4().hex * 2,
        "master_encryption_key": Fernet.generate_key().decode(),
        "default_admin_password": "A-long-admin-passphrase-2026",
        "database_url": _url("llm_finops", _strong()),
        "cors_allowed_origins": "https://finops.example.com",
        # M1 S2 (MS-D36): production requires a Redis password in REDIS_URL; generated per run.
        "redis_url": "redis://:" + _strong() + "@redis:6379/0",
    }
    values.update(overrides)
    return Settings(**values)


def test_runtime_urls_get_the_database_url_checks_in_production():
    assert find_insecure_settings(_production()) == []
    strong = _url("ms_app_login", _strong())
    assert find_insecure_settings(_production(app_database_url=strong, worker_database_url=strong)) == []
    weak = "\n".join(find_insecure_settings(_production(app_database_url=_url("ms_app_login", "pass" + "word1"))))
    assert "APP_DATABASE_URL uses an empty, short" in weak
    in_query = "postgresql+psycopg2://w@db:5432/llm_finops?" + "pass" + "word=" + _strong()
    assert "WORKER_DATABASE_URL" in "\n".join(find_insecure_settings(_production(worker_database_url=in_query)))
    assert "DEPLOYMENT_TENANT_ID must be a UUID" in "\n".join(
        find_insecure_settings(_production(deployment_tenant_id="tenant-1")))
