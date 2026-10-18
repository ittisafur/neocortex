"""Shared helpers: parse D1/SQLite dumps → never-NULL neocortex INSERT batches."""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence

# Column type tags matching neo migration conventions.
ColType = str  # "text" | "integer" | "real"
Schema = dict[str, list[tuple[str, ColType]]]

# Always dropped when present in source dumps (single-tenant neocortex).
DROP_COLUMNS = frozenset({"workspace_id"})

DEFAULT_BATCH_SIZE = 50

_INSERT_HEAD_RE = re.compile(
    r"INSERT\s+(?:OR\s+\w+\s+)?INTO\s+[\"'`]?(\w+)[\"'`]?\s*"
    r"(?:\(([^)]*)\))?\s*"
    r"VALUES\s*",
    re.IGNORECASE,
)


def null_default(col_type: ColType) -> Any:
    if col_type == "text":
        return ""
    return 0


def coerce_value(value: Any, col_type: ColType) -> Any:
    """Replace None with '' / 0; leave other values as-is (typed for SQL emit)."""
    if value is None:
        return null_default(col_type)
    if col_type == "text":
        return str(value)
    if col_type == "integer":
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return int(value)
        s = str(value).strip()
        if s == "":
            return 0
        return int(float(s))
    # real
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if s == "":
        return 0.0
    return float(s)


def project_row(
    row: Mapping[str, Any],
    columns: Sequence[tuple[str, ColType]],
    *,
    extras: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Map a source row onto neo columns: drop extras, fill missing, never NULL."""
    out: dict[str, Any] = {}
    extras = extras or {}
    for name, col_type in columns:
        if name in extras:
            raw = extras[name]
        elif name in row:
            raw = row[name]
        else:
            raw = None
        out[name] = coerce_value(raw, col_type)
    return out


def _skip_ws(s: str, i: int) -> int:
    n = len(s)
    while i < n and s[i].isspace():
        i += 1
    return i


def _parse_sql_value(s: str, i: int) -> tuple[Any, int]:
    """Parse one SQL literal starting at s[i]. Returns (value, next_index)."""
    i = _skip_ws(s, i)
    if i >= len(s):
        raise ValueError("unexpected end of VALUES")

    if s.startswith("NULL", i) and (i + 4 >= len(s) or not s[i + 4].isalnum()):
        return None, i + 4

    ch = s[i]
    if ch in ("'", '"'):
        quote = ch
        i += 1
        parts: list[str] = []
        while i < len(s):
            if s[i] == quote:
                if i + 1 < len(s) and s[i + 1] == quote:
                    parts.append(quote)
                    i += 2
                    continue
                return "".join(parts), i + 1
            parts.append(s[i])
            i += 1
        raise ValueError("unterminated string literal")

    # blob X'...'
    if (ch == "X" or ch == "x") and i + 1 < len(s) and s[i + 1] == "'":
        end = s.find("'", i + 2)
        if end < 0:
            raise ValueError("unterminated blob literal")
        return s[i : end + 1], end + 1

    # number
    m = re.match(r"[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?", s[i:])
    if m:
        token = m.group(0)
        i2 = i + len(token)
        if "." in token or "e" in token.lower():
            return float(token), i2
        return int(token), i2

    raise ValueError(f"unrecognized SQL value near {s[i : i + 40]!r}")


def _parse_value_tuples(s: str, start: int) -> tuple[list[list[Any]], int]:
    """Parse `(v,...), (v,...)` … until statement end. Returns (rows, next_index)."""
    rows: list[list[Any]] = []
    i = _skip_ws(s, start)
    while i < len(s):
        if s[i] == ";":
            return rows, i + 1
        if s[i] == ",":
            i = _skip_ws(s, i + 1)
            continue
        if s[i] != "(":
            # end of this INSERT (next statement / garbage)
            return rows, i
        i += 1
        vals: list[Any] = []
        while True:
            i = _skip_ws(s, i)
            if i < len(s) and s[i] == ")":
                i += 1
                break
            val, i = _parse_sql_value(s, i)
            vals.append(val)
            i = _skip_ws(s, i)
            if i < len(s) and s[i] == ",":
                i += 1
                continue
            if i < len(s) and s[i] == ")":
                i += 1
                break
            raise ValueError(f"expected ',' or ')' in VALUES near {s[i : i + 40]!r}")
        rows.append(vals)
        i = _skip_ws(s, i)
        if i < len(s) and s[i] == ";":
            return rows, i + 1
        if i < len(s) and s[i] == ",":
            continue
        return rows, i
    return rows, i


def parse_insert_statements(sql: str) -> dict[str, list[dict[str, Any]]]:
    """
    Parse INSERT INTO … VALUES statements from a dump.

    Returns table_name → list of row dicts (column names from INSERT list,
    or positional keys col_0, col_1, … when no column list is present).

    Prefer `load_dump_tables` for real wrangler exports (they use replace()/char()).
    This literal parser remains for simple fixtures and unit tests.
    """
    tables: dict[str, list[dict[str, Any]]] = {}
    pos = 0
    while True:
        m = _INSERT_HEAD_RE.search(sql, pos)
        if not m:
            break
        table = m.group(1)
        col_blob = m.group(2)
        columns: list[str] | None
        if col_blob is not None:
            columns = [c.strip().strip("\"'`") for c in col_blob.split(",") if c.strip()]
        else:
            columns = None
        value_rows, next_pos = _parse_value_tuples(sql, m.end())
        bucket = tables.setdefault(table, [])
        for vals in value_rows:
            if columns is None:
                row = {f"col_{i}": v for i, v in enumerate(vals)}
            else:
                if len(vals) != len(columns):
                    raise ValueError(
                        f"{table}: column count {len(columns)} != value count {len(vals)}"
                    )
                row = dict(zip(columns, vals, strict=True))
            # Drop workspace_id early so callers never see it.
            row = {k: v for k, v in row.items() if k not in DROP_COLUMNS}
            bucket.append(row)
        pos = next_pos
    return tables


def load_dump_tables(dump_path: Path) -> dict[str, list[dict[str, Any]]]:
    """Load a wrangler/SQLite dump into a temp DB and return all user tables as row dicts.

    Handles wrangler export idioms (`replace(...,'\\n',char(10))`, etc.) that the
    literal INSERT parser cannot. Drops `workspace_id` from every row.
    """
    sql = dump_path.read_text(encoding="utf-8")
    # Prefer sqlite load; fall back to literal parser for tiny fixture dumps that
    # are INSERT-only (no CREATE TABLE) — executescript would fail without schema.
    try:
        with tempfile.TemporaryDirectory(prefix="neocortex-migrate-") as tmp:
            db_path = Path(tmp) / "source.db"
            con = sqlite3.connect(str(db_path))
            try:
                con.executescript(sql)
                con.row_factory = sqlite3.Row
                names = [
                    r[0]
                    for r in con.execute(
                        "SELECT name FROM sqlite_master "
                        "WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                        "AND name NOT LIKE '_cf_%' AND name != 'd1_migrations' "
                        "ORDER BY name"
                    ).fetchall()
                ]
                out: dict[str, list[dict[str, Any]]] = {}
                for name in names:
                    rows = con.execute(f'SELECT * FROM "{name}"').fetchall()
                    bucket: list[dict[str, Any]] = []
                    for row in rows:
                        d = {k: row[k] for k in row.keys() if k not in DROP_COLUMNS}
                        bucket.append(d)
                    out[name] = bucket
                return out
            finally:
                con.close()
    except sqlite3.Error:
        return parse_insert_statements(sql)


def sql_literal(value: Any) -> str:
    if value is None:
        # Should not happen after coerce; emit empty text as safety net.
        return "''"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value == int(value):
            return str(int(value))
        return repr(value)
    s = str(value).replace("'", "''")
    return f"'{s}'"


def format_insert_batch(
    table: str,
    columns: Sequence[str],
    rows: Sequence[Mapping[str, Any]],
) -> str:
    if not rows:
        return ""
    col_list = ", ".join(columns)
    value_groups: list[str] = []
    for row in rows:
        vals = ", ".join(sql_literal(row[c]) for c in columns)
        value_groups.append(f"({vals})")
    return f"INSERT INTO {table} ({col_list}) VALUES\n  " + ",\n  ".join(value_groups) + ";\n"


def write_batched_sql(
    output_path: Path,
    table_order: Sequence[str],
    schema: Schema,
    rows_by_table: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
    header: str = "",
) -> dict[str, int]:
    """Write INSERT batches; returns per-table row counts written."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    parts: list[str] = []
    if header:
        parts.append(header.rstrip() + "\n\n")
    parts.append("PRAGMA foreign_keys = OFF;\n\n")

    for table in table_order:
        columns_meta = schema[table]
        col_names = [c for c, _ in columns_meta]
        rows = list(rows_by_table.get(table, []))
        counts[table] = len(rows)
        if not rows:
            continue
        parts.append(f"-- {table}: {len(rows)} row(s)\n")
        for i in range(0, len(rows), batch_size):
            batch = rows[i : i + batch_size]
            parts.append(format_insert_batch(table, col_names, batch))
            parts.append("\n")

    parts.append("PRAGMA foreign_keys = ON;\n")
    output_path.write_text("".join(parts), encoding="utf-8")
    return counts


def transform_tables(
    raw: Mapping[str, Sequence[Mapping[str, Any]]],
    schema: Schema,
    table_order: Sequence[str],
    *,
    row_extras: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """
    Project raw dump rows onto neo schema for each table in table_order.

    Tables present in the dump but not in schema/order are ignored
    (auth, outreach_handoffs, jobs, etc.).
    """
    row_extras = row_extras or {}
    out: dict[str, list[dict[str, Any]]] = {}
    for table in table_order:
        columns = schema[table]
        extras_for_table = row_extras.get(table, {})
        projected: list[dict[str, Any]] = []
        for row in raw.get(table, []):
            projected.append(project_row(row, columns, extras=extras_for_table))
        out[table] = projected
    return out


def print_counts(label: str, counts: Mapping[str, int]) -> None:
    total = sum(counts.values())
    print(f"{label}: {total} total row(s)")
    for table, n in counts.items():
        print(f"  {table}: {n}")


def build_arg_parser(description: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=description)
    p.add_argument(
        "--input",
        required=True,
        type=Path,
        help="Path to source D1 SQL dump",
    )
    p.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Path for neocortex-compatible INSERT SQL (required unless --dry-run)",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse and print per-table row counts only; do not write output",
    )
    p.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        help=f"Rows per INSERT statement (default {DEFAULT_BATCH_SIZE})",
    )
    return p


def run_migrate(
    *,
    description: str,
    schema: Schema,
    table_order: Sequence[str],
    argv: Sequence[str] | None = None,
    header: str = "",
    row_extras_fn=None,
) -> int:
    """Shared CLI entry for migrate_*.py scripts. Returns process exit code."""
    args = build_arg_parser(description).parse_args(argv)
    if not args.dry_run and args.output is None:
        print("error: --output is required unless --dry-run", file=sys.stderr)
        return 2
    if not args.input.is_file():
        print(f"error: input not found: {args.input}", file=sys.stderr)
        return 2

    raw = load_dump_tables(args.input)
    extras = row_extras_fn(raw) if row_extras_fn else None
    transformed = transform_tables(raw, schema, table_order, row_extras=extras)
    counts = {t: len(transformed[t]) for t in table_order}

    if args.dry_run:
        print_counts(f"dry-run {args.input}", counts)
        return 0

    assert args.output is not None
    written = write_batched_sql(
        args.output,
        table_order,
        schema,
        transformed,
        batch_size=args.batch_size,
        header=header,
    )
    print_counts(f"wrote {args.output}", written)
    return 0


def load_fixture_sql(path: Path | str) -> dict[str, list[dict[str, Any]]]:
    """Test helper: load a fixture dump path (sqlite or literal INSERT)."""
    return load_dump_tables(Path(path))
