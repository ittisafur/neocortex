"""0014_neutral_schema_defaults.sql rebuilds eight workspace/CRM tables to
change two column defaults. Runs the real migration SQL on sqlite3 with
foreign keys ON, the way D1 enforces them.

The pre-0014 schema is not in this repo (it came from migrations applied
straight to the live DB), so the "existing database" case builds it from
0014's own output with the two defaults swapped for placeholder values.
The DDL is otherwise identical to what the live tables had.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

_MIGRATIONS = Path(__file__).resolve().parents[2] / "infra" / "migrations"
_M0014 = _MIGRATIONS / "0014_neutral_schema_defaults.sql"

_TABLES = (
    "workspaces",
    "workspace_memberships",
    "workspace_invites",
    "outreach_handoffs",
    "deals",
    "activities",
    "sales_reports",
    "proposals",
)
_CRM = ("outreach_handoffs", "deals", "activities", "sales_reports", "proposals")


def _apply(conn: sqlite3.Connection, sql: str) -> None:
    # D1 runs each migration file as one transaction.
    conn.executescript("BEGIN;\n" + sql + "\nCOMMIT;")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _base_migrations(conn: sqlite3.Connection) -> None:
    for path in sorted(_MIGRATIONS.glob("*.sql")):
        if path.name < _M0014.name:
            _apply(conn, path.read_text())


def _schema(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    rows = conn.execute(
        "SELECT type, sql FROM sqlite_master"
        " WHERE tbl_name IN (%s) AND sql IS NOT NULL"
        " ORDER BY type DESC, name" % ",".join("?" * len(_TABLES)),
        _TABLES,
    ).fetchall()
    return [(r["type"], r["sql"]) for r in rows]


def _old_schema_db() -> sqlite3.Connection:
    """A DB that looks like production before 0014, with seeded rows."""
    ref = _connect()
    _base_migrations(ref)
    _apply(ref, _M0014.read_text())
    old_ddl = [
        sql.replace("DEFAULT 'Neocortex'", "DEFAULT 'OldBrand'").replace(
            "DEFAULT 'ws_default'", "DEFAULT 'ws_old'"
        )
        for _, sql in _schema(ref)
    ]

    conn = _connect()
    _base_migrations(conn)
    _apply(conn, ";\n".join(old_ddl) + ";")
    ts = "2026-01-01T00:00:00Z"
    conn.executescript(
        f"""
        INSERT INTO users (id, email, password_hash, created_at, updated_at)
          VALUES ('u1', 'a@example.com', 'x', '{ts}', '{ts}'),
                 ('u2', 'b@example.com', 'x', '{ts}', '{ts}');
        INSERT INTO workspaces (id, name, slug, created_at, updated_at)
          VALUES ('ws_1', 'One', 'one', '{ts}', '{ts}');
        INSERT INTO workspace_memberships
          (id, workspace_id, user_id, role, created_at, updated_at)
          VALUES ('m1', 'ws_1', 'u1', 'owner', '{ts}', '{ts}'),
                 ('m2', 'ws_1', 'u2', 'ops', '{ts}', '{ts}');
        INSERT INTO workspace_invites
          (id, workspace_id, email, token, expires_at, created_at, updated_at)
          VALUES ('i1', 'ws_1', 'c@example.com', 'tok1', '{ts}', '{ts}', '{ts}');
        INSERT INTO deals (id, business_id, created_at, updated_at)
          VALUES ('d1', 'b1', '{ts}', '{ts}');
        """
    )
    return conn


def _snapshot(conn: sqlite3.Connection) -> dict[str, list[tuple]]:
    return {
        t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        for t in _TABLES
    }


def test_existing_db_keeps_rows_and_gets_neutral_defaults():
    conn = _old_schema_db()
    before = _snapshot(conn)
    assert before["deals"][0][1] == "ws_old"  # old default really applied

    _apply(conn, _M0014.read_text())

    # The cascade trap: dropping workspaces must not empty its children.
    assert _snapshot(conn) == before
    assert len(before["workspace_memberships"]) == 2
    assert len(before["workspace_invites"]) == 1
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

    conn.execute(
        "INSERT INTO workspaces (id, created_at, updated_at) VALUES ('ws_2', 't', 't')"
    )
    assert (
        conn.execute("SELECT brand_name FROM workspaces WHERE id = 'ws_2'").fetchone()[0]
        == "Neocortex"
    )
    for table in _CRM:
        col = {r["name"]: r for r in conn.execute(f"PRAGMA table_info({table})")}
        assert col["workspace_id"]["dflt_value"] == "'ws_default'", table

    leftovers = conn.execute(
        "SELECT name FROM sqlite_master"
        " WHERE name LIKE '%\\_new' ESCAPE '\\' OR name LIKE '%\\_stash' ESCAPE '\\'"
    ).fetchall()
    assert leftovers == []


def test_child_foreign_keys_still_cascade_from_rebuilt_workspaces():
    conn = _old_schema_db()
    _apply(conn, _M0014.read_text())

    for child in ("workspace_memberships", "workspace_invites"):
        fks = conn.execute(f"PRAGMA foreign_key_list({child})").fetchall()
        assert ("workspaces", "workspace_id", "id", "CASCADE") in [
            (r["table"], r["from"], r["to"], r["on_delete"]) for r in fks
        ]

    conn.execute("DELETE FROM workspaces WHERE id = 'ws_1'")
    assert conn.execute("SELECT count(*) FROM workspace_memberships").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM workspace_invites").fetchone()[0] == 0


def test_fresh_db_gets_tables_with_neutral_defaults():
    conn = _connect()
    _base_migrations(conn)
    _apply(conn, _M0014.read_text())

    names = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert set(_TABLES) <= names
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    ws = {r["name"]: r for r in conn.execute("PRAGMA table_info(workspaces)")}
    assert ws["brand_name"]["dflt_value"] == "'Neocortex'"
