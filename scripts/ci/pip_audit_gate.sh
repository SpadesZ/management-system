#!/usr/bin/env bash
# File Path: scripts/ci/pip_audit_gate.sh
# Timestamp: 2026-12-11T00:00:00+08:00
# Version: v0.2
#
# Blocking Python dependency audit (audit finding L-3). Scans the production and development lockfiles.
# Advisories listed in backend/security/pip-audit-allowlist.txt (registered in docs/Known_Defects.md)
# are ignored; any other advisory fails. Needs pip-audit on PATH (or PIP_AUDIT=/path/to/pip-audit).

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PIP_AUDIT="${PIP_AUDIT:-pip-audit}"
ALLOWLIST="${PIP_AUDIT_ALLOWLIST:-${ROOT}/backend/security/pip-audit-allowlist.txt}"

# Read the allowlist directly (not through a process substitution, whose failure set -e would not see).
if [ ! -r "$ALLOWLIST" ]; then
  echo "allowlist not readable: ${ALLOWLIST}" >&2
  exit 1
fi
ALLOWLIST_IDS="$(sed 's/#.*//' "$ALLOWLIST" | awk 'NF { print $1 }')"
IGNORE_ARGS=()
while read -r vuln_id; do
  [ -n "$vuln_id" ] || continue
  IGNORE_ARGS+=(--ignore-vuln "$vuln_id")
done <<< "$ALLOWLIST_IDS"
echo "allowlisted advisories: $((${#IGNORE_ARGS[@]} / 2))"

status=0
for lock in requirements.lock requirements-dev.lock; do
  echo "== ${lock}: all advisories (report)"
  # Report only: exits non-zero whenever an allowlisted advisory exists. The next run is the blocking one.
  "$PIP_AUDIT" --no-deps --disable-pip -r "${ROOT}/backend/${lock}" --format columns || true
  echo "== ${lock}: advisories not on the allowlist (blocking)"
  if ! "$PIP_AUDIT" --no-deps --disable-pip -r "${ROOT}/backend/${lock}" --format columns "${IGNORE_ARGS[@]}"; then
    echo "${lock}: new advisory found (or the scan failed). Register it in docs/Known_Defects.md and" \
      "backend/security/pip-audit-allowlist.txt, or upgrade the package." >&2
    status=1
  fi
done
exit "$status"
