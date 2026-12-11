#!/usr/bin/env bash
# File Path: scripts/ci/compose_check.sh
# Timestamp: 2026-12-11T00:00:00+08:00
# Version: v0.2
#
# Clean Docker Compose install: build images from the lockfiles, start the stack on empty
# volumes, run the live test profiles, then prove production mode refuses example settings.
# Needs: docker compose, and a Python with backend/requirements-dev.lock installed as PY.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PY="${PY:-python3}"
PROJECT="${COMPOSE_PROJECT_NAME:-msci}"
COMPOSE=(docker compose -p "$PROJECT")
cd "$ROOT"

if [ ! -f .env ]; then
  cp .env.example .env
  CREATED_ENV=1
fi
cleanup() {
  local status=$?
  "${COMPOSE[@]}" logs backend > "${LOG_DIR:-/tmp}/compose-backend.log" 2>&1 || true
  if [ "$status" -ne 0 ]; then
    echo "== compose check failed (exit ${status}); container status and last backend/worker log lines:"
    "${COMPOSE[@]}" ps -a || true
    "${COMPOSE[@]}" logs --tail 60 backend worker || true
  fi
  "${COMPOSE[@]}" down -v --remove-orphans > /dev/null 2>&1 || true
  if [ "${CREATED_ENV:-0}" = "1" ]; then rm -f .env; fi
}
trap cleanup EXIT

echo "== build from lockfiles"
"${COMPOSE[@]}" down -v --remove-orphans > /dev/null 2>&1 || true
if [ "${SKIP_BUILD:-0}" = "1" ]; then
  echo "SKIP_BUILD=1: using images already built as ${PROJECT}-backend, ${PROJECT}-worker, ${PROJECT}-frontend"
else
  "${COMPOSE[@]}" build --pull backend worker frontend
fi

echo "== start stack on empty volumes"
"${COMPOSE[@]}" up -d --no-build postgres redis backend worker frontend
for _ in $(seq 1 90); do
  if curl -fsS http://127.0.0.1:18001/healthz > /dev/null 2>&1; then break; fi
  sleep 2
done
curl -fsS http://127.0.0.1:18001/healthz
echo
for _ in $(seq 1 60); do
  if curl -fsS http://127.0.0.1:5173/ > /dev/null 2>&1; then break; fi
  sleep 2
done
curl -fsS http://127.0.0.1:5173/ | grep -q '<div id="app"' && echo "frontend serves index.html"

echo "== live test profiles against the compose stack"
cd backend
BASE_URL=http://127.0.0.1:18001 POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=5432 \
  "$PY" -m pytest -q tests/test_*_live.py tests/known_defects/test_kd_live.py
cd "$ROOT"

echo "== production mode must refuse the example settings"
set +e
OUTPUT="$("${COMPOSE[@]}" run --rm --no-deps -e APP_ENV=production backend 2>&1)"
STATUS=$?
set -e
echo "$OUTPUT" | tail -12
if [ "$STATUS" -eq 0 ] || ! echo "$OUTPUT" | grep -q "Refusing to start with APP_ENV='production'"; then
  echo "production startup was not refused" >&2
  exit 1
fi
echo "== compose check passed"
