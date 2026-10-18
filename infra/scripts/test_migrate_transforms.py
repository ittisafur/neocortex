"""Unit tests for D1 dump → neocortex INSERT transforms (no network)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent
FIXTURES = SCRIPTS / "fixtures"
sys.path.insert(0, str(SCRIPTS))

from migrate_atlas import ATLAS_SCHEMA, ATLAS_TABLE_ORDER, main as atlas_main  # noqa: E402
from migrate_common import (  # noqa: E402
    coerce_value,
    parse_insert_statements,
    project_row,
    transform_tables,
    write_batched_sql,
)
from migrate_scout import SCOUT_SCHEMA, SCOUT_TABLE_ORDER, main as scout_main  # noqa: E402
from migrate_voice import VOICE_SCHEMA, VOICE_TABLE_ORDER, main as voice_main  # noqa: E402


def _no_null_literals(sql: str) -> None:
    # Never emit bare NULL in VALUES (neo never-NULL convention).
    assert not re.search(r"\bNULL\b", sql, re.IGNORECASE)


def test_parse_null_and_escaped_quotes():
    sql = (
        "INSERT INTO t (id, name, note) VALUES "
        "('a', NULL, 'it''s fine'), ('b', 'x', NULL);"
    )
    rows = parse_insert_statements(sql)["t"]
    assert rows[0]["name"] is None
    assert rows[0]["note"] == "it's fine"
    assert rows[1]["note"] is None


def test_parse_drops_workspace_id():
    sql = (
        "INSERT INTO campaigns (id, workspace_id, name) VALUES "
        "('c1', 'ws_x', 'N');"
    )
    row = parse_insert_statements(sql)["campaigns"][0]
    assert "workspace_id" not in row
    assert row["id"] == "c1"
    assert row["name"] == "N"


def test_coerce_none_by_type():
    assert coerce_value(None, "text") == ""
    assert coerce_value(None, "integer") == 0
    assert coerce_value(None, "real") == 0


def test_project_row_fills_missing_and_drops_extras():
    cols = [("id", "text"), ("score", "real"), ("note", "text")]
    out = project_row({"id": "x", "workspace_id": "ws", "extra": 1}, cols)
    assert out == {"id": "x", "score": 0.0, "note": ""}


def test_atlas_fixture_nulls_become_empty(tmp_path: Path):
    raw = parse_insert_statements((FIXTURES / "atlas_sample.sql").read_text())
    transformed = transform_tables(raw, ATLAS_SCHEMA, ATLAS_TABLE_ORDER)
    profile = transformed["company_profiles"][0]
    assert profile["description"] == ""
    assert profile["escalation_phone"] == ""
    assert profile["id"] == "cp_1"
    doc = transformed["knowledge_documents"][0]
    assert doc["error"] == ""
    assert doc["processed_at"] == ""
    icp = transformed["icps"][0]
    assert icp["approved_at"] == ""

    out = tmp_path / "atlas_import.sql"
    write_batched_sql(out, ATLAS_TABLE_ORDER, ATLAS_SCHEMA, transformed)
    sql = out.read_text()
    _no_null_literals(sql)
    assert "INSERT INTO company_profiles" in sql
    assert "cp_1" in sql
    # Table order: profiles before documents before chunks before icps
    assert sql.index("company_profiles") < sql.index("knowledge_documents")
    assert sql.index("knowledge_documents") < sql.index("knowledge_chunks")
    assert sql.index("knowledge_chunks") < sql.index("icps")


def test_scout_fixture_drops_workspace_and_skips_handoffs(tmp_path: Path):
    raw = parse_insert_statements((FIXTURES / "scout_sample.sql").read_text())
    assert "outreach_handoffs" in raw  # present in dump
    transformed = transform_tables(raw, SCOUT_SCHEMA, SCOUT_TABLE_ORDER)
    assert "outreach_handoffs" not in transformed
    camp = transformed["campaigns"][0]
    assert "workspace_id" not in camp
    assert camp["description"] == ""
    assert camp["atlas_icp_id"] == ""
    biz = transformed["businesses"][0]
    assert biz["legal_name"] == ""
    assert biz["employee_count"] == 0
    assert biz["latitude"] == pytest.approx(30.27)
    dossier = transformed["lead_dossiers"][0]
    assert dossier["icp_id"] == ""  # neo column absent in source
    assert dossier["angle"] == ""

    out = tmp_path / "scout_import.sql"
    write_batched_sql(out, SCOUT_TABLE_ORDER, SCOUT_SCHEMA, transformed)
    sql = out.read_text()
    _no_null_literals(sql)
    assert "workspace_id" not in sql
    assert "outreach_handoffs" not in sql
    assert sql.index("INSERT INTO campaigns") < sql.index("INSERT INTO businesses")
    assert sql.index("INSERT INTO businesses") < sql.index("INSERT INTO business_sources")


def test_voice_fixture_adds_business_id_skips_auth_and_profiles(tmp_path: Path):
    raw = parse_insert_statements((FIXTURES / "voice_sample.sql").read_text())
    assert "company_profiles" in raw
    assert "user" in raw
    transformed = transform_tables(raw, VOICE_SCHEMA, VOICE_TABLE_ORDER)
    assert "company_profiles" not in transformed
    assert "user" not in transformed
    task = transformed["call_tasks"][0]
    assert task["business_id"] == ""
    assert task["id"] == "task_1"
    log = transformed["call_logs"][0]
    assert log["lead_name"] == ""
    assert log["duration_seconds"] == 0

    out = tmp_path / "voice_import.sql"
    write_batched_sql(out, VOICE_TABLE_ORDER, VOICE_SCHEMA, transformed)
    sql = out.read_text()
    _no_null_literals(sql)
    assert "business_id" in sql
    assert "cp_sa_empty" not in sql
    assert "ops@example.com" not in sql
    assert sql.index("runtime_settings") < sql.index("call_logs")
    assert sql.index("call_logs") < sql.index("call_tasks")


def test_cli_dry_run_empty_fixture(capsys):
    empty = FIXTURES / "empty.sql"
    assert atlas_main(["--input", str(empty), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "company_profiles: 0" in out
    assert scout_main(["--input", str(empty), "--dry-run"]) == 0
    assert voice_main(["--input", str(empty), "--dry-run"]) == 0


def test_cli_writes_output(tmp_path: Path):
    out = tmp_path / "atlas_import.sql"
    rc = atlas_main(
        [
            "--input",
            str(FIXTURES / "atlas_sample.sql"),
            "--output",
            str(out),
        ]
    )
    assert rc == 0
    assert out.is_file()
    assert "INSERT INTO company_profiles" in out.read_text()


def test_cli_requires_output_without_dry_run():
    assert atlas_main(["--input", str(FIXTURES / "empty.sql")]) == 2


def test_multi_row_insert_batch():
    sql = "INSERT INTO t (id, n) VALUES ('a', 1), ('b', 2), ('c', 3);"
    rows = parse_insert_statements(sql)["t"]
    assert len(rows) == 3
    assert rows[2]["id"] == "c"
