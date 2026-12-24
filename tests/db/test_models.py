"""Compare every ORM model with the migrated sqlite schema, both directions."""

from __future__ import annotations

import re
import sqlite3

from sqlalchemy import create_engine
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.pool import StaticPool

from neocortex.db.models import Base
from db_support import make_engine


def _sqlite_tables(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )
    return [r[0] for r in rows]


def _norm_default(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text.lower().startswith("textclause("):
        text = text[len("textclause(") : -1].strip("'\"")
    return text


def _norm_type(declared: str) -> str:
    name = declared.upper()
    if name in {"FLOAT", "REAL", "DOUBLE"}:
        return "REAL"
    return name


def _norm_sql(sql: str | None) -> str | None:
    if sql is None:
        return None
    text = " ".join(sql.split())
    return text.replace(" (", "(").replace("( ", "(").replace(" )", ")")


def _table_info(conn: sqlite3.Connection, table: str) -> list[tuple]:
    rows = []
    for col in conn.execute(f"PRAGMA table_info({table})"):
        rows.append(
            (
                col["name"],
                _norm_type(col["type"]),
                int(col["notnull"]),
                _norm_default(col["dflt_value"]),
                int(col["pk"]),
            )
        )
    return rows


def _index_snapshot(conn: sqlite3.Connection, table: str) -> list[tuple]:
    indexes = []
    for idx in conn.execute(f"PRAGMA index_list({table})"):
        name = idx["name"]
        unique = int(idx["unique"])
        origin = idx["origin"]
        partial = int(idx["partial"]) if "partial" in idx.keys() else 0
        xinfo = []
        for col in conn.execute(f"PRAGMA index_xinfo({name})"):
            xinfo.append((col["name"], int(col["desc"]), int(col["key"]) if "key" in col.keys() else 1))
        sql_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE name = ?", (name,)
        ).fetchone()
        sql = _norm_sql(sql_row[0] if sql_row is not None else None)
        indexes.append((unique, origin, partial, tuple(xinfo), None if name.startswith("sqlite_autoindex_") else name, sql))
    return sorted(indexes, key=lambda item: (item[4] or "", str(item[3]), item[1]))


def _check_clauses(conn: sqlite3.Connection, table: str) -> list[str]:
    sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name = ?", (table,)
    ).fetchone()[0]
    found = re.findall(r"CHECK\s*\((?:[^()]|\([^()]*\))*\)", sql, flags=re.I)
    return sorted(" ".join(clause.split()).upper() for clause in found)


def _fk_snapshot(conn: sqlite3.Connection, table: str) -> set[tuple]:
    return {
        (fk["from"], fk["table"], fk["to"], fk["on_delete"])
        for fk in conn.execute(f"PRAGMA foreign_key_list({table})")
    }


def _model_engine() -> tuple[sqlite3.Connection, object]:
    conn = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    engine = create_engine(
        "sqlite://",
        creator=lambda: conn,
        poolclass=StaticPool,
        isolation_level="AUTOCOMMIT",
    )
    # Test-only: materialise the mapped schema so PRAGMA output can be compared.
    Base.metadata.create_all(engine)
    return conn, engine


def test_models_match_migrated_schema_both_directions():
    migrated = make_engine()
    mig = migrated._sqlite_conn
    model_conn, _model_engine_obj = _model_engine()

    schema_tables = _sqlite_tables(mig)
    model_tables = _sqlite_tables(model_conn)
    assert schema_tables == model_tables, (
        f"table drift: schema-only={sorted(set(schema_tables) - set(model_tables))} "
        f"model-only={sorted(set(model_tables) - set(schema_tables))}"
    )
    assert len(schema_tables) == 38

    for table in schema_tables:
        mig_cols = _table_info(mig, table)
        model_cols = _table_info(model_conn, table)
        assert mig_cols == model_cols, (
            f"{table} column drift (order/type/null/default/pk):\n"
            f"  migrated={mig_cols}\n  models={model_cols}"
        )
        assert _fk_snapshot(mig, table) == _fk_snapshot(model_conn, table), (
            f"{table} fk drift: schema={_fk_snapshot(mig, table)} "
            f"model={_fk_snapshot(model_conn, table)}"
        )
        assert _index_snapshot(mig, table) == _index_snapshot(model_conn, table), (
            f"{table} index drift:\n  migrated={_index_snapshot(mig, table)}\n"
            f"  models={_index_snapshot(model_conn, table)}"
        )
        assert _check_clauses(mig, table) == _check_clauses(model_conn, table), (
            f"{table} check drift: schema={_check_clauses(mig, table)} "
            f"model={_check_clauses(model_conn, table)}"
        )

    inspector = sa_inspect(migrated)
    assert set(inspector.get_table_names()) >= set(schema_tables)
