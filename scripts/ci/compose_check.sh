#!/usr/bin/env bash
# File Path: scripts/ci/compose_check.sh
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.5
#
# Clean Docker Compose install: build images from the lockfiles, start the stack on empty
# volumes, run the live test profiles, then prove production mode refuses example settings.
# Needs: docker compose, and a Python with backend/requirements-dev.lock installed as PY.
# Host ports default to the ones in docker-compose.yml; BACKEND_PORT, FRONTEND_PORT and POSTGRES_HOST_PORT
# only need to be set when a compose override (COMPOSE_FILE) publishes the services on other ports.
# Every check fails the script: no "cmd && echo ok" lists, whose failure set -e ignores.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PY="${PY:-python3}"
PROJECT="${COMPOSE_PROJECT_NAME:-msci}"
BACKEND_PORT="${BACKEND_PORT:-18001}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"
POSTGRES_HOST_PORT="${POSTGRES_HOST_PORT:-5432}"
COMPOSE=(docker compose -p "$PROJECT")
cd "$ROOT"

if [ ! -f .env ]; then
  cp .env.example .env
  CREATED_ENV=1
fi
cleanup() {
  local status=$?
  "${COMPOSE[@]}" logs migrate backend > "${LOG_DIR:-/tmp}/compose-backend.log" 2>&1 || true
  if [ "$status" -ne 0 ]; then
    echo "== compose check failed (exit ${status}); container status and last backend/worker log lines:"
    "${COMPOSE[@]}" ps -a || true
    "${COMPOSE[@]}" logs --tail 60 migrate backend worker || true
  fi
  "${COMPOSE[@]}" down -v --remove-orphans > /dev/null 2>&1 || true
  if [ "${CREATED_ENV:-0}" = "1" ]; then rm -f .env; fi
}
trap cleanup EXIT

echo "== build from lockfiles"
"${COMPOSE[@]}" down -v --remove-orphans > /dev/null 2>&1 || true
if [ "${SKIP_BUILD:-0}" = "1" ]; then
  echo "SKIP_BUILD=1: using images already built as ${PROJECT}-migrate, ${PROJECT}-backend, ${PROJECT}-worker, ${PROJECT}-frontend"
else
  "${COMPOSE[@]}" build --pull migrate backend worker frontend
fi

echo "== start stack on empty volumes"
"${COMPOSE[@]}" up -d --no-build postgres redis backend worker frontend
for _ in $(seq 1 90); do
  if curl -fsS "http://127.0.0.1:${BACKEND_PORT}/healthz" > /dev/null 2>&1; then break; fi
  sleep 2
done
curl -fsS "http://127.0.0.1:${BACKEND_PORT}/healthz"
echo
# M1 follow-up (MS-D131): the one-shot migration job ran first and completed; the backend did not migrate.
MIGRATE_STATE="$(docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' "$("${COMPOSE[@]}" ps -a -q migrate)")"
echo "migrate service: ${MIGRATE_STATE}"
if [ "$MIGRATE_STATE" != "exited 0" ]; then
  echo "the migrate service did not complete successfully" >&2
  exit 1
fi
if ! "${COMPOSE[@]}" logs migrate | grep -q "migration job done"; then
  echo "the migrate service did not run the migration job" >&2
  exit 1
fi
if "${COMPOSE[@]}" logs backend | grep -q "Running upgrade"; then
  echo "the backend ran migrations itself" >&2
  exit 1
fi
for _ in $(seq 1 60); do
  if curl -fsS "http://127.0.0.1:${FRONTEND_PORT}/" > /dev/null 2>&1; then break; fi
  sleep 2
done
if ! FRONTEND_HTML="$(curl -fsS "http://127.0.0.1:${FRONTEND_PORT}/")"; then
  echo "frontend is not serving on port ${FRONTEND_PORT}" >&2
  exit 1
fi
if ! grep -q '<div id="app"' <<< "$FRONTEND_HTML"; then
  echo "frontend answered, but not with the app's index.html" >&2
  exit 1
fi
echo "frontend serves index.html"

echo "== published ports listen on 127.0.0.1 only (the seed admin login is public)"
for SERVICE_PORT in "postgres 5432" "redis 6379" "backend 8000" "frontend 5173"; do
  # shellcheck disable=SC2086
  BOUND="$("${COMPOSE[@]}" port ${SERVICE_PORT})"
  echo "${SERVICE_PORT%% *}: ${BOUND}"
  case "$BOUND" in
    127.0.0.1:*) ;;
    *) echo "${SERVICE_PORT%% *} is published on '${BOUND}', expected 127.0.0.1" >&2; exit 1 ;;
  esac
done

echo "== Redis refuses commands without the password (M1 slice S2, MS-D36)"
NOAUTH_OUTPUT="$("${COMPOSE[@]}" exec -T redis sh -c 'env -u REDISCLI_AUTH redis-cli ping' 2>&1 || true)"
echo "without password: ${NOAUTH_OUTPUT}"
if ! grep -q "NOAUTH" <<< "$NOAUTH_OUTPUT"; then
  echo "Redis answered a command without authentication" >&2
  exit 1
fi
AUTH_OUTPUT="$("${COMPOSE[@]}" exec -T redis redis-cli ping 2>&1)"
echo "with password: ${AUTH_OUTPUT}"
if [ "$AUTH_OUTPUT" != "PONG" ]; then
  echo "Redis did not answer with the password from .env" >&2
  exit 1
fi

echo "== live test profiles against the compose stack"
cd backend
# Some live tests import the backend settings in this (host) process, which has no .env in backend/. Since M1 slice
# S2 (MS-D37) an unset APP_ENV refuses to start, so say explicitly that this is the development stack.
APP_ENV=development BASE_URL="http://127.0.0.1:${BACKEND_PORT}" POSTGRES_HOST=127.0.0.1 \
  POSTGRES_PORT="${POSTGRES_HOST_PORT}" "$PY" -m pytest -q tests/test_*_live.py tests/known_defects/test_kd_live.py
cd "$ROOT"

echo "== production mode must refuse the example settings"
set +e
OUTPUT="$("${COMPOSE[@]}" run --rm --no-deps -e APP_ENV=production backend 2>&1)"
STATUS=$?
set -e
echo "$OUTPUT" | tail -12
if [ "$STATUS" -ne 1 ] || ! echo "$OUTPUT" | grep -q "Refusing to start with APP_ENV='production'"; then
  echo "production startup was not refused with exit code 1 (got ${STATUS})" >&2
  exit 1
fi

# Every other setting is strong in the runs below, so the only reason to refuse is the DATABASE_URL
# (M0 gate S1; repair cycle 3: ?password=, repair cycle 4: keys with spaces or control characters, and a
# fullwidth example password that PostgreSQL's SASLprep turns back into llm_finops).
STRONG_DB_PASSWORD="Tr4il-Mix-Orbit-$(openssl rand -hex 6)"
# M1 slice S2 (MS-D36): production also checks REDIS_URL, so the runs below give a strong one unless the run is
# about REDIS_URL.
STRONG_REDIS_URL="redis://:Rk7-Ember-Kite-$(openssl rand -hex 8)@redis:6379/0"
# M1 follow-up (MS-D131): DATABASE_URL is the migration job's setting, so these runs use the migrate service.
refuse_database_url() {
  local label="$1" database_url="$2" expected="$3" redis_url="${4:-${STRONG_REDIS_URL}}" output status
  echo "== production mode must refuse DATABASE_URL: ${label}"
  set +e
  output="$("${COMPOSE[@]}" run --rm --no-deps \
    -e APP_ENV=production -e DEBUG=false \
    -e JWT_SECRET_KEY="$(openssl rand -hex 48)" \
    -e MASTER_ENCRYPTION_KEY="$("$PY" -c 'import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())')" \
    -e DEFAULT_ADMIN_PASSWORD="Vq9-$(openssl rand -hex 10)-Zk" \
    -e POSTGRES_PASSWORD="${STRONG_DB_PASSWORD}" \
    -e CORS_ALLOWED_ORIGINS=https://finops.example.com \
    -e DATABASE_URL="${database_url}" \
    -e REDIS_URL="${redis_url}" \
    migrate 2>&1)"
  status=$?
  set -e
  echo "$output" | grep -v -e "${STRONG_DB_PASSWORD}" -e "${STRONG_REDIS_URL}" | tail -6
  if [ "$status" -ne 1 ] || ! echo "$output" | grep -q "${expected}"; then
    echo "DATABASE_URL (${label}) was not refused with exit code 1 (got ${status})" >&2
    exit 1
  fi
  if [ "$(echo "$output" | grep -c "^ *- ")" -ne 1 ]; then
    echo "expected exactly one refused setting in the output" >&2
    echo "$output" | grep -v -e "${STRONG_DB_PASSWORD}" -e "${STRONG_REDIS_URL}" >&2
    exit 1
  fi
}
DB_URL_BASE="postgresql+psycopg2://llm_finops:${STRONG_DB_PASSWORD}@postgres:5432/llm_finops"
CREDENTIALS_REFUSED="DATABASE_URL must not set connection credentials as query parameters"
refuse_database_url "?password=" "${DB_URL_BASE}?password=llm_finops" "${CREDENTIALS_REFUSED}"
refuse_database_url "?+password= (space before the key)" "${DB_URL_BASE}?+password=llm_finops" "${CREDENTIALS_REFUSED}"
refuse_database_url "?password%20= (space after the key)" "${DB_URL_BASE}?password%20=llm_finops" "${CREDENTIALS_REFUSED}"
refuse_database_url "?%0Bpassword= (vertical tab)" "${DB_URL_BASE}?%0Bpassword=llm_finops" "${CREDENTIALS_REFUSED}"
FULLWIDTH_EXAMPLE="$("$PY" -c 'import urllib.parse;print(urllib.parse.quote("ｌｌｍ＿ｆｉｎｏｐｓ­­", safe=""))')"
refuse_database_url "fullwidth example password with soft hyphens" \
  "postgresql+psycopg2://llm_finops:${FULLWIDTH_EXAMPLE}@postgres:5432/llm_finops" \
  "DATABASE_URL uses an empty, short"
# The only refused setting is the REDIS_URL of .env.example (the development example password).
EXAMPLE_REDIS_URL="$(grep '^REDIS_URL=' .env.example | cut -d= -f2-)"
refuse_database_url "strong DATABASE_URL, example REDIS_URL (MS-D36)" "${DB_URL_BASE}" \
  "REDIS_URL uses a short" "${EXAMPLE_REDIS_URL}"

# M1 follow-up (MS-D131, SAI P6.10): with every setting strong, a production backend or worker that is given the
# migrator's credentials (DATABASE_URL, POSTGRES_PASSWORD) is refused before it connects; it names them, never their
# values. (That a production runtime process with only its runtime login passes is covered by the native check's live
# tests, tests/test_m1_runtime_roles_live.py, which create those logins; this stack has none.)
for SERVICE in backend worker; do
  echo "== production ${SERVICE} must refuse the migrator's credentials"
  set +e
  OUTPUT="$("${COMPOSE[@]}" run --rm --no-deps \
    -e APP_ENV=production -e DEBUG=false \
    -e JWT_SECRET_KEY="$(openssl rand -hex 48)" \
    -e MASTER_ENCRYPTION_KEY="$("$PY" -c 'import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())')" \
    -e DEFAULT_ADMIN_PASSWORD="Vq9-$(openssl rand -hex 10)-Zk" \
    -e POSTGRES_PASSWORD="${STRONG_DB_PASSWORD}" \
    -e CORS_ALLOWED_ORIGINS=https://finops.example.com \
    -e DATABASE_URL="${DB_URL_BASE}" \
    -e APP_DATABASE_URL="postgresql+psycopg2://ms_app_ci:${STRONG_DB_PASSWORD}@postgres:5432/llm_finops" \
    -e WORKER_DATABASE_URL="postgresql+psycopg2://ms_worker_ci:${STRONG_DB_PASSWORD}@postgres:5432/llm_finops" \
    -e REDIS_URL="${STRONG_REDIS_URL}" \
    "$SERVICE" 2>&1)"
  STATUS=$?
  set -e
  echo "$OUTPUT" | grep -v -e "${STRONG_DB_PASSWORD}" -e "${STRONG_REDIS_URL}" | tail -4
  if [ "$STATUS" -ne 1 ] || ! echo "$OUTPUT" | grep -q "DATABASE_URL and POSTGRES_PASSWORD must not be set"; then
    echo "production ${SERVICE} with the migrator's credentials was not refused with exit code 1 (got ${STATUS})" >&2
    exit 1
  fi
  if echo "$OUTPUT" | grep -q -e "${STRONG_DB_PASSWORD}"; then
    echo "the refusal printed a password" >&2
    exit 1
  fi
done
echo "== compose check passed"
