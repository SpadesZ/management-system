# File Path: backend/tests/unit/test_startup_refusal.py
# Timestamp: 2026-12-11T00:00:00+08:00
# Version: v0.1
# Entry points refuse unsafe production settings with a plain explanation and exit code 1 (audit L-8),
# and Alembic applies the same validation even when DATABASE_URL is set directly (audit L-7).
# Runs the real entry points in subprocesses; needs no database (Alembic runs in offline --sql mode).

import os
import subprocess
import sys
from pathlib import Path

import pytest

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
