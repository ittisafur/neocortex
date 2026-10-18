"""Shared pytest configuration for Neocortex.

Intentionally minimal: every test module under `tests/` currently bootstraps
its own `sys.path` insert for `src/` and relies on no shared fixtures
(auth and llm tests are self-contained — see `tests/auth/` and
`tests/llm/`). Add real shared fixtures here only when a second test suite
genuinely needs the same setup; don't grow this file speculatively.
"""
