#!/usr/bin/env bash
# Smoke test Neocortex against a live base URL.
#
# REQUIRED checks (health, SPA, authenticated spike/jobs) must always pass —
# the script exits non-zero if any of them fail.
#
# Authenticated Worker APIs (spike, jobs, llm budget) require a desk session.
# When SEED_ADMIN_EMAIL / SEED_ADMIN_PASSWORD are set, the script seeds (Bearer
# password), logs in, and reuses the session cookie jar for those checks.
#
# NOTE: this script intentionally does NOT `set -e` — individual curl calls
# for optional endpoints are allowed to "fail" (404, connection hiccup) and
# we handle that explicitly via check()/skip logic. We do use -u -o pipefail
# to catch unbound vars and broken pipes without killing the script on a
# single non-zero exit from curl.
set -uo pipefail

BASE_URL="${BASE_URL:-https://neocortex.ittiworker.workers.dev}"
COOKIE_JAR="$(mktemp)"
trap 'rm -f "${COOKIE_JAR}"' EXIT

FAILURES=0
PASS_COUNT=0
SKIP_COUNT=0
AUTHED=0

# check NAME METHOD PATH EXPECTED_STATUS BODY_SUBSTRING [CURL_EXTRA_ARGS...]
#
# Curls BASE_URL+PATH, compares the HTTP status and (optionally) a body
# substring. Prints PASS/FAIL/SKIP. Returns via globals: LAST_BODY, LAST_STATUS.
# Does not exit the script on failure — caller decides severity.
check() {
  local name="$1" method="$2" path="$3" expected_status="$4" body_substring="$5"
  shift 5
  local extra_args=("$@")

  local response status body
  response="$(curl -sS -o /tmp/smoke_body.$$ -w '%{http_code}' -X "${method}" \
    "${BASE_URL}${path}" "${extra_args[@]}" 2>/tmp/smoke_err.$$)"
  status="${response}"
  body="$(cat /tmp/smoke_body.$$ 2>/dev/null || true)"
  rm -f /tmp/smoke_body.$$ /tmp/smoke_err.$$

  LAST_STATUS="${status}"
  LAST_BODY="${body}"

  if [ "${status}" != "${expected_status}" ]; then
    echo "FAIL: ${name} — expected status ${expected_status}, got ${status} (${method} ${path})"
    echo "      body: ${body}"
    return 1
  fi

  if [ -n "${body_substring}" ] && [[ "${body}" != *"${body_substring}"* ]]; then
    echo "FAIL: ${name} — expected body to contain '${body_substring}' (${method} ${path})"
    echo "      body: ${body}"
    return 1
  fi

  echo "PASS: ${name}"
  return 0
}

require() {
  local name="$1"
  if check "$@"; then
    PASS_COUNT=$((PASS_COUNT + 1))
  else
    FAILURES=$((FAILURES + 1))
  fi
}

# optional NAME METHOD PATH EXPECTED_STATUS BODY_SUBSTRING [CURL_EXTRA_ARGS...]
#
# Same shape as require(), but a 404 is treated as SKIP (endpoint not wired
# yet by the owning agent), not a failure. Any other mismatch is a real FAIL.
optional() {
  local name="$1" method="$2" path="$3"
  shift 3
  local expected_status="$1" body_substring="$2"
  shift 2
  local extra_args=("$@")

  local response status body
  response="$(curl -sS -o /tmp/smoke_body.$$ -w '%{http_code}' -X "${method}" \
    "${BASE_URL}${path}" "${extra_args[@]}" 2>/tmp/smoke_err.$$)"
  status="${response}"
  body="$(cat /tmp/smoke_body.$$ 2>/dev/null || true)"
  rm -f /tmp/smoke_body.$$ /tmp/smoke_err.$$

  LAST_STATUS="${status}"
  LAST_BODY="${body}"

  if [ "${status}" = "404" ]; then
    echo "SKIP: ${name} — ${method} ${path} is not wired yet (404)"
    SKIP_COUNT=$((SKIP_COUNT + 1))
    return 2
  fi

  if [ "${status}" != "${expected_status}" ]; then
    echo "FAIL: ${name} — expected status ${expected_status}, got ${status} (${method} ${path})"
    echo "      body: ${body}"
    FAILURES=$((FAILURES + 1))
    return 1
  fi

  if [ -n "${body_substring}" ] && [[ "${body}" != *"${body_substring}"* ]]; then
    echo "FAIL: ${name} — expected body to contain '${body_substring}' (${method} ${path})"
    echo "      body: ${body}"
    FAILURES=$((FAILURES + 1))
    return 1
  fi

  echo "PASS: ${name}"
  PASS_COUNT=$((PASS_COUNT + 1))
  return 0
}

echo "== Neocortex smoke test against ${BASE_URL} =="
echo

echo "-- REQUIRED (public) --"
require "health check" GET "/api/health" 200 '"ok": true'
require "SPA root" GET "/" 200 'Neocortex'

echo
echo "-- REQUIRED (auth bootstrap for operator APIs) --"

# POST /api/auth/seed requires Authorization: Bearer SEED_ADMIN_PASSWORD.
# Login stores the session cookie for subsequent operator API checks.
if [ -z "${SEED_ADMIN_EMAIL:-}" ] || [ -z "${SEED_ADMIN_PASSWORD:-}" ]; then
  echo "FAIL: SEED_ADMIN_EMAIL / SEED_ADMIN_PASSWORD required to exercise authenticated Worker APIs"
  FAILURES=$((FAILURES + 1))
else
  require "auth seed" POST "/api/auth/seed" 200 '"ok": true' \
    -H "Content-Type: application/json" \
    -H "Authorization: Bearer ${SEED_ADMIN_PASSWORD}" \
    -d "{}"

  if check "auth login" POST "/api/auth/login" 200 '"ok": true' \
    -H "Content-Type: application/json" \
    -c "${COOKIE_JAR}" \
    -d "{\"email\":\"${SEED_ADMIN_EMAIL}\",\"password\":\"${SEED_ADMIN_PASSWORD}\"}"; then
    PASS_COUNT=$((PASS_COUNT + 1))
    AUTHED=1
  else
    FAILURES=$((FAILURES + 1))
  fi
fi

echo
echo "-- REQUIRED (authenticated operator APIs) --"

if [ "${AUTHED}" -ne 1 ]; then
  echo "FAIL: spike / jobs — skipped, no desk session (login did not succeed)"
  FAILURES=$((FAILURES + 3))
else
  require "spike workflow starts" POST "/api/spike/workflow" 200 'instance_id' \
    -b "${COOKIE_JAR}"

  # Phase 0e generic jobs harness: POST starts a job + Workflow instance and
  # returns a job_id; GET polls that job_id back. We don't assert an exact
  # status value (queued/running/complete are all fine — Workflow timing is
  # nondeterministic), just that the id round-trips and a status field exists.
  if check "jobs: POST /api/jobs/spike creates a job" POST "/api/jobs/spike" 200 'job_id' \
    -H "Content-Type: application/json" \
    -b "${COOKIE_JAR}" \
    -d "{}"; then
    PASS_COUNT=$((PASS_COUNT + 1))
    JOB_ID="$(printf '%s' "${LAST_BODY}" | sed -n 's/.*"job_id": *"\([^"]*\)".*/\1/p')"
    if [ -z "${JOB_ID}" ]; then
      echo "FAIL: jobs: could not extract job_id from POST /api/jobs/spike response"
      echo "      body: ${LAST_BODY}"
      FAILURES=$((FAILURES + 1))
    else
      if check "jobs: GET /api/jobs/{id} returns the job" GET "/api/jobs/${JOB_ID}" 200 "${JOB_ID}" \
        -b "${COOKIE_JAR}"; then
        PASS_COUNT=$((PASS_COUNT + 1))
        if [[ "${LAST_BODY}" != *'"status"'* ]]; then
          echo "FAIL: jobs: GET /api/jobs/{id} — expected body to contain a 'status' field"
          echo "      body: ${LAST_BODY}"
          FAILURES=$((FAILURES + 1))
        fi
      else
        FAILURES=$((FAILURES + 1))
      fi
    fi
  else
    FAILURES=$((FAILURES + 1))
    echo "FAIL: jobs: GET /api/jobs/{id} — skipped, POST /api/jobs/spike did not succeed"
  fi
fi

echo
echo "-- OPTIONAL (session me / logout / llm budget) --"

if [ "${AUTHED}" -ne 1 ]; then
  echo "SKIP: auth me / logout / llm budget — no desk session"
  SKIP_COUNT=$((SKIP_COUNT + 4))
else
  # Emails are stored normalized (lowercase), so compare case-insensitively
  # instead of requiring the secret's exact casing in the body.
  optional "auth me (authenticated)" GET "/api/auth/me" 200 '' \
    -b "${COOKIE_JAR}"
  ME_STATUS=$?
  if [ "${ME_STATUS}" -eq 0 ] && [[ "${LAST_BODY,,}" != *"${SEED_ADMIN_EMAIL,,}"* ]]; then
    echo "FAIL: auth me — expected body to contain the seed admin email (case-insensitive)"
    FAILURES=$((FAILURES + 1))
  fi

  optional "llm budget" GET "/api/llm/budget" 200 '"ok": true' \
    -b "${COOKIE_JAR}"
  BUDGET_STATUS=$?
  if [ "${BUDGET_STATUS}" -eq 0 ] && [[ "${LAST_BODY}" != *'"usage"'* ]]; then
    echo "FAIL: llm budget — expected body to contain a 'usage' object"
    echo "      body: ${LAST_BODY}"
    FAILURES=$((FAILURES + 1))
  fi

  optional "auth logout" POST "/api/auth/logout" 200 '"ok": true' \
    -b "${COOKIE_JAR}" -c "${COOKIE_JAR}"
  LOGOUT_STATUS=$?

  if [ "${LOGOUT_STATUS}" -eq 0 ]; then
    optional "auth me (after logout, expect 401)" GET "/api/auth/me" 401 '' \
      -b "${COOKIE_JAR}"
  else
    echo "SKIP: auth me (after logout) — logout did not complete, skipping dependent check"
    SKIP_COUNT=$((SKIP_COUNT + 1))
  fi
fi

echo
echo "== Summary: ${PASS_COUNT} passed, ${SKIP_COUNT} skipped, ${FAILURES} failed =="

if [ "${FAILURES}" -gt 0 ]; then
  echo "SMOKE FAILED against ${BASE_URL}"
  exit 1
fi

echo "SMOKE OK against ${BASE_URL}"
exit 0
