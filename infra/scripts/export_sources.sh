#!/usr/bin/env bash
# Export source D1 databases + a pre-migration snapshot of neocortex (neocortex-db).
# Does NOT import or modify any remote database.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DUMPS="${ROOT}/infra/scripts/dumps"
mkdir -p "${DUMPS}"

cd "${ROOT}"

echo "==> Exporting Scout (scout-legacy-db) → dumps/scout.sql"
npx wrangler d1 export scout-legacy-db --remote --output="${DUMPS}/scout.sql"

echo "==> Exporting Atlas (atlas-legacy-db) → dumps/atlas.sql"
npx wrangler d1 export atlas-legacy-db --remote --output="${DUMPS}/atlas.sql"

echo "==> Exporting Sales Agent voice (legacy-voice) → dumps/voice.sql"
# NOTE: database_name is `legacy-voice`, NOT `legacy-voice-db` (CMS — unrelated).
npx wrangler d1 export legacy-voice --remote --output="${DUMPS}/voice.sql"

echo "==> Snapshotting neocortex before migration (neocortex-db) → dumps/neocortex-before.sql"
npx wrangler d1 export neocortex-db --remote --output="${DUMPS}/neocortex-before.sql"

echo "==> Done. Dump sizes:"
ls -lh "${DUMPS}"/*.sql 2>/dev/null || true
