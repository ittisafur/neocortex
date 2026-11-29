#!/usr/bin/env bash
# Smoke test Neocortex against a live base URL.
#
# REQUIRED checks (health, spike workflow, SPA root) must always pass — the
# script exits non-zero if any of them fail.
#
# OPTIONAL checks (auth seed/login/me/logout, llm budget) probe endpoints
# that sibling workstreams are adding in this session. If an optional
# endpoint 404s, we SKIP it with a warning instead of failing the script,
# since we can't know their exact finish time. If it responds with anything
# other than 404, we verify its behavior strictly and fail on mismatch.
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

echo "-- REQUIRED --"
require "health check" GET "/api/health" 200 '"ok": true'
require "spike workflow starts" POST "/api/spike/workflow" 200 'instance_id'

# Phase 0e generic jobs harness: POST starts a job + Workflow instance and
# returns a job_id; GET polls that job_id back. We don't assert an exact
# status value (queued/running/complete are all fine — Workflow timing is
# nondeterministic), just that the id round-trips and a status field exists.
#
# NOTE: calling `check` directly here (not `require`) because we need its
# real pass/fail return value to decide whether to run the dependent GET
# check — `require`'s own return status isn't meaningful for that (its last
# statement is always a truthy arithmetic increment), so we track
# PASS_COUNT/FAILURES by hand instead, same bookkeeping `require` does.
if check "jobs: POST /api/jobs/spike creates a job" POST "/api/jobs/spike" 200 'job_id' \
  -H "Content-Type: application/json" \
  -d "{}"; then
  PASS_COUNT=$((PASS_COUNT + 1))
  JOB_ID="$(printf '%s' "${LAST_BODY}" | sed -n 's/.*"job_id": *"\([^"]*\)".*/\1/p')"
  if [ -z "${JOB_ID}" ]; then
    echo "FAIL: jobs: could not extract job_id from POST /api/jobs/spike response"
    echo "      body: ${LAST_BODY}"
    FAILURES=$((FAILURES + 1))
  else
    if check "jobs: GET /api/jobs/{id} returns the job" GET "/api/jobs/${JOB_ID}" 200 "${JOB_ID}"; then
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

require "SPA root" GET "/" 200 'Neocortex'

echo
echo "-- OPTIONAL (auth: seed -> login -> me -> logout -> me) --"

# IMPORTANT: POST /api/auth/seed requires Authorization: Bearer
# SEED_ADMIN_PASSWORD (and ignores the request body — no public signup).
# It creates a user from env.SEED_ADMIN_EMAIL / env.SEED_ADMIN_PASSWORD
# (secrets set via `wrangler secret put`), and only when the users table
# is empty. This script authenticates with THOSE credentials, supplied
# via env vars here, not with a per-run random identity.
#
# Local dev:  read from .dev.vars.
# CI/smoke:   SEED_ADMIN_EMAIL / SEED_ADMIN_PASSWORD passed in as env vars
#             from GitHub Actions secrets (see .github/workflows/deploy.yml).
#
# If neither is set, auth checks SKIP with a warning instead of guessing —
# posting the wrong credentials would just produce a correct-but-useless
# 401 FAIL, not a real signal.
if [ -z "${SEED_ADMIN_EMAIL:-}" ] || [ -z "${SEED_ADMIN_PASSWORD:-}" ]; then
  echo "SKIP: auth seed/login/me/logout — SEED_ADMIN_EMAIL / SEED_ADMIN_PASSWORD not set in this environment"
  SKIP_COUNT=$((SKIP_COUNT + 4))
else

optional "auth seed" POST "/api/auth/seed" 200 '"ok": true' \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer ${SEED_ADMIN_PASSWORD}" \
  -d "{}"
SEED_STATUS=$?

if [ "${SEED_STATUS}" -eq 0 ]; then
  # Seed responded (not 404) — try the rest of the auth chain using the
  # real admin credentials from the environment, not a per-run identity.
  optional "auth login" POST "/api/auth/login" 200 '"ok": true' \
    -H "Content-Type: application/json" \
    -c "${COOKIE_JAR}" \
    -d "{\"email\":\"${SEED_ADMIN_EMAIL}\",\"password\":\"${SEED_ADMIN_PASSWORD}\"}"
  LOGIN_STATUS=$?

  if [ "${LOGIN_STATUS}" -eq 0 ]; then
    optional "auth me (authenticated)" GET "/api/auth/me" 200 "${SEED_ADMIN_EMAIL}" \
      -b "${COOKIE_JAR}"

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
  else
    echo "SKIP: auth me / logout — login did not complete, skipping dependent checks"
    SKIP_COUNT=$((SKIP_COUNT + 2))
  fi
else
  echo "SKIP: auth login / me / logout — seed not wired yet, skipping dependent checks"
  SKIP_COUNT=$((SKIP_COUNT + 3))
fi

fi # end SEED_ADMIN_EMAIL/PASSWORD guard

echo
echo "-- OPTIONAL (llm budget) --"
optional "llm budget" GET "/api/llm/budget" 200 '"ok": true'
BUDGET_STATUS=$?
if [ "${BUDGET_STATUS}" -eq 0 ] && [[ "${LAST_BODY}" != *'"usage"'* ]]; then
  echo "FAIL: llm budget — expected body to contain a 'usage' object"
  echo "      body: ${LAST_BODY}"
  FAILURES=$((FAILURES + 1))
fi

echo
echo "== Summary: ${PASS_COUNT} passed, ${SKIP_COUNT} skipped, ${FAILURES} failed =="

if [ "${FAILURES}" -gt 0 ]; then
  echo "SMOKE FAILED against ${BASE_URL}"
  exit 1
fi

echo "SMOKE OK against ${BASE_URL}"
exit 0
