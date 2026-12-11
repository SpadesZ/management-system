#!/usr/bin/env bash
# File Path: scripts/ci/native_install_check.sh
# Timestamp: 2026-12-11T00:00:00+08:00
# Version: v0.1
#
# One clean native install of the backend against an empty PostgreSQL database:
# locked install -> migrations (twice) -> start API -> all backend test profiles.
# Used by CI for each cell of the supported environment matrix, and runnable locally.
#
# Needs: PYTHON (interpreter to use), POSTGRES_HOST/PORT/DB/USER/PASSWORD, REDIS_URL.
# The database must be empty. Writes its venv and logs under WORK_DIR.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PYTHON="${PYTHON:-python3}"
WORK_DIR="${WORK_DIR:-$(mktemp -d)}"
API_PORT="${API_PORT:-18001}"
: "${POSTGRES_HOST:?}" "${POSTGRES_PORT:?}" "${POSTGRES_DB:?}" "${POSTGRES_USER:?}" "${POSTGRES_PASSWORD:?}" "${REDIS_URL:?}"

export DATABASE_URL="postgresql+psycopg2://${POSTGRES_USER}:${POSTGRES_PASSWORD}@${POSTGRES_HOST}:${POSTGRES_PORT}/${POSTGRES_DB}"
export APP_ENV="${APP_ENV:-development}"
export EXPORT_DIR="${WORK_DIR}/exports"
export BASE_URL="http://127.0.0.1:${API_PORT}"
mkdir -p "$EXPORT_DIR"

echo "== environment"
"$PYTHON" --version
VENV="${WORK_DIR}/venv"
"$PYTHON" -m venv "$VENV"
PY="${VENV}/bin/python"

echo "== locked install (hashes required)"
"$PY" -m pip install --quiet --require-hashes --only-binary=:all: -r "${ROOT}/backend/requirements-dev.lock"
"$PY" -m pip freeze | sort > "${WORK_DIR}/pip-freeze.txt"

export ROOT_DIR="$ROOT"
cd "${ROOT}/backend"

echo "== database must be empty"
"$PY" - <<'PY'
import os
import psycopg2

conn = psycopg2.connect(
    host=os.environ["POSTGRES_HOST"], port=os.environ["POSTGRES_PORT"], dbname=os.environ["POSTGRES_DB"],
    user=os.environ["POSTGRES_USER"], password=os.environ["POSTGRES_PASSWORD"],
)
conn.autocommit = True
with conn.cursor() as cur:
    cur.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")
    count = cur.fetchone()[0]
    if count:
        raise SystemExit(f"database is not empty: {count} tables")
    cur.execute("SELECT version()")
    print(cur.fetchone()[0])
    with open(os.path.join(os.environ["ROOT_DIR"], "infra/postgres-init/001_extensions.sql")) as fh:
        cur.execute(fh.read())
PY

echo "== migrations: upgrade head twice, then current must equal head"
"$PY" -m alembic upgrade head
"$PY" -m alembic upgrade head
HEADS="$("$PY" -m alembic heads | awk '{print $1}' | sort)"
CURRENT="$("$PY" -m alembic current 2>/dev/null | awk '{print $1}' | sort)"
echo "heads=${HEADS} current=${CURRENT}"
if [ -z "$HEADS" ] || [ "$HEADS" != "$CURRENT" ]; then
  echo "migration check failed" >&2
  exit 1
fi

echo "== unit, contract and offline known-defect profiles"
"$PY" -m pytest -q tests/unit tests/contract tests/known_defects/test_kd_unit.py

echo "== start API"
"$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$API_PORT" > "${WORK_DIR}/api.log" 2>&1 &
API_PID=$!
trap 'kill "$API_PID" 2>/dev/null || true' EXIT
for _ in $(seq 1 60); do
  if curl -fsS "${BASE_URL}/healthz" > /dev/null 2>&1; then break; fi
  if ! kill -0 "$API_PID" 2>/dev/null; then cat "${WORK_DIR}/api.log"; exit 1; fi
  sleep 1
done
curl -fsS "${BASE_URL}/healthz"
echo

echo "== integration (existing live tests) and live known-defect profiles"
"$PY" -m pytest -q tests/test_*_live.py tests/known_defects/test_kd_live.py

echo "== native install check passed"
