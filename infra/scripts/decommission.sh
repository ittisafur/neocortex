#!/usr/bin/env bash
# Phase 5 decommission — executed 2026-10-18 (kept as runbook / re-run).
#
# Order that works (Workers↔Queues chicken-egg):
# 1. Redeploy each old Worker as a noop WITH queue consumers + `queue()` handler
# 2. Redeploy each as bare noop WITHOUT queues (clears consumer bindings)
# 3. Delete main queues, then DLQs
# 4. Delete Workers
# 5. Delete D1s (legacy Atlas DB, legacy Scout DB, legacy voice app DB + its CMS DB)
# 6. Archive the legacy sales-agent + Atlas repos; GitLab POST /projects/:id/archive
#
# See .notes/knowledge-base/cutover.md for what was actually deleted.
set -euo pipefail
echo "This script is a runbook placeholder — prefer the steps in cutover.md."
echo "Resources were already decommissioned on 2026-10-18."
exit 0
