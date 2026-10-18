#!/usr/bin/env bash
# Apply transformed import SQL to remote neocortex-db.
# Requires: infra/scripts/out/{atlas,voice}_import.sql and scout_parts/*.sql
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
DB=neocortex-db

echo "Applying atlas..."
npx wrangler d1 execute "$DB" --remote --file=infra/scripts/out/atlas_import.sql

echo "Applying scout parts..."
for f in infra/scripts/out/scout_parts/*.sql; do
  echo "  $(basename "$f")"
  npx wrangler d1 execute "$DB" --remote --file="$f"
done

echo "Applying voice..."
npx wrangler d1 execute "$DB" --remote --file=infra/scripts/out/voice_import.sql

echo "Done. Spot-check counts with wrangler d1 execute --remote --command=..."
