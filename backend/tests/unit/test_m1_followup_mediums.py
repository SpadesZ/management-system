# File Path: backend/tests/unit/test_m1_followup_mediums.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.1
# M1 follow-up of the independent audits W (3989ecf) and X (eef0e11), the parts that need no services:
#   MS-D131 (W M-2)  the API, the worker and the maintenance job are runtime processes: outside development they
#                    refuse the migrator's credentials (DATABASE_URL, POSTGRES_PASSWORD) and need their own login;
#                    the migration job keeps the DATABASE_URL checks; entry points declare their kind
#   MS-D132 (X N1)   REDIS_URL must not turn off the TLS host name check (ssl_check_hostname)
#   MS-D133 (X N4)   a LAVA key that cannot be encrypted is not stored (it was stored as plaintext)
# The database parts (start check, single-tenant guard, retention floor, unique twin self-check, extra role
# memberships, the GUC and worker mutants) are live tests: test_m1_runtime_roles_live.py,
# test_m1_tenant_isolation_live.py, test_m1_tenant_migration_live.py.

import secrets
import subprocess
import sys
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet

from app.core import config
from app.core.config import Settings, find_insecure_settings

BACKEND_DIR = Path(__file__).resolve().parents[2]
PLAIN_KEY = "sk-live-plain-" + "key-123"  # a fixture value, not a key
STRONG_DB_URL = "postgresql+psycopg2://llm_finops:" + "Tr4il-Mix-Orbit-" + secrets.token_hex(6) + "@db:5432/llm_finops"
STRONG_RUNTIME_URL = "postgresql+psycopg2://ms_app_login:" + "Kq7-Ember-" + secrets.token_hex(8) + "@db:5432/llm_finops"
STRONG_REDIS_PASSWORD = "Rk7-" + secrets.token_urlsafe(18)
STRONG_OWNER_PASSWORD = "Tr4il-Mix-Orbit-" + secrets.token_hex(5)
SETTING_VARS = (
    "APP_ENV", "DEBUG", "JWT_SECRET_KEY", "MASTER_ENCRYPTION_KEY", "DEFAULT_ADMIN_PASSWORD", "DATABASE_URL",
    "POSTGRES_PASSWORD", "CORS_ALLOWED_ORIGINS", "REDIS_URL", "APP_DATABASE_URL", "WORKER_DATABASE_URL",
    "MAINTENANCE_DATABASE_URL",
)


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # no .env
    for name in SETTING_VARS:
        monkeypatch.delenv(name, raising=False)
    config.get_settings.cache_clear()
    yield
    config.get_settings.cache_clear()


def _values(**overrides) -> dict:
    values = {
        "app_env": "production",
        "debug": False,
        "jwt_secret_key": secrets.token_urlsafe(48),
        "master_encryption_key": Fernet.generate_key().decode("ascii"),
        "default_admin_password": "A-long-admin-passphrase-2026",
        "cors_allowed_origins": "https://finops.example.com",
        "redis_url": f"redis://:{STRONG_REDIS_PASSWORD}@redis:6379/0",
    }
    values.update(overrides)
    return values


# --- MS-D131: runtime processes and the migrator's credentials -------------------------------------------------------

@pytest.mark.parametrize(("kind", "url_name", "field"), [
    ("api", "APP_DATABASE_URL", "app_database_url"),
    ("worker", "WORKER_DATABASE_URL", "worker_database_url"),
    ("maintenance", "MAINTENANCE_DATABASE_URL", "maintenance_database_url"),
])
def test_a_production_runtime_process_with_only_its_runtime_login_passes(monkeypatch, kind, url_name, field):
    monkeypatch.setattr(config, "_process_kind", kind)
    assert find_insecure_settings(Settings(**_values(**{field: STRONG_RUNTIME_URL}))) == []
    # without its own login it is refused, and the message names the setting
    problems = find_insecure_settings(Settings(**_values()))
    assert problems == [f"{url_name} is not set: the {kind} connects only with its own runtime login (SAI P6.10)."]


@pytest.mark.parametrize("kind", ["api", "worker", "maintenance"])
@pytest.mark.parametrize("given", [{"database_url": STRONG_DB_URL}, {"postgres_password": STRONG_OWNER_PASSWORD},
                                   {"database_url": STRONG_DB_URL, "postgres_password": STRONG_OWNER_PASSWORD}])
def test_a_production_runtime_process_refuses_the_migrators_credentials(monkeypatch, kind, given):
    """W M-2: the migrator (the table owner) could turn row-level security off; its credentials were in every API
    and worker process. A strong value is refused just the same, and the message names it, never its value."""
    monkeypatch.setattr(config, "_process_kind", kind)
    runtime = {config.RUNTIME_URL_SETTINGS[kind][1]: STRONG_RUNTIME_URL}
    problems = find_insecure_settings(Settings(**_values(**runtime, **given)))
    names = " and ".join(name for name in ("DATABASE_URL", "POSTGRES_PASSWORD")
                         if name.lower() in given)
    assert len(problems) == 1, problems
    assert problems[0].startswith(f"{names} must not be set for the {kind}:")
    for value in given.values():
        assert value not in problems[0]


def test_a_blank_database_url_is_not_a_credential(monkeypatch):
    monkeypatch.setattr(config, "_process_kind", "api")
    assert find_insecure_settings(Settings(**_values(database_url="  ", app_database_url=STRONG_RUNTIME_URL))) == []


def test_the_migration_job_keeps_every_database_url_check():
    """The default kind (migration job, Alembic, CLI) is checked as before: DATABASE_URL is required and strong."""
    assert config.process_kind() == config.PROCESS_MIGRATOR
    assert find_insecure_settings(Settings(**_values(database_url=STRONG_DB_URL))) == []
    weak = find_insecure_settings(Settings(**_values()))  # the default DATABASE_URL has the example password
    assert len(weak) == 1 and weak[0].startswith("DATABASE_URL uses an empty, short")
    given = find_insecure_settings(Settings(**_values(database_url=STRONG_DB_URL, postgres_password="short")))
    assert given == ["POSTGRES_PASSWORD is empty, short (under 12 characters) or well-known."]


def test_development_runtime_processes_are_not_checked(monkeypatch):
    monkeypatch.setattr(config, "_process_kind", "api")
    settings = Settings(app_env="development", database_url=STRONG_DB_URL)
    assert config.validate_runtime_settings(settings) is settings


def test_declare_process_accepts_only_the_known_kinds(monkeypatch):
    monkeypatch.setattr(config, "_process_kind", config.PROCESS_MIGRATOR)
    with pytest.raises(ValueError):
        config.declare_process("scheduler")
    config.declare_process("worker")
    assert config.is_runtime_process() and config.process_kind() == "worker"


@pytest.mark.parametrize(("module", "kind"), [("app/main.py", "api"), ("app/worker.py", "worker"),
                                               ("app/maintenance.py", "maintenance"), ("app/migrate.py", None)])
def test_every_entry_point_declares_its_process_before_reading_the_settings(module, kind):
    text = (BACKEND_DIR / module).read_text(encoding="utf-8")
    call = text.index("load_settings_or_exit(process=")
    other_imports = [line for line in text.splitlines() if line.startswith("from app.") and "app.core.config" not in line]
    assert other_imports and all(text.index(line) > call for line in other_imports)
    if kind:
        assert f'load_settings_or_exit(process="{kind}")' in text
    else:
        assert "load_settings_or_exit(process=PROCESS_MIGRATOR)" in text
    # no runtime entry point imports the migration job
    if kind:
        assert "run_migration_job" not in text and "init_db import init_db" not in text


def _entry_env(**extra: str) -> dict:
    import os

    env = {key: value for key, value in os.environ.items() if key.upper() not in SETTING_VARS}
    env.update({"PYTHONPATH": str(BACKEND_DIR), **extra})
    return env


@pytest.mark.parametrize("args", [["-m", "uvicorn", "app.main:app", "--port", "1"], ["-m", "app.worker"],
                                  ["-m", "app.maintenance"]], ids=["api", "worker", "maintenance"])
def test_production_runtime_entry_points_refuse_the_migrators_credentials_before_connecting(args, tmp_path):
    strong = {
        "APP_ENV": "production", "DEBUG": "false", "JWT_SECRET_KEY": secrets.token_urlsafe(48),
        "MASTER_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii"),
        "DEFAULT_ADMIN_PASSWORD": "A-long-admin-passphrase-2026", "CORS_ALLOWED_ORIGINS": "https://finops.example.com",
        "REDIS_URL": f"redis://:{STRONG_REDIS_PASSWORD}@redis:6379/0",
        # port 1: nothing listens there, so a process that tried to connect would fail differently
        "DATABASE_URL": STRONG_DB_URL.replace("@db:5432", "@127.0.0.1:1"),
        "APP_DATABASE_URL": STRONG_RUNTIME_URL, "WORKER_DATABASE_URL": STRONG_RUNTIME_URL,
        "MAINTENANCE_DATABASE_URL": STRONG_RUNTIME_URL,
    }
    result = subprocess.run([sys.executable, *args], cwd=tmp_path, env=_entry_env(**strong), capture_output=True,
                            text=True, timeout=120)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Refusing to start with APP_ENV='production'" in result.stderr
    assert "DATABASE_URL must not be set for the" in result.stderr
    assert "Traceback" not in result.stdout + result.stderr
    assert urllib.parse.urlsplit(STRONG_DB_URL).password not in result.stdout + result.stderr


# --- MS-D132 (X N1): ssl_check_hostname ------------------------------------------------------------------------------

@pytest.mark.parametrize("query", [
    "ssl_check_hostname=false", "ssl_check_hostname=False", "ssl_check_hostname=0", "ssl_check_hostname=no",
    "ssl_check_hostname=n", "ssl_check_hostname=f", "ssl_check_hostname=", "ssl_check_hostname=%66alse",
    "ssl_check_%68ostname=false", "SSL_CHECK_HOSTNAME=false", "+ssl_check_hostname=false",
    "ssl_check_hostname=true&ssl_check_hostname=false", "ssl_cert_reqs=required&ssl_check_hostname=0",
])
@pytest.mark.parametrize("scheme", ["rediss", "redis"])
def test_production_refuses_a_redis_url_that_turns_off_the_tls_host_name_check(query, scheme):
    url = f"{scheme}://:{STRONG_REDIS_PASSWORD}@redis.internal:6380/0?{query}"
    problems = find_insecure_settings(Settings(**_values(database_url=STRONG_DB_URL, redis_url=url)))
    assert problems == ["REDIS_URL must not turn off the TLS host name check (ssl_check_hostname other than true)."]


@pytest.mark.parametrize("query", ["", "?ssl_check_hostname=true", "?ssl_check_hostname=TRUE",
                                   "?ssl_cert_reqs=required&ssl_check_hostname=true"])
def test_production_accepts_a_redis_url_that_keeps_the_host_name_check(query):
    url = f"rediss://:{STRONG_REDIS_PASSWORD}@redis.internal:6380/0{query}"
    assert find_insecure_settings(Settings(**_values(database_url=STRONG_DB_URL, redis_url=url))) == []
    from redis.connection import parse_url

    assert parse_url(url).get("ssl_check_hostname", True) is True


# --- MS-D133 (X N4): an API key that cannot be encrypted is not stored -------------------------------------------------

def _lava(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    from app.api.routers import lava

    return lava


def test_an_api_key_that_cannot_be_encrypted_raises_and_is_never_returned(monkeypatch, caplog):
    import logging

    lava = _lava(monkeypatch)

    def failing_encrypt(_data):
        raise ValueError("cipher unavailable")

    monkeypatch.setattr(lava.security_manager, "master_cipher", SimpleNamespace(encrypt=failing_encrypt))
    with caplog.at_level(logging.WARNING):
        with pytest.raises(lava.ApiKeyEncryptionError):
            lava._encrypt_api_key_for_storage(PLAIN_KEY)
    assert PLAIN_KEY not in caplog.text and "could not be encrypted" in caplog.text
    assert lava._encrypt_api_key_for_storage("   ") == ("", False)


def test_an_api_key_that_encrypts_is_stored_encrypted(monkeypatch):
    lava = _lava(monkeypatch)
    stored, encrypted = lava._encrypt_api_key_for_storage(f"  {PLAIN_KEY} ")
    assert encrypted is True and PLAIN_KEY not in stored
    assert lava._decrypt_api_key_value(stored, True) == PLAIN_KEY


class _FakeSession:
    def __init__(self, connection):
        self.connection = connection
        self.calls: list[str] = []

    def get(self, _model, _id):
        return self.connection

    def rollback(self):
        self.calls.append("rollback")

    def flush(self):
        self.calls.append("flush")

    def commit(self):
        self.calls.append("commit")


def test_the_connection_update_stores_nothing_when_the_key_cannot_be_encrypted(monkeypatch):
    lava = _lava(monkeypatch)
    from app.schemas.lava import LavaConnectionUpdate

    def failing_encrypt(_data):
        raise ValueError("cipher unavailable")

    monkeypatch.setattr(lava.security_manager, "master_cipher", SimpleNamespace(encrypt=failing_encrypt))
    audits: list = []
    monkeypatch.setattr(lava, "write_audit_log", lambda *args, **kwargs: audits.append(kwargs))
    connection = SimpleNamespace(id=7, name="old", vendor="openai", model_name="gpt-x", status="draft",
                                 api_key="", is_encrypted=False, available_models_json=None)
    db = _FakeSession(connection)
    response = lava.update_connection(
        LavaConnectionUpdate(id=7, vendor="openai", model_name="gpt-x", api_key=PLAIN_KEY),
        db, SimpleNamespace(id=1),
    )
    assert response.status_code == 500
    assert b"could not be encrypted" in response.body and b"sk-live" not in response.body
    assert connection.api_key == "" and connection.is_encrypted is False
    assert db.calls == ["rollback"] and audits == []
