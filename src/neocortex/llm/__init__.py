"""LLM package — provider routing, budget tracking, and routes.

STRICT RULE: every module in this package is on the Worker's cold-start
critical path (imported transitively from `src/entry.py`). Pyodide gives the
whole Worker a 1-second CPU budget to parse + execute all top-level code, and
we've already blown it twice today (FastAPI, then Starlette, 1144-1623ms).
So:

  - `types.py` and `router.py` are pure stdlib, no `workers`/`js` imports,
    directly pytest-testable under plain CPython.
  - `budget.py`'s I/O functions and `routes.py` are the only modules that may
    know about `neocortex.db.d1.D1`.
  - No third-party runtime dependency (httpx/litellm/openai/anthropic) may be
    imported at module level anywhere in this package. Any future live call
    to a provider (OpenRouter/DeepSeek/Gemini/etc.) must `import httpx` (or
    equivalent) *inside* the function body that performs the call, so it
    never executes during the cold-start snapshot.
  - Only `routes.py` may import `workers.Response`.

Do not import anything heavy at module level in this package.
"""
