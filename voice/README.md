# Neocortex voice agent

LiveKit Cloud–hosted Python agent (SIP outbound). Talks to the Neocortex Worker over `WORKER_URL` for settings, prompts, bookings, and knowledge.

Voice engines (runtime setting `voice_engine`, default `realtime`):

- **English, `realtime`:** OpenAI `gpt-realtime-2.1` speech-to-speech through LiveKit Inference (`voice_model` can pick `gpt-realtime-2.1-mini`; `voice` is an OpenAI voice, anything else falls back to `cedar`). Silero VAD + LiveKit turn detector drive turns, with adaptive barge-in. No OpenAI key: it bills to the LiveKit project.
- **English, `pipeline` (rollback):** Deepgram `nova-3` STT → Gemini text LLM (`GEMINI_LLM_MODEL`, default `gemini-3.5-flash-lite`) → Cartesia `sonic-3` TTS (via LiveKit Inference).
- **Bangla (always pipeline):** Google Cloud Speech `chirp_3` STT → Gemini text LLM → Google Cloud TTS (`bn-IN` voices). Needs `GOOGLE_CREDENTIALS` / `GCP_SERVICE_ACCOUNT_JSON`.

Agent id (existing LiveKit Cloud agent): `CA_kPqLBeRcq556`  
Project subdomain: `fns-poc-1-yxda85dr`  
See `livekit.toml`.

## Layout

Flat package at `voice/` (same layout as sales-agent `agent/`):

- `agent.py` — entrypoint (`python agent.py start`)
- `tools.py`, `prompts.py`, `settings.py`, `api_client.py`, …
- `Dockerfile` / `.dockerignore` — LiveKit Cloud build
- `.env.secrets.example` — template for agent secrets (no LIVEKIT_* keys)

Imports stay flat (`from prompts import …`) so the Docker `CMD` works unchanged.

## Secrets

1. Copy `.env.secrets.example` → `.env.secrets` and fill real values.
2. **`WORKER_URL` must point at Neocortex**, not the old sales-agent Worker. Default in the example:

   `https://neocortex.ittiworker.workers.dev`

3. LiveKit injects `LIVEKIT_URL` / `LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET` on Cloud — do not put those in `.env.secrets`.
4. `.env.secrets` (and `.env.secrets.*`, e.g. a production copy) is gitignored; never commit it.
5. Default timezone is `America/Chicago` (`AGENT_TIMEZONE`); Bangladesh market uses `Asia/Dhaka`.

## Run locally

```bash
cd voice
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# optional: pip install pytest   # for tests

# Unit tests (no LiveKit login required)
python3 -m pytest tests/ -q
# or: python3 tests/test_agent.py

# Dev agent (needs LiveKit project credentials in env + .env.secrets)
set -a && source .env.secrets && set +a
lk agent dev
# or: python agent.py dev
```

## Deploy (LiveKit Cloud)

From `voice/`, with `lk` logged in (`lk cloud auth` / project selected):

```bash
cd voice
lk agent deploy --secrets-file .env.secrets
```

Useful related commands (`lk agent --help`):

| Command | Purpose |
| --- | --- |
| `lk agent deploy` | Deploy a new version of the agent |
| `lk agent update` | Update metadata/secrets (restarts agent) |
| `lk agent update-secrets` | Push secrets only (restarts) |
| `lk agent status` / `logs` | Inspect running agent |
| `lk agent list` | List Cloud agents |

This tree keeps the existing agent id in `livekit.toml` so deploy **updates** `CA_kPqLBeRcq556` rather than creating a new agent.

## Worker contract

The agent calls Neocortex internal HTTP APIs (`/internal/settings`, `/internal/prompt`, booking/knowledge routes) with `Authorization: Bearer $AGENT_API_TOKEN`. Ensure the Worker secrets match `.env.secrets`.
