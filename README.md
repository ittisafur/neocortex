# Neocortex — A GTM for Freelancers

Neocortex is a go-to-market workspace for **freelancers, independent consultants, and small agencies**. It puts what you sell, who you sell it to, and how you reach them into **one** Cloudflare Python Worker:

- **Knowledge** — a company profile for your practice or agency, uploaded documents (chunked, embedded, searchable), and versioned ICPs (Ideal Customer Profiles) generated from your own material.
- **Leads** — campaign-driven discovery of local/B2B prospects, website research with transparent deterministic scores, AI analysis of pain points and opportunities, contact enrichment, and lead dossiers, plus an autopilot workflow that keeps the pipeline moving.
- **Voice** — an outbound voice desk (LiveKit agent in [`voice/`](voice/)) that qualifies leads and books appointments using your profile's facts, in English or Bangla.
- **Insights** — funnel, segment, and digest views across campaigns and calls.

Built and maintained by [Ittisafur](https://ittisafur.com), independent contractor.

**URL:** `https://neocortex.ittisafur.com` (fallback: `https://neocortex.ittiworker.workers.dev`).

The seller identity used in prompts (business name, services, tone, facts) comes from the company profile you create in the Knowledge section, so the same deploy works for any freelancer's practice or small agency. Each profile has a **kind** — `freelancer` (default) or `agency` — that sets how prompts speak for the seller: a freelancer profile writes and speaks in the first person singular ("I", independent), an agency profile as the team ("we", "our team"). This applies to ICP openers, lead dossiers/call openers, and the voice agent.

## Stack

| Layer | Choice |
|---|---|
| API | Bare `workers.WorkerEntrypoint` + a custom dispatch convention (see below) — **not** ASGI/FastAPI |
| Jobs | Cloudflare Workflows (Python) |
| DB | Cloudflare D1 (`neocortex-db`) |
| Cache | KV (`CACHE` binding) |
| Files | R2 (`neocortex-knowledge`, `neocortex-recordings`) |
| Vectors | Vectorize (`neocortex-index`, 1024-d cosine) |
| AI | OpenRouter (chat) + Workers AI (embeddings / fallback) |
| Observability | Workers Logs + Traces at 100% sample (`observability.traces.enabled`) |
| SPA | React 19 + Vite + Tailwind dashboard in `web/` |
| Voice | LiveKit Cloud agent in `voice/` (`WORKER_URL` → this Worker) |

Production: `https://neocortex.ittisafur.com` — also reachable at `https://neocortex.ittiworker.workers.dev` (same single Worker). CI/smoke always target the `workers.dev` URL, because the custom domain inherits its zone's bot/WAF settings, which can managed-challenge datacenter IPs such as GitHub Actions runners.

### Why not FastAPI/ASGI?

Python Workers snapshot memory right after top-level module code finishes
executing, and reject deploys whose startup CPU time exceeds 1 second. We
measured FastAPI (1.1-1.4s) and bare Starlette (1.6s) both blowing that
budget on this account, purely from Pydantic/OpenTelemetry import weight —
before any of our own code ran. We dropped ASGI entirely for a bare
`WorkerEntrypoint` with zero third-party runtime dependencies.

Each domain module exposes:

```python
async def handle(request, env, path: str, method: str) -> Response | None
```

`Default.fetch()` in `src/entry.py` tries each registered module in order;
the first non-`None` response wins. Unmatched `/api/*`/`/internal/*` paths
get a JSON 404; everything else falls through to the `ASSETS` binding (the
SPA). Route modules are imported **lazily inside `fetch()`**, not at
top-level — see the docstring in `src/entry.py` for why (startup budget is
tight and shrinks with every file added; this buys headroom for Atlas,
Scout, and Voice without re-blowing the limit).

## Local setup

```bash
uv sync --group dev
cp .dev.vars.example .dev.vars
# fill in SESSION_SECRET / SEED_ADMIN_EMAIL / SEED_ADMIN_PASSWORD

uv run pywrangler d1 migrations apply neocortex-db --local
uv run pywrangler dev
```

- Health: `http://127.0.0.1:8787/api/health`
- Spike workflow: `POST http://127.0.0.1:8787/api/spike/workflow`

This is a Python Worker: always use `pywrangler`, never plain `wrangler`.
Plain `wrangler dev`/`deploy` skips the step that vendors `pyproject.toml`
dependencies into `python_modules/`, and the Worker will fail to import.

## Deploy

```bash
uv run pywrangler d1 migrations apply neocortex-db --remote
uv run pywrangler deploy
```

There is a single Worker (`neocortex`) and no wrangler environments, so do not pass `--env`.

GitHub Actions on `main` runs the same path (`.github/workflows/deploy.yml`:
brand guard + verify → deploy → smoke). Repo secrets required: `CLOUDFLARE_API_TOKEN`,
`CLOUDFLARE_ACCOUNT_ID`, `SEED_ADMIN_EMAIL`, `SEED_ADMIN_PASSWORD`.

## Phase status

- **0a** Repo + D1 + scaffold — done
- **0** Workers + Workflows + cron-via-schedules spike — done
- **0b** Auth (PBKDF2 sessions, cookie-based) — done
- **0d** LLM router + budget ledger — done; live OpenRouter chat via `OPENROUTER_API_KEY` (Workers AI fallback; embeddings stay Workers AI)
- Later: Atlas, Scout, voice, UI, data migration, cutover

## Current endpoints

- `GET /api/health` — service status + registered route modules
- `POST /api/spike/workflow` — kicks off `SpikeWorkflow`, returns an `instance_id`
- `POST /api/auth/seed` — one-time bootstrap of the admin user from `env.SEED_ADMIN_EMAIL`/`SEED_ADMIN_PASSWORD`; requires `Authorization: Bearer <SEED_ADMIN_PASSWORD>` (`SEED_ADMIN_PASSWORD` must be set via `wrangler secret put`; ignores request body by design — no public signup). IP-rate-limited (10 / 60 s) with a seed-specific key so it does not share the login budget.
- `POST /api/auth/login` / `GET /api/auth/me` / `POST /api/auth/logout` — login is rate-limited per client IP (10 / 60 s, `cf-connecting-ip` only) and per normalized email (20 / 60 s); blocked attempts return 429.
- `GET /api/llm/budget` — today's per-provider usage against budget caps
- `GET /` — SPA placeholder (real UI lands in Phase 4)

## Testing

```bash
uv run pytest -v
bash scripts/check_brand.sh   # fails if legacy brand names appear in tracked files
```

End-to-end smoke test against a live deploy (requires `SEED_ADMIN_EMAIL`/
`SEED_ADMIN_PASSWORD` env vars to exercise the full auth chain; otherwise
those checks skip cleanly):

```bash
SEED_ADMIN_EMAIL=... SEED_ADMIN_PASSWORD=... \
  BASE_URL=https://neocortex.ittiworker.workers.dev bash scripts/smoke.sh
```

## Voice agent (LiveKit)

Python agent lives in [`voice/`](voice/). It authenticates with `AGENT_API_TOKEN` and calls `/internal/*` on this Worker. Set:

```text
WORKER_URL=https://neocortex.ittiworker.workers.dev
```

(Prefer workers.dev over `neocortex.ittisafur.com` so zone WAF does not challenge the agent.)

```bash
cd voice
cp .env.secrets.example .env.secrets   # fill values; never commit
lk agent deploy --secrets-file .env.secrets
```

Details: [`voice/README.md`](voice/README.md).

## Known upstream quirks

- **D1 + `None`**: binding a Python `None` into a D1 prepared statement via
  `workers-py` 1.17.8 throws `D1_TYPE_ERROR: Type 'undefined' not supported
  for value 'undefined'`, even though D1 documents `null` as supported.
  `neocortex.db.d1.D1` raises a clear `D1Error` if you try — pass a concrete
  default (`""`, `0`) instead. See the comment above `D1Error` for details.

## Data attribution

Country, state and city lists (`web/public/geo/`,
`src/neocortex/scout/geo_countries.py`) are built by `scripts/build_geo.py`
from [GeoNames](https://www.geonames.org) data, licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
