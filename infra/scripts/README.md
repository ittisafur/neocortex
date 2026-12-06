# D1 source export / import runbook (Phase 5)

Migrate Scout, Atlas, and Sales-Agent voice data into neocortex `neocortex-db`.

**This directory only owns export + inventory.** Transform / import is a later step — do **not** overwrite `neocortex-db` from these scripts.

## Source databases

| App | `database_name` | Dump file | Notes |
|---|---|---|---|
| Scout | legacy Scout app D1 (`$SCOUT_DB`) | `dumps/scout.sql` | Primary import (~2.5MB) |
| Atlas | legacy Atlas app D1 (`$ATLAS_DB`) | `dumps/atlas.sql` | profiles / docs / chunks / icps |
| Sales Agent | legacy voice app D1 (`$VOICE_DB`) | `dumps/voice.sql` | Voice tables only — **not** the legacy voice app's CMS DB |
| Neocortex (target) | `neocortex-db` | `dumps/neocortex-before.sql` | Snapshot only — do not wipe yet |

## Prerequisites

- Cloudflare account authenticated via `wrangler` on this machine
- Run from repo root (`neocortex/`)
- Dumps are gitignored (`infra/scripts/.gitignore`)

## Export

```bash
SCOUT_DB=<legacy Scout D1> ATLAS_DB=<legacy Atlas D1> VOICE_DB=<legacy voice app D1> \
  bash infra/scripts/export_sources.sh
```

Equivalent manual commands:

```bash
npx wrangler d1 export "$SCOUT_DB" --remote --output=infra/scripts/dumps/scout.sql
npx wrangler d1 export "$ATLAS_DB" --remote --output=infra/scripts/dumps/atlas.sql
npx wrangler d1 export "$VOICE_DB" --remote --output=infra/scripts/dumps/voice.sql
npx wrangler d1 export neocortex-db --remote --output=infra/scripts/dumps/neocortex-before.sql
```

## Inventory (row counts)

After export, refresh counts with remote `COUNT(*)` queries and write `dumps/inventory.json`:

```bash
npx wrangler d1 execute <database_name> --remote --json --command="SELECT ..."
```

`inventory.json` shape:

```json
{
  "generated_at": "ISO-8601",
  "sources": {
    "<legacy-scout-db>": { "tables": { "campaigns": 0 } },
    "<legacy-atlas-db>": { "tables": { "company_profiles": 0 } },
    "<legacy-voice-db>": { "tables": { "call_tasks": 0 } },
    "neocortex-db": { "tables": { "company_profiles": 0 } }
  },
  "notes": []
}
```

## Schema awareness (for the transform agent)

1. **Never-NULL in neo** — optional strings → `''`, optional numbers → `0` (D1 bind convention). Source NULLs must be coerced.
2. **No `workspace_id` in neo Scout** — drop / ignore Scout source `workspace_id` columns when present.
3. **Auth is separate** — do **not** migrate Better Auth `users` / `sessions` from sales-agent. Neo owns its own auth tables (`0001_init.sql`).
4. **Atlas owns company knowledge** — if sales-agent `company_profiles` / `knowledge_*` row counts are `0`, skip them; Atlas is the source of truth.
5. **Voice only from the legacy voice app DB** — tables such as `call_tasks`, `call_logs`, `appointments`, `recordings`, `inbound_texts`, `latency_metrics`, `runtime_settings`, `prompt_templates`, `error_logs`.
6. **Do not import the legacy voice app's CMS DB** — unrelated to neocortex.

## What not to do yet

- Do **not** import into `neocortex-db`
- Do **not** delete / wipe neo smoke seed data until collision analysis is reviewed
- Do **not** commit `dumps/*.sql` or `dumps/*.json` (secrets / PII risk)

## Next step (transform agent)

After `inventory.json` and dumps exist, the transform agent should generate import SQL that:

1. Reads `infra/scripts/dumps/{scout,atlas,voice}.sql`
2. Coerces NULLs → never-NULL defaults
3. Strips Scout `workspace_id` / skips `workspaces`
4. Skips Better Auth (`user`/`session`/`account`/`verification`) from Scout + the legacy voice app — neo `users`/`sessions` stay as-is
5. Skips legacy voice app `company_profiles` / `knowledge_*` when counts are 0 (Atlas owns those)
6. Writes a **new** file under `infra/scripts/dumps/` (e.g. `import-ready.sql`) — still **not** applied to remote until Phase 5 import is approved

**Exact next command** (transform agent entrypoint — read inventory + dumps, do not import):

```bash
ls -lh infra/scripts/dumps/*.sql && python3 -m json.tool infra/scripts/dumps/inventory.json | head -120
```

Profile collision note (Phase 5 step 1): Atlas `prof_13b7210a-…` ≠ neo smoke `prof_352c3314…` — no PK collision on `company_profiles.id`.

## Re-embed (Vectorize `profile_id` metadata)

After importing Atlas `knowledge_chunks` into D1, semantic search filtered by
`profile_id` can still return empty hits: Vectorize ignores metadata on vectors
upserted **before** the `profile_id` metadata index existed until those vectors
are **re-upserted** (same values + metadata). See `src/neocortex/knowledge/search.py`.

Upsert shape matches `process_document` in `src/neocortex/knowledge/ingestion.py`:

```json
{"id":"<chunk_id>","values":[...],"metadata":{"profile_id":"...","document_id":"...","text":"<first 500 chars>"}}
```

### Re-upsert from existing vectors (preferred — no AI token)

All 23 Atlas chunks for `prof_13b7210a-abbe-4a4a-8661-d2ad1960d7bb` already
exist in `neocortex-index`. The script pulls embeddings via
`wrangler vectorize get-vectors`, rebuilds NDJSON with D1 metadata, and upserts:

```bash
# from repo root
python3 infra/scripts/reembed_chunks.py
# dry-run (writes infra/scripts/out/reembed_<profile>.ndjson only)
python3 infra/scripts/reembed_chunks.py --dry-run
# list Vectorize ids not in this profile's D1 rows (logs only; does not delete)
python3 infra/scripts/reembed_chunks.py --list-orphans
```

Defaults: DB `neocortex-db`, index `neocortex-index`, profile
`prof_13b7210a-abbe-4a4a-8661-d2ad1960d7bb`.

### Missing vectors → Workers AI embed

If a chunk id is absent from the index, export:

```bash
export CLOUDFLARE_API_TOKEN="..."
export CLOUDFLARE_ACCOUNT_ID="..."
python3 infra/scripts/reembed_chunks.py
```

Uses `@cf/baai/bge-m3` (same as `neocortex.knowledge.embeddings`).

### Manual verify (CLI)

```bash
npx wrangler vectorize info neocortex-index
npx wrangler vectorize query neocortex-index \
  --vector-id chk_65f55a2c-76fe-4b07-9f6e-bab08d4fe8b2 \
  --top-k 5 --return-metadata all \
  --filter '{"profile_id":"prof_13b7210a-abbe-4a4a-8661-d2ad1960d7bb"}'
```

Before re-upsert this filter often returns “Could not find any relevant vectors”
even when `get-vectors` shows `metadata.profile_id` set.

### Optional HTTP search smoke

```bash
bash infra/scripts/verify_search.sh
# or with cookie:
SEARCH_COOKIE='session=...' bash infra/scripts/verify_search.sh
```

Skips cleanly when `SEARCH_COOKIE` / `COOKIE` is unset (auth required on
`POST /api/knowledge/search`).

## Backfill soft FKs (`campaigns.icp_id`, `call_tasks.business_id`)

After import, Scout campaigns keep `atlas_icp_id` / `atlas_icp_json` snapshots
but the unified model also wants a real `campaigns.icp_id` → `icps.id`. Voice
`call_tasks.business_id` → `businesses.id` may still be `''` when the source
dump had no business link.

1. Ensure migration `0006_fk_indexes.sql` is applied (adds `campaigns.icp_id`
   + index; `call_tasks.business_id` index already exists from `0005`):

```bash
npx wrangler d1 migrations apply neocortex-db --remote
# or: uv run pywrangler d1 migrations apply neocortex-db --remote
```

2. Dry-run (default) then apply unambiguous updates only:

```bash
python3 infra/scripts/backfill_fks.py
python3 infra/scripts/backfill_fks.py --apply
```

Matching rules:

| Target | When filled |
|---|---|
| `campaigns.icp_id` | `atlas_icp_id` exists in `icps`, **or** `atlas_profile_id` has exactly one `status='approved'` ICP |
| `call_tasks.business_id` | Task phone normalizes to a unique E.164 among `businesses.phone` |

Ambiguous / missing matches are printed as skips and left unchanged.

## Autopilot schedule

`AutopilotWorkflow` is cron-scheduled in root `wrangler.jsonc`:

```jsonc
{
  "name": "neocortex-autopilot",
  "binding": "AUTOPILOT_WORKFLOW",
  "class_name": "AutopilotWorkflow",
  "schedules": ["0 */6 * * *"]  // every 6 hours
}
```

Other workflows (discovery, research, etc.) are on-demand bindings only — no
cron entries required.

## Optional: Vectorize orphan cleanup (do not auto-delete)

`reembed_chunks.py --list-orphans` only **logs** vector ids present in
`neocortex-index` that are not in the profile’s D1 `knowledge_chunks`.
Neo does **not** delete orphans automatically (risk of wiping vectors still
referenced by another profile or a pending re-import).

If you intentionally want to remove listed orphans after review:

```bash
# 1) List (logs only)
python3 infra/scripts/reembed_chunks.py --list-orphans

# 2) Manual delete via Cloudflare API / dashboard for specific vector ids
#    (wrangler has no stable one-shot “delete these ids” helper in this repo).
#    Prefer re-upserting known D1 chunk ids over mass delete.
```

Do **not** run destructive D1 deletes as part of orphan cleanup.
