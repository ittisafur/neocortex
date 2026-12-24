"""LLM package — provider routing, budget tracking, and routes.

Every module in this package is imported transitively from `src/entry.py`
and lands in the Worker snapshot. FastAPI and Pydantic run on Workers.

  - `types.py` and `router.py` are pure stdlib, no `workers`/`js` imports,
    directly pytest-testable under plain CPython.
  - `budget.py` records usage through `Database`.
  - No third-party runtime dependency (httpx/litellm/openai/anthropic) may be
    imported at module level anywhere in this package. Any future live call
    to a provider (OpenRouter/DeepSeek/Gemini/etc.) must `import httpx` (or
    equivalent) *inside* the function body that performs the call, so it
    never executes during the cold-start snapshot.
"""
