#!/usr/bin/env bash
# Smoke-test POST /api/knowledge/search for the Atlas profile.
# Requires an authenticated session cookie — skips (exit 0) if unset.
set -euo pipefail

BASE_URL="${BASE_URL:-https://neocortex.ittisafur.com}"
PROFILE_ID="${PROFILE_ID:-prof_13b7210a-abbe-4a4a-8661-d2ad1960d7bb}"
QUESTION="${QUESTION:-What services do you offer?}"
COOKIE="${SEARCH_COOKIE:-${COOKIE:-}}"

if [[ -z "$COOKIE" ]]; then
  echo "verify_search.sh: no SEARCH_COOKIE/COOKIE set — skipping authenticated search."
  echo "  Example: SEARCH_COOKIE='session=...' bash infra/scripts/verify_search.sh"
  exit 0
fi

curl -sS -X POST "${BASE_URL}/api/knowledge/search" \
  -H "Content-Type: application/json" \
  -H "Cookie: ${COOKIE}" \
  -d "$(python3 -c "import json; print(json.dumps({'profile_id':'''${PROFILE_ID}''','question':'''${QUESTION}''','top_k':5}))")" \
  | python3 -m json.tool
