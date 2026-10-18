# D1 source export / import runbook (Phase 5)

Migrate Scout, Atlas, and Sales-Agent voice data into neocortex `neocortex-db`.

**This directory only owns export + inventory.** Transform / import is a later step — do **not** overwrite `neocortex-db` from these scripts.

## Source databases

| App | `database_name` | Dump file | Notes |
|---|---|---|---|
| Scout | `scout-legacy-db` | `dumps/scout.sql` | Primary import (~2.5MB) |
| Atlas | `atlas-legacy-db` | `dumps/atlas.sql` | profiles / docs / chunks / icps |
| Sales Agent | `legacy-voice` | `dumps/voice.sql` | Voice tables only — **not** `legacy-voice-db` (CMS) |
| Neocortex (target) | `neocortex-db` | `dumps/neocortex-before.sql` | Snapshot only — do not wipe yet |

## Prerequisites

- Cloudflare account authenticated via `wrangler` on this machine
- Run from repo root (`neocortex/`)
- Dumps are gitignored (`infra/scripts/.gitignore`)

## Export

```bash
bash infra/scripts/export_sources.sh
```

Equivalent manual commands:

```bash
npx wrangler d1 export scout-legacy-db --remote --output=infra/scripts/dumps/scout.sql
npx wrangler d1 export atlas-legacy-db --remote --output=infra/scripts/dumps/atlas.sql
npx wrangler d1 export legacy-voice --remote --output=infra/scripts/dumps/voice.sql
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
    "scout-legacy-db": { "tables": { "campaigns": 0 } },
    "atlas-legacy-db": { "tables": { "company_profiles": 0 } },
    "legacy-voice": { "tables": { "call_tasks": 0 } },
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
5. **Voice only from `legacy-voice`** — tables such as `call_tasks`, `call_logs`, `appointments`, `recordings`, `inbound_texts`, `latency_metrics`, `runtime_settings`, `prompt_templates`, `error_logs`.
6. **Do not import `legacy-voice-db`** — CMS database, unrelated to neocortex.

## What not to do yet

- Do **not** import into `neocortex-db`
- Do **not** delete / wipe neo smoke seed data until collision analysis is reviewed
- Do **not** commit `dumps/*.sql` or `dumps/*.json` (secrets / PII risk)

## Next step (transform agent)

After `inventory.json` and dumps exist, the transform agent should generate import SQL that:

1. Reads `infra/scripts/dumps/{scout,atlas,voice}.sql`
2. Coerces NULLs → never-NULL defaults
3. Strips Scout `workspace_id` / skips `workspaces`
4. Skips Better Auth (`user`/`session`/`account`/`verification`) from Scout + legacy-voice — neo `users`/`sessions` stay as-is
5. Skips legacy-voice `company_profiles` / `knowledge_*` when counts are 0 (Atlas owns those)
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
