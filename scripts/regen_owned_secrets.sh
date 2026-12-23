#!/usr/bin/env bash
# Usage: ./scripts/regen_owned_secrets.sh [--push]
# Regenerates Worker-owned secrets into local gitignored files.
# Optional --push also sets Wrangler + GitHub secrets. Never prints secret values.
set -euo pipefail

# Resolve repo root without `cd`/`pwd` (interactive rc can pollute $(cd && pwd)).
ROOT="$(dirname "$(dirname "$(realpath "$0")")")"
builtin cd "$ROOT"

DO_PUSH=0
for arg in "$@"; do
  case "$arg" in
    --push) DO_PUSH=1 ;;
    -h|--help)
      echo "Usage: $0 [--push]"
      exit 0
      ;;
  esac
done

gen_secret() {
  openssl rand -base64 24 | tr -d '\n'
}

# SESSION_SECRET must be 32+ chars; base64 of 32 bytes is ~44.
gen_session() {
  openssl rand -base64 32 | tr -d '\n'
}

# Load KEY=VAL lines from a file into nameref associative array (skip comments/blank).
load_env_file() {
  local file="$1"
  local -n _out="$2"
  _out=()
  [[ -f "$file" ]] || return 0
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ -z "$line" || "$line" =~ ^[[:space:]]*# ]] && continue
    [[ "$line" != *=* ]] && continue
    local key="${line%%=*}"
    local val="${line#*=}"
    _out["$key"]="$val"
  done < "$file"
}

# Write KEY=VAL map to path atomically. Keys listed in order; then any extras.
write_env_ordered() {
  local dest="$1"
  shift
  local -n _map="$1"
  shift
  local tmp
  tmp="$(mktemp "${dest}.XXXXXX")"
  local key
  for key in "$@"; do
    printf '%s=%s\n' "$key" "${_map[$key]-}" >>"$tmp"
  done
  # Preserve unknown keys from the original map (stable order via sorted keys).
  local -A written=()
  for key in "$@"; do
    written["$key"]=1
  done
  local extras=()
  for key in "${!_map[@]}"; do
    [[ -n "${written[$key]-}" ]] && continue
    extras+=("$key")
  done
  if ((${#extras[@]})); then
    local sorted
    mapfile -t sorted < <(printf '%s\n' "${extras[@]}" | sort)
    printf '\n' >>"$tmp"
    for key in "${sorted[@]}"; do
      printf '%s=%s\n' "$key" "${_map[$key]}" >>"$tmp"
    done
  fi
  mv "$tmp" "$dest"
}

SEED_ADMIN_EMAIL="admin@neocortex.local"
DEMO_EMAIL="demo@example.com"
DEMO_NAME="Demo User"
SUPERADMIN_EMAIL="me@ittisafur.com"
CLOUDFLARE_ACCOUNT_ID="b175cf8e36619d17e965f9cf460bb766"

SEED_ADMIN_PASSWORD="$(gen_secret)"
AGENT_API_TOKEN="$(gen_secret)"
SCOUT_API_TOKEN="$(gen_secret)"
DEMO_PASSWORD="$(gen_secret)"
SUPERADMIN_PASSWORD="$(gen_secret)"
SESSION_SECRET="$(gen_session)"

THIRD_PARTY_STUBS=(
  APIFY_API_TOKEN
  APOLLO_API_KEY
  BRAVE_API_KEY
  EXA_API_KEY
  FIRECRAWL_API_KEY
  FOURSQUARE_API_KEY
  GEOAPIFY_API_KEY
  GOOGLE_MAPS_API_KEY
  HUNTER_API_KEY
  LIVEKIT_AGENT_ID
  LIVEKIT_API_KEY
  LIVEKIT_API_SECRET
  LIVEKIT_URL
  MANYREACH_API_KEY
  MILLIONVERIFIER_API_KEY
  MY_ADDR_API_SECRET
  OPENROUTER_API_KEY
  OUTBOUND_TRUNK_ID
  PDL_API_KEY
  RESEND_API_KEY
  SALES_AGENT_COMPANY_PROFILE_ID
  SERPAPI_API_KEY
  SERPER_API_KEY
  SNOV_CLIENT_ID
  SNOV_CLIENT_SECRET
  TAVILY_API_KEY
  TOMBA_API_KEY
  TOMBA_API_SECRET
  TREG_API_KEY
  VERIFALIA_PASSWORD
  VERIFALIA_USERNAME
  ZADARMA_API_KEY
  ZADARMA_API_SECRET
  ZADARMA_OUTBOUND_NUMBER
  ZADARMA_SIP_LOGIN
  ZADARMA_SIP_PASSWORD
  ZEROBOUNCE_API_KEY
)

# --- .dev.vars ---
declare -A DEV_VARS=()
load_env_file "$ROOT/.dev.vars" DEV_VARS

DEV_VARS[ENVIRONMENT]="development"
DEV_VARS[SESSION_SECRET]="$SESSION_SECRET"
DEV_VARS[SEED_ADMIN_EMAIL]="$SEED_ADMIN_EMAIL"
DEV_VARS[SEED_ADMIN_PASSWORD]="$SEED_ADMIN_PASSWORD"
DEV_VARS[DEMO_EMAIL]="$DEMO_EMAIL"
DEV_VARS[DEMO_PASSWORD]="$DEMO_PASSWORD"
DEV_VARS[DEMO_NAME]="$DEMO_NAME"
DEV_VARS[SUPERADMIN_EMAIL]="$SUPERADMIN_EMAIL"
DEV_VARS[SUPERADMIN_PASSWORD]="$SUPERADMIN_PASSWORD"
DEV_VARS[AGENT_API_TOKEN]="$AGENT_API_TOKEN"
DEV_VARS[SCOUT_API_TOKEN]="$SCOUT_API_TOKEN"

for key in "${THIRD_PARTY_STUBS[@]}"; do
  if [[ -z "${DEV_VARS[$key]-}" ]]; then
    DEV_VARS[$key]=""
  fi
done

DEV_ORDER=(
  ENVIRONMENT
  SESSION_SECRET
  SEED_ADMIN_EMAIL
  SEED_ADMIN_PASSWORD
  DEMO_EMAIL
  DEMO_PASSWORD
  DEMO_NAME
  SUPERADMIN_EMAIL
  SUPERADMIN_PASSWORD
  AGENT_API_TOKEN
  SCOUT_API_TOKEN
  "${THIRD_PARTY_STUBS[@]}"
)
write_env_ordered "$ROOT/.dev.vars" DEV_VARS "${DEV_ORDER[@]}"
echo "written .dev.vars (ENVIRONMENT SESSION_SECRET SEED_ADMIN_* DEMO_* SUPERADMIN_* AGENT_API_TOKEN SCOUT_API_TOKEN + third-party stubs)"

# --- .env.local ---
declare -A ENV_LOCAL=()
load_env_file "$ROOT/.env.local" ENV_LOCAL

ENV_LOCAL[SESSION_SECRET]="$SESSION_SECRET"
ENV_LOCAL[SEED_ADMIN_EMAIL]="$SEED_ADMIN_EMAIL"
ENV_LOCAL[SEED_ADMIN_PASSWORD]="$SEED_ADMIN_PASSWORD"
ENV_LOCAL[DEMO_EMAIL]="$DEMO_EMAIL"
ENV_LOCAL[DEMO_PASSWORD]="$DEMO_PASSWORD"
ENV_LOCAL[DEMO_NAME]="$DEMO_NAME"
ENV_LOCAL[SUPERADMIN_EMAIL]="$SUPERADMIN_EMAIL"
ENV_LOCAL[SUPERADMIN_PASSWORD]="$SUPERADMIN_PASSWORD"
ENV_LOCAL[AGENT_API_TOKEN]="$AGENT_API_TOKEN"
ENV_LOCAL[SCOUT_API_TOKEN]="$SCOUT_API_TOKEN"
ENV_LOCAL[CLOUDFLARE_ACCOUNT_ID]="$CLOUDFLARE_ACCOUNT_ID"
if [[ -n "${CLOUDFLARE_API_TOKEN:-}" ]]; then
  ENV_LOCAL[CLOUDFLARE_API_TOKEN]="$CLOUDFLARE_API_TOKEN"
fi

ENV_LOCAL_ORDER=(
  SESSION_SECRET
  SEED_ADMIN_EMAIL
  SEED_ADMIN_PASSWORD
  DEMO_EMAIL
  DEMO_PASSWORD
  DEMO_NAME
  SUPERADMIN_EMAIL
  SUPERADMIN_PASSWORD
  AGENT_API_TOKEN
  SCOUT_API_TOKEN
  CLOUDFLARE_ACCOUNT_ID
)
if [[ -n "${ENV_LOCAL[CLOUDFLARE_API_TOKEN]-}" ]]; then
  ENV_LOCAL_ORDER+=(CLOUDFLARE_API_TOKEN)
fi
write_env_ordered "$ROOT/.env.local" ENV_LOCAL "${ENV_LOCAL_ORDER[@]}"
echo "written .env.local (owned secrets + CLOUDFLARE_ACCOUNT_ID${CLOUDFLARE_API_TOKEN:+ + CLOUDFLARE_API_TOKEN})"

# --- voice/.env.secrets ---
VOICE_SECRETS="$ROOT/voice/.env.secrets"
mkdir -p "$ROOT/voice"
declare -A VOICE=()
load_env_file "$VOICE_SECRETS" VOICE

VOICE[AGENT_API_TOKEN]="$AGENT_API_TOKEN"
VOICE[WORKER_URL]="http://127.0.0.1:8787"
# Leave empty if unset (do not invent placeholders).
if [[ -z "${VOICE[GOOGLE_API_KEY]-}" ]]; then
  VOICE[GOOGLE_API_KEY]=""
fi
if [[ -z "${VOICE[OUTBOUND_TRUNK_ID]-}" ]]; then
  VOICE[OUTBOUND_TRUNK_ID]=""
fi

VOICE_ORDER=(
  WORKER_URL
  AGENT_API_TOKEN
  GOOGLE_API_KEY
  OUTBOUND_TRUNK_ID
)
write_env_ordered "$VOICE_SECRETS" VOICE "${VOICE_ORDER[@]}"
echo "written voice/.env.secrets (AGENT_API_TOKEN WORKER_URL; other keys preserved)"

# --- optional push ---
if [[ "$DO_PUSH" -eq 1 ]]; then
  push_wrangler() {
    local key="$1"
    local val="$2"
    printf '%s' "$val" | npx wrangler secret put "$key" >/dev/null
    echo "pushed wrangler:$key"
  }
  push_gh() {
    local key="$1"
    local val="$2"
    printf '%s' "$val" | gh secret set "$key" >/dev/null
    echo "pushed gh:$key"
  }

  push_wrangler SEED_ADMIN_EMAIL "$SEED_ADMIN_EMAIL"
  push_wrangler SEED_ADMIN_PASSWORD "$SEED_ADMIN_PASSWORD"
  push_wrangler AGENT_API_TOKEN "$AGENT_API_TOKEN"
  push_wrangler SCOUT_API_TOKEN "$SCOUT_API_TOKEN"

  CF_TOKEN="${CLOUDFLARE_API_TOKEN:-${ENV_LOCAL[CLOUDFLARE_API_TOKEN]-}}"
  if [[ -z "$CF_TOKEN" ]]; then
    echo "skip gh:CLOUDFLARE_API_TOKEN (not in env or .env.local)" >&2
  else
    push_gh CLOUDFLARE_API_TOKEN "$CF_TOKEN"
  fi
  push_gh CLOUDFLARE_ACCOUNT_ID "$CLOUDFLARE_ACCOUNT_ID"
  push_gh SEED_ADMIN_EMAIL "$SEED_ADMIN_EMAIL"
  push_gh SEED_ADMIN_PASSWORD "$SEED_ADMIN_PASSWORD"
fi
