#!/usr/bin/env bash
# File Path: scripts/ci/native_install_check.sh
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.3
#
# One clean native install of the backend against an empty PostgreSQL database:
# locked install -> migrations (twice) -> migration job -> start API (runtime login only) -> partition
# maintenance job -> all backend test profiles.
# M1 follow-up (MS-D131, SAI P6.10): the API never migrates; the migration job (python -m app.migrate) is the only
# process with DATABASE_URL, and the API and the maintenance job start without DATABASE_URL and POSTGRES_PASSWORD.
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

echo "== migration job (python -m app.migrate: migrations, partitions, seed; MS-D131), twice"
"$PY" -m app.migrate
"$PY" -m app.migrate

echo "== runtime database logins (M1 S4, SAI P6.10): the API runs as a member of ms_app, not as the table owner"
# Random passwords for this run only; the logins are passed to the API process alone, not to the test processes.
RUNTIME_SUFFIX="$(openssl rand -hex 4)"
APP_DB_LOGIN="ms_app_ci_${RUNTIME_SUFFIX}"
WORKER_DB_LOGIN="ms_worker_ci_${RUNTIME_SUFFIX}"
MAINT_DB_LOGIN="ms_maintenance_ci_${RUNTIME_SUFFIX}"
APP_DB_PASSWORD="Rt-$(openssl rand -hex 16)-Ap"
WORKER_DB_PASSWORD="Rt-$(openssl rand -hex 16)-Wk"
MAINT_DB_PASSWORD="Rt-$(openssl rand -hex 16)-Mn"
APP_DB_LOGIN="$APP_DB_LOGIN" WORKER_DB_LOGIN="$WORKER_DB_LOGIN" APP_DB_PASSWORD="$APP_DB_PASSWORD" \
WORKER_DB_PASSWORD="$WORKER_DB_PASSWORD" MAINT_DB_LOGIN="$MAINT_DB_LOGIN" MAINT_DB_PASSWORD="$MAINT_DB_PASSWORD" \
"$PY" - <<'PY'
import os
import psycopg2
from psycopg2 import sql

conn = psycopg2.connect(
    host=os.environ["POSTGRES_HOST"], port=os.environ["POSTGRES_PORT"], dbname=os.environ["POSTGRES_DB"],
    user=os.environ["POSTGRES_USER"], password=os.environ["POSTGRES_PASSWORD"],
)
conn.autocommit = True
with conn.cursor() as cur:
    for login, password, group in (
        (os.environ["APP_DB_LOGIN"], os.environ["APP_DB_PASSWORD"], "ms_app"),
        (os.environ["WORKER_DB_LOGIN"], os.environ["WORKER_DB_PASSWORD"], "ms_worker"),
        (os.environ["MAINT_DB_LOGIN"], os.environ["MAINT_DB_PASSWORD"], "ms_maintenance"),
    ):
        cur.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s IN ROLE {}").format(sql.Identifier(login), sql.Identifier(group)), (password,))
        print(f"created {login} in {group}")
PY
RUNTIME_DB_ENV=(
  "APP_DATABASE_URL=postgresql+psycopg2://${APP_DB_LOGIN}:${APP_DB_PASSWORD}@${POSTGRES_HOST}:${POSTGRES_PORT}/${POSTGRES_DB}"
  "WORKER_DATABASE_URL=postgresql+psycopg2://${WORKER_DB_LOGIN}:${WORKER_DB_PASSWORD}@${POSTGRES_HOST}:${POSTGRES_PORT}/${POSTGRES_DB}"
)

echo "== unit, contract and offline known-defect profiles"
"$PY" -m pytest -q tests/unit tests/contract tests/known_defects/test_kd_unit.py

echo "== partition maintenance job as ms_maintenance, without the migrator's credentials (MS-D131)"
env -u DATABASE_URL -u POSTGRES_PASSWORD \
  "MAINTENANCE_DATABASE_URL=postgresql+psycopg2://${MAINT_DB_LOGIN}:${MAINT_DB_PASSWORD}@${POSTGRES_HOST}:${POSTGRES_PORT}/${POSTGRES_DB}" \
  "$PY" -m app.maintenance > "${WORK_DIR}/maintenance.log" 2>&1 || { cat "${WORK_DIR}/maintenance.log"; exit 1; }
cat "${WORK_DIR}/maintenance.log"
if grep -q "not isolated as ms_maintenance" "${WORK_DIR}/maintenance.log"; then
  echo "the maintenance job did not run as ms_maintenance" >&2; exit 1
fi

echo "== start API (runtime login only: no DATABASE_URL, no POSTGRES_PASSWORD; MS-D131)"
env -u DATABASE_URL -u POSTGRES_PASSWORD "${RUNTIME_DB_ENV[@]}" \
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
if ! grep -q "not isolated as ms_app" "${WORK_DIR}/api.log"; then
  echo "API runs as ms_app through APP_DATABASE_URL"
else
  echo "the API did not run as ms_app" >&2; cat "${WORK_DIR}/api.log" >&2; exit 1
fi
if grep -q -e "Running upgrade" -e "the migrator's credentials" "${WORK_DIR}/api.log"; then
  echo "the API migrated or held the migrator's credentials" >&2; cat "${WORK_DIR}/api.log" >&2; exit 1
fi

echo "== integration (existing live tests) and live known-defect profiles"
# M1 S4 (MS-BE-010): every Redis key the live profiles touch is recorded and checked for the t:{tenant_id}: prefix.
REDIS_KEYS_FILE="${WORK_DIR}/redis-keys.txt"
"$PY" "${ROOT}/scripts/ci/redis_tenant_prefix_check.py" --record "$REDIS_KEYS_FILE" > "${WORK_DIR}/redis-monitor.log" 2>&1 &
MONITOR_PID=$!
trap 'kill "$API_PID" "$MONITOR_PID" 2>/dev/null || true' EXIT
for _ in $(seq 1 30); do
  if grep -q recording "${WORK_DIR}/redis-monitor.log" 2>/dev/null; then break; fi
  sleep 1
done
"$PY" -m pytest -q tests/test_*_live.py tests/known_defects/test_kd_live.py
kill "$MONITOR_PID" 2>/dev/null || true

echo "== Redis keys touched by the live profiles all start with t:{tenant_id}: (MS-BE-010)"
"$PY" "${ROOT}/scripts/ci/redis_tenant_prefix_check.py" --check "$REDIS_KEYS_FILE"

echo "== native install check passed"
