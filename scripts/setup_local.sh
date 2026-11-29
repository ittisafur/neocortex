#!/usr/bin/env bash
# Bootstrap local Neocortex: migrations, web build, seed users.
# Requires .dev.vars (from .dev.vars.example). Starts nothing — run pywrangler separately.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ ! -f .dev.vars ]]; then
  cp .dev.vars.example .dev.vars
  echo "Created .dev.vars — fill secrets, then re-run."
  exit 1
fi

# load KEY=VAL without breaking on spaces in values
while IFS= read -r line || [[ -n "$line" ]]; do
  [[ -z "$line" || "$line" =~ ^[[:space:]]*# ]] && continue
  [[ "$line" != *=* ]] && continue
  key="${line%%=*}"
  val="${line#*=}"
  export "$key=$val"
done < .dev.vars

uv sync --group dev
uv run pywrangler d1 migrations apply neocortex-db --local
pnpm install --frozen-lockfile
pnpm --dir web install --frozen-lockfile || true
pnpm --dir web build

echo "Start the Worker with:  uv run pywrangler dev --ip 127.0.0.1 --port 8787"
echo "Then seed (in another terminal):"
echo "  curl -X POST http://127.0.0.1:8787/api/auth/seed -H \"Authorization: Bearer \$SEED_ADMIN_PASSWORD\" -H 'Content-Type: application/json' -d '{}'"
