# File Path: backend/tests/unit/test_startup_refusal.py
# Timestamp: 2026-12-16T12:00:00+08:00
# Version: v0.3
# Entry points refuse unsafe production settings with a plain explanation and exit code 1 (audit L-8),
# and Alembic applies the same validation even when DATABASE_URL is set directly (audit L-7).
# Repair cycle 2: settings with an invalid format are refused the same way (names only, no traceback), and
# Alembic connects with exactly the URL the validated settings resolved (no case-sensitive second lookup).
# Runs the real entry points in subprocesses; needs no database (Alembic runs in offline --sql mode, or
# online against a closed local port to show which URL it uses).

import os
import secrets
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

BACKEND_DIR = Path(__file__).resolve().parents[2]
REFUSAL = "Refusing to start with APP_ENV="
SETTING_VARS = (
    "APP_ENV",
    "DEBUG",
    "JWT_SECRET_KEY",
    "MASTER_ENCRYPTION_KEY",
    "DEFAULT_ADMIN_PASSWORD",
    "DATABASE_URL",
    "POSTGRES_PASSWORD",
    "CORS_ALLOWED_ORIGINS",
)
EXAMPLE_DATABASE_URL = "postgresql+psycopg2://llm_finops:llm_finops@127.0.0.1:1/llm_finops"


def _run(args: list[str], app_env: str) -> subprocess.CompletedProcess:
    env = {key: value for key, value in os.environ.items() if key not in SETTING_VARS}
    env.update(
        {
            "APP_ENV": app_env,
            # Explicit example values, so a developer's local .env cannot make the refusal case pass.
            "JWT_SECRET_KEY": "replace-with-strong-secret",
            "DATABASE_URL": EXAMPLE_DATABASE_URL,
            "PYTHONPATH": str(BACKEND_DIR),
        }
    )
    return subprocess.run(
        [sys.executable, *args], cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=120
    )


@pytest.mark.parametrize(
    "args",
    [
        pytest.param(["-m", "uvicorn", "app.main:app", "--port", "1"], id="api"),
        pytest.param(["-m", "app.worker"], id="worker"),
        pytest.param(["-m", "alembic", "upgrade", "head", "--sql"], id="alembic"),
        # Root-cause fix 2026-12-16: the reset-password CLI is an entry point too.
        pytest.param(["-m", "app.cli", "reset-password", "--email", "a@example.com"], id="cli"),
    ],
)
@pytest.mark.parametrize("app_env", ["production", "staging"])
def test_unsafe_production_start_prints_only_the_explanation(args, app_env):
    result = _run(args, app_env)
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert f"{REFUSAL}{app_env!r}" in result.stderr
    assert "JWT_SECRET_KEY still has the example value" in result.stderr
    assert "Traceback" not in output
    assert "replace-with-strong-secret" not in output
    assert "llm_finops@" not in output


def test_alembic_in_development_still_runs_with_database_url_from_environment():
    result = _run(["-m", "alembic", "upgrade", "head", "--sql"], "development")
    assert result.returncode == 0, result.stderr
    assert "CREATE TABLE" in result.stdout
    assert REFUSAL not in result.stderr


ENTRY_POINTS = [
    pytest.param(["-m", "uvicorn", "app.main:app", "--port", "1"], id="api"),
    pytest.param(["-m", "app.worker"], id="worker"),
    pytest.param(["-m", "alembic", "upgrade", "head", "--sql"], id="alembic"),
]


@pytest.mark.parametrize("args", ENTRY_POINTS)
@pytest.mark.parametrize("app_env", ["development", "production"])
@pytest.mark.parametrize(
    ("name", "value"),
    [("DEBUG", "leaky-debug-value"), ("DEBUG", " true"), ("JWT_EXPIRE_MINUTES", "leaky-minutes")],
)
def test_invalid_setting_format_prints_only_the_setting_names(args, app_env, name, value):
    """A value pydantic cannot parse (e.g. DEBUG=' true') is refused like an unsafe one: names only, exit 1."""
    env = {key: val for key, val in os.environ.items() if key not in SETTING_VARS and key != name}
    env.update({"APP_ENV": app_env, "DATABASE_URL": EXAMPLE_DATABASE_URL, "PYTHONPATH": str(BACKEND_DIR), name: value})
    result = subprocess.run(
        [sys.executable, *args], cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=120
    )
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "Traceback" not in output
    assert "Refusing to start: invalid format for these settings" in result.stderr
    assert f"  - {name}" in result.stderr
    assert value.strip() not in output
    assert "llm_finops@" not in output


def _closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _strong_production_env() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key.upper() not in SETTING_VARS}
    env.update(
        {
            "APP_ENV": "production",
            "DEBUG": "false",
            "JWT_SECRET_KEY": secrets.token_urlsafe(48),
            "MASTER_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii"),
            "DEFAULT_ADMIN_PASSWORD": "Tr4il-Mix-Orbit-91",
            "CORS_ALLOWED_ORIGINS": "https://finops.example.com",
            "PYTHONPATH": str(BACKEND_DIR),
        }
    )
    return env


@pytest.mark.parametrize("weak_first", [True, False], ids=["weak-upper-first", "strong-lower-first"])
def test_alembic_uses_exactly_the_validated_database_url(weak_first):
    """Audit D L-1: DATABASE_URL (weak) and database_url (strong) both set; Alembic must use what Settings used."""
    weak_port, strong_port = _closed_port(), _closed_port()
    while strong_port == weak_port:
        strong_port = _closed_port()
    weak_url = f"postgresql+psycopg2://llm_finops:llm_finops@127.0.0.1:{weak_port}/llm_finops"
    strong_url = f"postgresql+psycopg2://llm_finops:Tr4il-Mix-Orbit-91@127.0.0.1:{strong_port}/llm_finops"
    pairs = [("DATABASE_URL", weak_url), ("database_url", strong_url)]
    if not weak_first:
        pairs.reverse()
    env = _strong_production_env()
    for key, value in pairs:  # insertion order decides which one pydantic-settings reads
        env[key] = value

    resolved = subprocess.run(
        [sys.executable, "-c", "from app.core.config import Settings; print(Settings().database_url)"],
        cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=120,
    )
    assert resolved.returncode == 0, resolved.stderr
    resolved_url = resolved.stdout.strip()
    assert resolved_url in (weak_url, strong_url)

    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=120,
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0, output  # nothing listens on either port
    # Round 4 (Q9-5): the same setting under two spellings with different values is refused in every order, before
    # any connection is attempted (before, the order decided which URL was used; the weak one was still refused, the
    # strong one was used). Stricter than before: neither URL is used.
    assert result.returncode == 1, output
    assert "DATABASE_URL is set more than once with different values" in result.stderr
    assert f"port {weak_port}" not in output
    assert f"port {strong_port}" not in output
    assert weak_url not in output and strong_url not in output
