# File Path: backend/tests/test_init_db_concurrency_live.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.2
# MS-D34 regression test on a real PostgreSQL (repair cycle 2, audit D I-3): four processes run the migration job
# (run_migration_job; until MS-D131 the API and the worker ran the same sequence, init_db, at start) at the same moment
# against a new, empty database.
# All four must succeed and the seed data must exist once. The test creates its own database next to the
# configured one (the configured user must be allowed to CREATE DATABASE, as in CI and compose) and drops it.

import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import psycopg2
import pytest
from psycopg2 import sql

pytestmark = pytest.mark.live

BACKEND_DIR = Path(__file__).resolve().parents[1]
EXTENSIONS_SQL = BACKEND_DIR.parent / "infra" / "postgres-init" / "001_extensions.sql"
PROCESSES = 4

# Each child imports everything first, then waits for a shared start time, so the migration jobs overlap.
CHILD = """
import sys, time
from app.db.init_db import run_migration_job
start_at = float(sys.argv[1])
time.sleep(max(0.0, start_at - time.time()))
run_migration_job()
print("init_db ok")
"""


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


def _admin_connection(dbname: str):
    conn = psycopg2.connect(dbname=dbname, **_connection_params())
    conn.autocommit = True
    return conn


def test_concurrent_init_db_on_an_empty_database_succeeds_once():
    params = _connection_params()
    base_db = os.getenv("POSTGRES_DB", "llm_finops")
    race_db = f"kd_race_{uuid.uuid4().hex[:12]}"

    admin = _admin_connection(base_db)
    try:
        with admin.cursor() as cur:
            cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(race_db)))
        race = _admin_connection(race_db)
        try:
            with race.cursor() as cur:
                cur.execute(EXTENSIONS_SQL.read_text(encoding="utf-8"))
        finally:
            race.close()

        env = {key: value for key, value in os.environ.items() if key.upper() != "DATABASE_URL"}
        env.update(
            {
                "APP_ENV": "development",
                "DATABASE_URL": (
                    f"postgresql+psycopg2://{params['user']}:{params['password']}"
                    f"@{params['host']}:{params['port']}/{race_db}"
                ),
                "PYTHONPATH": str(BACKEND_DIR),
            }
        )
        start_at = f"{time.time() + 8:.3f}"
        children = [
            subprocess.Popen(
                [sys.executable, "-c", CHILD, start_at],
                cwd=BACKEND_DIR,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            for _ in range(PROCESSES)
        ]
        outputs = [child.communicate(timeout=300)[0] for child in children]
        failures = [
            (child.returncode, output[-3000:]) for child, output in zip(children, outputs) if child.returncode != 0
        ]
        assert failures == [], failures
        assert all("init_db ok" in output for output in outputs)

        race = _admin_connection(race_db)
        try:
            with race.cursor() as cur:
                cur.execute("SELECT count(*) FROM departments WHERE name = 'Platform'")
                assert cur.fetchone()[0] == 1
                cur.execute("SELECT count(*) FROM users WHERE email = %s", (env.get("DEFAULT_ADMIN_EMAIL", "admin@example.com"),))
                assert cur.fetchone()[0] == 1
                cur.execute("SELECT version_num FROM alembic_version")
                assert len(cur.fetchall()) == 1
        finally:
            race.close()
    finally:
        with admin.cursor() as cur:
            cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(race_db)))
        admin.close()
