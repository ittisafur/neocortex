# Transform: D1 dumps → neocortex INSERT batches

Phase 5 step 2. Export dumps first (`export_sources.sh` / README), then run these
scripts. They never talk to Cloudflare — local SQL in, SQL out.

## Commands (after dumps exist)

```bash
# From repo root
python infra/scripts/migrate_atlas.py \
  --input infra/scripts/dumps/atlas.sql \
  --output infra/scripts/out/atlas_import.sql

python infra/scripts/migrate_scout.py \
  --input infra/scripts/dumps/scout.sql \
  --output infra/scripts/out/scout_import.sql

python infra/scripts/migrate_voice.py \
  --input infra/scripts/dumps/voice.sql \
  --output infra/scripts/out/voice_import.sql
```

Dry-run (row counts only, no file write):

```bash
python infra/scripts/migrate_atlas.py --input infra/scripts/dumps/atlas.sql --dry-run
python infra/scripts/migrate_scout.py --input infra/scripts/fixtures/empty.sql --dry-run
```

## Tests

```bash
uv run pytest infra/scripts/test_migrate_transforms.py -q
```

Fixtures under `infra/scripts/fixtures/` are synthetic and safe to commit.

## Transform rules (implemented)

| Rule | Behavior |
|---|---|
| NULL → never-NULL | TEXT → `''`, INTEGER/REAL → `0` |
| Drop columns | `workspace_id` and any column not in neo migrations |
| Preserve PKs | `id` / `key` values copied as-is |
| Skip tables | Scout: `outreach_handoffs`, jobs, auth, workspaces. Voice: Better Auth (`user`/`session`/`account`), `company_profiles` / knowledge_* (Atlas is SoT) |
| Voice `call_tasks` | Adds `business_id=''` when missing in source |
| Post-import FKs | `backfill_fks.py` fills `campaigns.icp_id` / `call_tasks.business_id` when unambiguous (see scripts README) |

### Table order

- **Atlas:** company_profiles → knowledge_documents → knowledge_chunks → icps
- **Scout:** campaigns → businesses → business_sources → campaign_leads → business_research → contacts → business_enrichment → pain_points → opportunities → lead_scores → lead_dossiers
- **Voice:** runtime_settings → prompt_templates → call_logs → recordings → appointments → latency_metrics → error_logs → inbound_texts → call_tasks

## Next: apply (Phase 5 step 3 — not this directory’s job)

After reviewing `out/*_import.sql`:

```bash
npx wrangler d1 execute neocortex-db --remote --file=infra/scripts/out/atlas_import.sql
npx wrangler d1 execute neocortex-db --remote --file=infra/scripts/out/scout_import.sql
npx wrangler d1 execute neocortex-db --remote --file=infra/scripts/out/voice_import.sql
```

Apply Atlas before Scout/Voice if FKs or shared profile IDs matter for validation.
Take a `neocortex-before` snapshot first (see export README).

## D1 SQLITE_TOOBIG

Large Scout dumps can fail as a single `--file` (`statement too long`). Regenerating with `--batch-size 5` and splitting per table under `out/scout_parts/` works. Prefer `apply_imports.sh`.
