# File Path: backend/tests/unit/test_m1_s2_hardening.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.2
# M1 slice S2 (docs/M1_Plan.md section 3): security fixes that need no services.
#   MS-D37  an unset APP_ENV refuses the start (was: development with a warning, every check skipped)
#   MS-D36  outside development REDIS_URL must carry a strong Redis password; compose runs Redis with one
#   MS-D106 outside development JWT_ALGORITHM is HS256, HS384 or HS512
#   MS-D122 outside development /docs, /redoc and /openapi.json are not served
#   MS-D19  audit records written during a request carry the client address
#   MS-D18  a LAVA key flagged as encrypted that does not decrypt is never used as plaintext
#   MS-D27, MS-D33 the advisories fixed by the dependency upgrade stay fixed (lock files, allowlist)
# The known-defect tests of MS-D18, D36 and D37 (tests/known_defects/test_kd_unit.py at cec588a) are replaced by
# the regression tests here, with their assertions inverted (tests/known_defects/README.md).

import json
import os
import re
import secrets
import subprocess
import sys
import urllib.parse
from pathlib import Path

import pytest
import yaml
from cryptography.fernet import Fernet

from app.core import config
from app.core.config import ALLOWED_JWT_ALGORITHMS, InsecureConfigurationError, Settings, find_insecure_settings

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
SETTING_VARS = {
    "APP_ENV",
    "DEBUG",
    "JWT_SECRET_KEY",
    "JWT_ALGORITHM",
    "MASTER_ENCRYPTION_KEY",
    "DEFAULT_ADMIN_PASSWORD",
    "DATABASE_URL",
    "POSTGRES_PASSWORD",
    "CORS_ALLOWED_ORIGINS",
    "REDIS_URL",
}
# Generated per run so no fixed secret-looking value is committed.
STRONG_REDIS_PASSWORD = "Rk7-" + secrets.token_urlsafe(18)
STRONG_REDIS_URL = f"redis://:{STRONG_REDIS_PASSWORD}@redis:6379/0"


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # no .env
    for name in SETTING_VARS:
        monkeypatch.delenv(name, raising=False)
    config.get_settings.cache_clear()
    yield
    config.get_settings.cache_clear()


def _production(**overrides) -> Settings:
    values = {
        "app_env": "production",
        "debug": False,
        "jwt_secret_key": secrets.token_urlsafe(48),
        "master_encryption_key": Fernet.generate_key().decode("ascii"),
        "default_admin_password": "A-long-admin-passphrase-2026",
        "database_url": "postgresql+psycopg2://llm_finops:S3cure-db-pass-Qv7Lr4x@db:5432/llm_finops",
        "cors_allowed_origins": "https://finops.example.com",
        "redis_url": STRONG_REDIS_URL,
    }
    values.update(overrides)
    return Settings(**values)


def _problems_naming(settings: Settings, name: str) -> list[str]:
    return [problem for problem in find_insecure_settings(settings) if problem.startswith(name)]


def test_the_strong_production_settings_of_these_tests_pass():
    assert find_insecure_settings(_production()) == []


# ---------------------------------------------------------------------------------------------------------------
# MS-D37: APP_ENV must be set explicitly.
# ---------------------------------------------------------------------------------------------------------------

ENTRY_POINTS = [
    pytest.param(["-m", "uvicorn", "app.main:app", "--port", "1"], id="api"),
    pytest.param(["-m", "app.worker"], id="worker"),
    pytest.param(["-m", "alembic", "upgrade", "head", "--sql"], id="alembic"),
    pytest.param(["-m", "app.cli", "reset-password", "--email", "a@example.com"], id="cli"),
]


def _entry_point_env(**extra: str) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key.upper() not in SETTING_VARS}
    env.update({"PYTHONPATH": str(BACKEND_DIR), **extra})
    return env


@pytest.mark.parametrize("args", ENTRY_POINTS)
def test_every_entry_point_refuses_to_start_without_app_env(args, tmp_path):
    # Run from an empty directory with the backend on PYTHONPATH, so no .env can supply APP_ENV. Alembic needs its
    # ini file, so it runs from the backend directory, which has no .env in the repository.
    cwd = BACKEND_DIR if args[1] == "alembic" else tmp_path
    if args[1] == "alembic":
        assert not (BACKEND_DIR / ".env").exists()
    result = subprocess.run(
        [sys.executable, *args], cwd=cwd, env=_entry_point_env(), capture_output=True, text=True, timeout=120
    )
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "Refusing to start with APP_ENV='(not set)'" in result.stderr
    assert config.APP_ENV_NOT_SET in result.stderr
    assert "Traceback" not in output
    assert "CREATE TABLE" not in result.stdout


def test_an_explicit_development_app_env_still_starts_alembic():
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=BACKEND_DIR,
        env=_entry_point_env(APP_ENV="development"),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "CREATE TABLE" in result.stdout


def test_regression_ms_d37_missing_app_env_is_no_longer_development():
    """Inverted known-defect test test_kd_ms_d37_missing_app_env_means_development_and_skips_every_check."""
    settings = Settings()
    with pytest.raises(InsecureConfigurationError) as excinfo:
        config.validate_runtime_settings(settings)
    assert excinfo.value.problems == [config.APP_ENV_NOT_SET]


def test_the_container_image_and_the_env_example_set_app_env():
    dockerfile = (BACKEND_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^ENV APP_ENV=production$", dockerfile, re.MULTILINE)
    example = (ROOT_DIR / ".env.example").read_text(encoding="utf-8")
    assert re.search(r"^APP_ENV=development$", example, re.MULTILINE)


# ---------------------------------------------------------------------------------------------------------------
# MS-D36: Redis password outside development.
# ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(
    "redis_url",
    [
        pytest.param("redis://redis:6379/0", id="default-no-password"),
        pytest.param("redis://default@redis:6379/0", id="user-without-password"),
        pytest.param("redis://:@redis:6379/0", id="empty-password"),
        pytest.param("redis://:short-pw@redis:6379/0", id="short"),
        pytest.param("redis://:llm_finops_redis@redis:6379/0", id="compose-example"),
        pytest.param("redis://:LLM_FINOPS_REDIS@redis:6379/0", id="compose-example-upper"),
        pytest.param("redis://:password12345!@redis:6379/0", id="common-word"),
        pytest.param("redis://:qwertyuiop123@redis:6379/0", id="keyboard-walk"),
        pytest.param(f"redis://redis:6379/0?password={STRONG_REDIS_PASSWORD}", id="query-password"),
        pytest.param(f"redis://:{STRONG_REDIS_PASSWORD}@redis:6379/0?password=x", id="query-password-override"),
        pytest.param(f"redis://:{STRONG_REDIS_PASSWORD}@redis:6379/0?username=x", id="query-username"),
        pytest.param(f"redis://:{STRONG_REDIS_PASSWORD}@redis:6379/0?%20Password=x", id="query-password-spelled"),
        pytest.param(f"rediss://:{STRONG_REDIS_PASSWORD}@redis:6380/0?ssl_cert_reqs=none", id="tls-no-cert-check"),
        pytest.param(f"rediss://:{STRONG_REDIS_PASSWORD}@redis:6380/0?ssl_cert_reqs=optional", id="tls-optional"),
        pytest.param(f"unix:///tmp/redis.sock?password={STRONG_REDIS_PASSWORD}", id="unix-socket"),
        pytest.param(f"http://:{STRONG_REDIS_PASSWORD}@redis:6379/0", id="wrong-scheme"),
        pytest.param(f"redis://:{STRONG_REDIS_PASSWORD}@redis:99999/0", id="bad-port"),
        pytest.param(f"redis://:{STRONG_REDIS_PASSWORD}@:6379/0", id="no-host"),
        pytest.param("not a url", id="not-a-url"),
    ],
)
def test_production_refuses_a_redis_url_without_a_strong_password(redis_url):
    problems = find_insecure_settings(_production(redis_url=redis_url))
    assert len(problems) == 1, problems
    assert problems[0].startswith("REDIS_URL ")
    assert STRONG_REDIS_PASSWORD not in problems[0]
    assert "llm_finops_redis" not in problems[0].lower()
    with pytest.raises(InsecureConfigurationError):
        config.validate_runtime_settings(_production(redis_url=redis_url))


@pytest.mark.parametrize(
    "redis_url",
    [
        pytest.param(STRONG_REDIS_URL, id="password"),
        pytest.param(f"redis://finops:{STRONG_REDIS_PASSWORD}@redis.internal:6379/2", id="acl-user"),
        pytest.param(f"rediss://:{STRONG_REDIS_PASSWORD}@cache.example.com:6380/0", id="tls"),
        pytest.param(f"rediss://:{STRONG_REDIS_PASSWORD}@cache.example.com:6380/0?ssl_cert_reqs=required", id="tls-req"),
        pytest.param(
            "redis://:" + urllib.parse.quote("Kx9%Qm@2/Lp:" + STRONG_REDIS_PASSWORD, safe="") + "@redis:6379/0",
            id="percent-encoded",
        ),
    ],
)
def test_production_accepts_a_redis_url_with_a_strong_password(redis_url):
    assert _problems_naming(_production(redis_url=redis_url), "REDIS_URL") == []


def test_regression_ms_d36_default_redis_url_is_refused_in_production():
    """Inverted known-defect test test_kd_ms_d36_production_settings_accept_a_redis_url_without_password."""
    assert _problems_naming(_production(redis_url="redis://redis:6379/0"), "REDIS_URL")


def test_development_does_not_check_redis_url():
    settings = Settings(app_env="development", redis_url="redis://redis:6379/0")
    assert config.validate_runtime_settings(settings) is settings


def _compose() -> dict:
    return yaml.safe_load((ROOT_DIR / "docker-compose.yml").read_text(encoding="utf-8"))


def test_compose_redis_requires_a_password_and_the_backend_uses_it():
    redis_service = _compose()["services"]["redis"]
    command = " ".join(redis_service["command"]) if isinstance(redis_service["command"], list) else redis_service["command"]
    assert "--requirepass" in command
    assert "REDISCLI_AUTH" in redis_service["environment"]
    # The health check authenticates (redis-cli reads REDISCLI_AUTH); a passwordless ping would answer NOAUTH.
    assert "redis-cli" in " ".join(redis_service["healthcheck"]["test"])
    example = dict(
        line.split("=", 1)
        for line in (ROOT_DIR / ".env.example").read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#") and "=" in line
    )
    redis_password = example["REDIS_PASSWORD"]
    assert redis_password
    from redis.connection import parse_url

    assert parse_url(example["REDIS_URL"])["password"] == redis_password
    # The example value is for development only: production refuses it.
    assert _problems_naming(_production(redis_url=example["REDIS_URL"]), "REDIS_URL")


# ---------------------------------------------------------------------------------------------------------------
# MS-D106: JWT_ALGORITHM allowlist outside development.
# ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("algorithm", ["none", "None", "NONE", "", "RS256", "ES256", "PS256", "hs256", " HS256", "HS256 ", "HS1"])
def test_production_refuses_a_jwt_algorithm_outside_the_allowlist(algorithm):
    problems = _problems_naming(_production(jwt_algorithm=algorithm), "JWT_ALGORITHM")
    assert problems == ["JWT_ALGORITHM must be one of HS256, HS384, HS512."]
    assert len(find_insecure_settings(_production(jwt_algorithm=algorithm))) == 1


@pytest.mark.parametrize("algorithm", ALLOWED_JWT_ALGORITHMS)
def test_production_accepts_the_hmac_algorithms(algorithm):
    assert find_insecure_settings(_production(jwt_algorithm=algorithm)) == []


def test_development_does_not_check_jwt_algorithm():
    settings = Settings(app_env="development", jwt_algorithm="none")
    assert config.validate_runtime_settings(settings) is settings


# ---------------------------------------------------------------------------------------------------------------
# MS-D122: no API documentation outside development.
# ---------------------------------------------------------------------------------------------------------------

DOCS_PROBE = """
import json, sys
from starlette.testclient import TestClient
from app.main import app
client = TestClient(app)  # no context manager: the lifespan (database) does not run
statuses = {path: client.get(path).status_code for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect")}
print(json.dumps({"statuses": statuses, "root": client.get("/").json()}))
"""


def _docs_probe(env: dict[str, str]) -> dict:
    result = subprocess.run(
        [sys.executable, "-W", "ignore", "-c", DOCS_PROBE],
        cwd=BACKEND_DIR,
        env=_entry_point_env(**env),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


def _strong_production_env() -> dict[str, str]:
    return {
        "APP_ENV": "production",
        "DEBUG": "false",
        "JWT_SECRET_KEY": secrets.token_urlsafe(48),
        "MASTER_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii"),
        "DEFAULT_ADMIN_PASSWORD": "A-long-admin-passphrase-2026",
        # M1 follow-up (MS-D131): the API is a runtime process; it gets its runtime login, never DATABASE_URL.
        "APP_DATABASE_URL": "postgresql+psycopg2://ms_app_login:S3cure-db-pass-Qv7Lr4x@127.0.0.1:1/llm_finops",
        "CORS_ALLOWED_ORIGINS": "https://finops.example.com",
        "REDIS_URL": STRONG_REDIS_URL,
    }


@pytest.mark.parametrize("app_env", ["production", "staging"])
def test_production_serves_no_api_documentation(app_env):
    probe = _docs_probe({**_strong_production_env(), "APP_ENV": app_env})
    assert probe["statuses"] == {"/docs": 404, "/redoc": 404, "/openapi.json": 404, "/docs/oauth2-redirect": 404}
    assert "docs" not in probe["root"]


def test_development_still_serves_the_api_documentation():
    probe = _docs_probe({"APP_ENV": "development"})
    assert probe["statuses"]["/docs"] == 200
    assert probe["statuses"]["/redoc"] == 200
    assert probe["statuses"]["/openapi.json"] == 200
    assert probe["root"]["docs"] == "/docs"


# ---------------------------------------------------------------------------------------------------------------
# MS-D19: audit records carry the client address of the request.
# ---------------------------------------------------------------------------------------------------------------

class _CollectingSession:
    def __init__(self) -> None:
        self.added: list = []

    def add(self, obj) -> None:
        self.added.append(obj)


def _audit(db, ip_address=None) -> None:
    from app.core.audit import write_audit_log

    write_audit_log(
        db,
        actor_user_id=1,
        action="TEST",
        resource_type="tests",
        resource_id="1",
        source="API",
        ip_address=ip_address,
        before_json=None,
        after_json=None,
    )


def _audit_app():
    from fastapi import FastAPI

    from app.core.audit import RequestClientAddressMiddleware

    app = FastAPI()
    app.add_middleware(RequestClientAddressMiddleware)
    sessions: list[_CollectingSession] = []

    @app.post("/sync")
    def sync_endpoint() -> dict:  # runs in the thread pool
        db = _CollectingSession()
        _audit(db)
        sessions.append(db)
        return {"ip": db.added[0].ip_address}

    @app.post("/async")
    async def async_endpoint() -> dict:
        db = _CollectingSession()
        _audit(db)
        return {"ip": db.added[0].ip_address}

    @app.post("/explicit")
    def explicit_endpoint() -> dict:
        db = _CollectingSession()
        _audit(db, ip_address="198.51.100.9")
        return {"ip": db.added[0].ip_address}

    return app


@pytest.mark.parametrize(
    ("client_host", "expected"),
    [
        ("203.0.113.7", "203.0.113.7"),
        ("2001:db8::1", "2001:db8::1"),
        ("2001:0db8:0000:0000:0000:0000:0000:0001", "2001:db8::1"),
        ("testclient", None),
        ("x" * 200, None),
    ],
)
@pytest.mark.parametrize("endpoint", ["/sync", "/async"])
def test_audit_records_written_in_a_request_carry_the_client_address(client_host, expected, endpoint):
    from starlette.testclient import TestClient

    client = TestClient(_audit_app(), client=(client_host, 40000))
    response = client.post(endpoint)
    assert response.status_code == 200
    assert response.json() == {"ip": expected}


def test_an_address_given_by_the_caller_wins():
    from starlette.testclient import TestClient

    client = TestClient(_audit_app(), client=("203.0.113.7", 40000))
    assert client.post("/explicit").json() == {"ip": "198.51.100.9"}


def test_outside_a_request_the_address_stays_empty():
    from app.core.audit import current_client_address

    db = _CollectingSession()
    _audit(db)
    assert db.added[0].ip_address is None
    assert current_client_address() is None


def test_the_api_installs_the_client_address_middleware(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    from app.core.audit import RequestClientAddressMiddleware
    from app.main import app

    assert any(middleware.cls is RequestClientAddressMiddleware for middleware in app.user_middleware)


# ---------------------------------------------------------------------------------------------------------------
# MS-D18: a LAVA key flagged as encrypted that does not decrypt is not used.
# ---------------------------------------------------------------------------------------------------------------

def _decrypt_functions(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    from app.api.routers import lava
    from app.services import assistant

    return [lava._decrypt_api_key_value, assistant._decrypt_api_key_value]


@pytest.mark.parametrize(
    "stored",
    ["sk-plain-legacy-key", "gAAAAAbogus", "AIzaSyD-plain-google-key", "  sk-or-v1-plain  ", "\u00e9\u00e9"],
)
def test_regression_ms_d18_undecryptable_flagged_value_is_never_returned(monkeypatch, stored):
    """Inverted known-defect test test_kd_ms_d18_lava_decrypt_returns_plaintext_when_flagged_encrypted."""
    for decrypt in _decrypt_functions(monkeypatch):
        assert decrypt(stored, True) == ""


def test_lava_keys_that_decrypt_and_unflagged_keys_are_unchanged(monkeypatch):
    from app.core.security import security_manager

    for decrypt in _decrypt_functions(monkeypatch):
        token = security_manager.master_cipher.encrypt(b"sk-real-key").decode("ascii")
        assert decrypt(token, True) == "sk-real-key"
        assert decrypt("sk-unflagged", False) == "sk-unflagged"
        assert decrypt(None, True) == ""
        assert decrypt("", True) == ""


def test_an_undecryptable_key_is_logged_without_its_value(monkeypatch, caplog):
    import logging

    for decrypt in _decrypt_functions(monkeypatch):
        caplog.clear()
        with caplog.at_level(logging.WARNING):
            assert decrypt("sk-plain-legacy-key", True) == ""
        assert "could not be decrypted" in caplog.text
        assert "sk-plain-legacy-key" not in caplog.text


# ---------------------------------------------------------------------------------------------------------------
# MS-D27 (starlette, python-multipart, orjson) and MS-D33 (pytest): the fixed advisories stay fixed.
# ---------------------------------------------------------------------------------------------------------------

def _locked_versions(lock: str) -> dict[str, str]:
    text = (BACKEND_DIR / lock).read_text(encoding="utf-8")
    return {name.lower(): version for name, version in re.findall(r"^([A-Za-z0-9_.-]+)==([^\s\\]+)", text, re.MULTILINE)}


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", text)[:3])


@pytest.mark.parametrize("lock", ["requirements.lock", "requirements-dev.lock"])
def test_locks_carry_the_fixed_versions(lock):
    versions = _locked_versions(lock)
    # Smallest versions without the advisories of MS-D27 (pip-audit 2.9.0, 2026-12-20).
    assert _version(versions["starlette"]) >= (1, 3, 1)
    assert _version(versions["python-multipart"]) >= (0, 0, 31)
    # orjson was a direct dependency nothing imports; three of its advisories have no fixed version, so it is gone.
    assert "orjson" not in versions
    if lock == "requirements-dev.lock":
        assert _version(versions["pytest"]) >= (9, 0, 3)  # MS-D33


def test_orjson_is_not_imported_by_the_backend():
    sources = [path for path in (BACKEND_DIR / "app").rglob("*.py")]
    assert sources
    assert not [path for path in sources if re.search(r"^\s*(import|from)\s+orjson\b", path.read_text(encoding="utf-8"), re.MULTILINE)]


def test_allowlist_keeps_only_the_python_jose_advisories():
    text = (BACKEND_DIR / "security" / "pip-audit-allowlist.txt").read_text(encoding="utf-8")
    ids = [line.split("#", 1)[0].split()[0] for line in text.splitlines() if line.split("#", 1)[0].strip()]
    # MS-D27: only python-jose and its ecdsa remain (no fixed version; replacing JWT waits for PX-2).
    assert sorted(ids) == ["PYSEC-2026-1325", "PYSEC-2026-4298"]
