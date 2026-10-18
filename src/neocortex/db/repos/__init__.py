"""Thin repository classes over `neocortex.db.d1.D1`.

Each repo takes a `D1` instance in `__init__` and exposes small, explicit
methods — no ORM, no query builder. Kept out of the Worker's cold-start
critical path aside from the stdlib `datetime`/`uuid` imports.
"""
