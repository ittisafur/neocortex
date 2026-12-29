<p align="center">
  <a href="https://neocortex.ittisafur.com"><img src="docs/assets/cover.jpg" alt="Neocortex: AI sales tool for freelancers. Finds leads, checks the facts and makes the call." width="100%" /></a>
</p>

# Neocortex: a GTM for freelancers

Neocortex helps **freelancers, consultants and small agencies** find customers, decide who is worth the time, and reach them. It runs as one Cloudflare Python Worker plus a LiveKit voice agent.

- **Knowledge:** your company profile, documents (searchable), and versioned ideal customer profiles (ICPs).
- **Leads:** finds local businesses, reads their websites, and gives each one a verdict, the best angles to open with, and suggested services. Every claim links to the fact behind it.
- **Voice:** an outbound calling desk that qualifies leads and books appointments, in English or Bangla.
- **Insights:** funnel, segment and digest views.

Live at <https://neocortex.ittisafur.com>. Built by [Ittisafur](https://ittisafur.com).

What the app says about you comes from your profile. Its **kind** sets the voice: `freelancer` writes as "I", `agency` as "we".

## Stack

| Layer | Choice |
|---|---|
| API | FastAPI + Pydantic on Cloudflare Python Workers (Python 3.14) |
| Database | Cloudflare D1 through SQLAlchemy ([sqlalchemy-cloudflare-d1](https://github.com/CollierKing/sqlalchemy-cloudflare-d1)) |
| Jobs | Cloudflare Workflows |
| Files, cache, vectors | R2, KV, Vectorize |
| AI | OpenRouter, with Workers AI as backup and for embeddings |
| Web app | React 19, Vite, Tailwind (`web/`) |
| Voice | LiveKit Cloud agent (`voice/`) |

## How the code is organised

- `src/entry.py`: the Worker entry point and the Workflows.
- `src/neocortex/api/`: the FastAPI app, sign-in checks and error handling. Route modules are listed in `registry.py`.
- `src/neocortex/{auth,knowledge,scout,voice,llm,jobs}/`: one folder per area, each with a `routes.py`.
- `src/neocortex/db/`: SQLAlchemy models and one repository per table. Migrations are in `infra/migrations/`.

FastAPI, SQLAlchemy and the models are imported at the top level on purpose: Cloudflare snapshots them at deploy, and loading them on demand makes the first request take seconds.

API docs are at `/api/docs` for signed-in admins.

## Run it locally

```bash
uv sync --group dev
pnpm install
pnpm --dir web install && pnpm --dir web build
cp .dev.vars.example .dev.vars   # then fill it in

uv run pywrangler d1 migrations apply neocortex-db --local
uv run pywrangler dev            # http://127.0.0.1:8787/api/health
```

Always use `pywrangler`, never plain `wrangler`, to run or deploy: plain `wrangler` leaves out the Python packages.

## Test

```bash
uv run pytest
bash scripts/check_brand.sh
```

`scripts/smoke.sh` checks a running site. Set `BASE_URL`, `SEED_ADMIN_EMAIL` and `SEED_ADMIN_PASSWORD` first.

## Deploy

Every push to `main` runs the tests, deploys through GitHub Actions, then runs the smoke test. By hand:

```bash
pnpm --dir web build
uv run pywrangler d1 migrations apply neocortex-db --remote
uv run pywrangler deploy
```

There is one Worker and no environments, so never pass `--env`. GitHub needs the secrets `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`, `SEED_ADMIN_EMAIL` and `SEED_ADMIN_PASSWORD`.

The voice agent deploys separately with `lk agent deploy`. See [`voice/README.md`](voice/README.md).

## Good to know

- **Sign-in limits:** about 10 tries a minute per IP address and 20 per email.
- **Demo accounts** can browse and create 5 campaigns a day. They cannot call, change settings or delete.
- **Lead data services** and their free limits: [`docs/free-apis.md`](docs/free-apis.md).
- **D1 and empty values:** never store `None`; use `""` or `0`.
- **Smoke tests and the voice agent** use `https://neocortex.ittiworker.workers.dev`, because bot protection on the main domain can block them.

## Credits

Country, state and city lists come from [GeoNames](https://www.geonames.org) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)).
