# Phase 5 cutover — scout / atlas / salesagent → neocortex

Point the three legacy hostnames at Worker `neocortex` (same binding as `neocortex.ittisafur.com`).

## Preferred path (used 2026-10-18)

Cloudflare allows **multiple `custom_domain` routes on one Worker**. Add them in `wrangler.jsonc` and deploy.

### 1. Routes in `wrangler.jsonc`

```jsonc
"routes": [
  { "pattern": "neocortex.ittisafur.com", "custom_domain": true },
  { "pattern": "neocortex.ittisafur.com", "custom_domain": true },
  { "pattern": "neocortex.ittisafur.com", "custom_domain": true },
  { "pattern": "neocortex.ittisafur.com", "custom_domain": true }
]
```

### 2. Deploy

```bash
cd /path/to/neocortex
uv run pywrangler deploy
```

Expected deploy output includes:

```
neocortex.ittisafur.com (custom domain)
neocortex.ittisafur.com (custom domain)
neocortex.ittisafur.com (custom domain)
neocortex.ittisafur.com (custom domain)
```

### 3. Verify

```bash
curl -sS https://neocortex.ittisafur.com/api/health
curl -sS https://neocortex.ittisafur.com/api/health
curl -sS https://neocortex.ittisafur.com/api/health
curl -sS https://neocortex.ittisafur.com/api/health
```

Each body must include `"service": "neocortex"`.

## If deploy fails (domain still on old Worker)

Wrangler 4.x no longer has `wrangler routes list` / `wrangler domains list`. Use dashboard or API.

### Dashboard

1. Cloudflare Dashboard → **Workers & Pages** → select the **old** Worker
   (`scout-legacy`, atlas worker, salesagent / voice worker — names as deployed).
2. **Settings** → **Domains & Routes** (or **Triggers**).
3. Remove the custom domain (`neocortex.ittisafur.com`, etc.).
4. Re-run `uv run pywrangler deploy` from neocortex.

Do **not** delete the old Workers or their D1s in this step.

### API (account-scoped custom domains)

```bash
ACCOUNT_ID="<account_id>"   # from: npx wrangler whoami
# Auth: Cloudflare API token with Workers Scripts Write + Zone read, or use dashboard.

# List scripts
curl -sS "https://api.cloudflare.com/client/v4/accounts/${ACCOUNT_ID}/workers/scripts" \
  -H "Authorization: Bearer ${CF_API_TOKEN}" | jq '.result[].id'

# List custom domains for a script
curl -sS "https://api.cloudflare.com/client/v4/accounts/${ACCOUNT_ID}/workers/domains" \
  -H "Authorization: Bearer ${CF_API_TOKEN}" | jq .

# Detach: DELETE the domain binding by id from that list, then redeploy neocortex.
```

Exact DELETE path is under Workers Domains (`DELETE .../workers/domains/{domain_id}`). Prefer dashboard if unsure.

## Fallback: zone route + Redirect Rule

Only if custom domains cannot be moved:

1. Attach a **Worker route** (not custom domain), e.g. `neocortex.ittisafur.com/*` → `neocortex`, zone `ittisafur.com`.
2. Or add a **Redirect Rule** / Bulk Redirect: `neocortex.ittisafur.com` → `https://neocortex.ittisafur.com` (301/302).

Custom domains were preferred and worked without this fallback.

## Rollback

1. Remove the three patterns from `wrangler.jsonc` `routes` (keep cortex).
2. `uv run pywrangler deploy`.
3. Re-attach custom domains on the old Workers via their wrangler configs / dashboard.

## Explicitly out of scope

- Deleting old Workers
- Deleting legacy D1 databases
- Changing `neocortex.ittisafur.com` binding
