#!/usr/bin/env bash
# Export source D1 databases + a pre-migration snapshot of neocortex (neocortex-db).
# Does NOT import or modify any remote database.
#
# The legacy source database names are not hard-coded; pass them in:
#   SCOUT_DB=<legacy Scout D1> ATLAS_DB=<legacy Atlas D1> VOICE_DB=<legacy voice app D1> \
#     bash infra/scripts/export_sources.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DUMPS="${ROOT}/infra/scripts/dumps"
mkdir -p "${DUMPS}"

cd "${ROOT}"

SCOUT_DB="${SCOUT_DB:?set SCOUT_DB to the legacy Scout app D1 name}"
ATLAS_DB="${ATLAS_DB:?set ATLAS_DB to the legacy Atlas app D1 name}"
VOICE_DB="${VOICE_DB:?set VOICE_DB to the legacy voice app D1 name}"
TARGET_DB="${TARGET_DB:-neocortex-db}"

echo "==> Exporting Scout (${SCOUT_DB}) → dumps/scout.sql"
npx wrangler d1 export "${SCOUT_DB}" --remote --output="${DUMPS}/scout.sql"

echo "==> Exporting Atlas (${ATLAS_DB}) → dumps/atlas.sql"
npx wrangler d1 export "${ATLAS_DB}" --remote --output="${DUMPS}/atlas.sql"

echo "==> Exporting Sales Agent voice (${VOICE_DB}) → dumps/voice.sql"
# NOTE: use the legacy voice app's voice D1, NOT its separate CMS database (unrelated).
npx wrangler d1 export "${VOICE_DB}" --remote --output="${DUMPS}/voice.sql"

echo "==> Snapshotting neocortex before migration (${TARGET_DB}) → dumps/neocortex-before.sql"
npx wrangler d1 export "${TARGET_DB}" --remote --output="${DUMPS}/neocortex-before.sql"

echo "==> Done. Dump sizes:"
ls -lh "${DUMPS}"/*.sql 2>/dev/null || true
