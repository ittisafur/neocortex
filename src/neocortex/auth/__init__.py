"""Auth package — password hashing, cookies, sessions, and routes.

STRICT RULE: every module in this package is on the Worker's cold-start
critical path (imported transitively from `src/entry.py`). Pyodide gives the
whole Worker a 1-second CPU budget to parse + execute all top-level code, and
we've already blown it twice today (FastAPI, then Starlette). So:

  - `password.py` and `cookies.py` are pure stdlib, no `workers`/`js` imports,
    directly pytest-testable under plain CPython.
  - `sessions.py` is stdlib-only helpers for session token/expiry math.
  - Only `routes.py` and `middleware.py` may import `neocortex.db.d1` and `workers.Response`.

Do not import anything heavy at module level in this package.
"""
