#!/usr/bin/env bash
# Brand guard: fail if any tracked file mentions a legacy brand name.
# The pattern is assembled from pieces so this script never matches itself.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

legacy_a="levan""tar"
legacy_b="forgen""ship"
pattern="${legacy_a}|${legacy_b}"

if git grep -nIiE "${pattern}" -- . ':!scripts/check_brand.sh'; then
  echo "check_brand: legacy brand names found in tracked files (see above)." >&2
  exit 1
fi

echo "check_brand: OK (no legacy brand names in tracked files)."
