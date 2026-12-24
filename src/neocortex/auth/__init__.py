"""Auth package — password hashing, cookies, sessions, and routes.

Every module in this package is imported transitively from `src/entry.py`
and lands in the Worker snapshot. FastAPI and Pydantic run on Workers.

  - `password.py` and `cookies.py` stay importable under plain CPython.
  - `sessions.py` is stdlib-only helpers for session token/expiry math.
  - `routes.py` is a FastAPI router; `middleware.py` resolves sessions.
"""
