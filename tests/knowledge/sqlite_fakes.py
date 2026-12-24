"""Sqlite-backed stand-ins so knowledge tests can keep dict-style assertions."""

from __future__ import annotations

import importlib.util
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from neocortex.db.session import Database

_SUPPORT_PATH = Path(__file__).resolve().parents[1] / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location(
    "neocortex_test_db_support_knowledge_fakes", _SUPPORT_PATH
)
_support = importlib.util.module_from_spec(_support_spec)
assert _support_spec.loader is not None
_support_spec.loader.exec_module(_support)

make_binding = _support.make_binding
make_engine = _support.make_engine
SqliteTableMap = _support.SqliteTableMap


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MutableTable:
    """Dict-like sqlite table keyed by `id`, supporting assignment used by tests."""

    def __init__(self, conn: Any, table: str) -> None:
        self._conn = conn
        self._table = table
        self._owner: KnowledgeSqlite | None = None

    def _row(self, key: str) -> dict | None:
        cur = self._conn.execute(
            f"SELECT * FROM {self._table} WHERE id = ?", (key,)
        )
        row = cur.fetchone()
        return dict(row) if row is not None else None

    def __getitem__(self, key: str) -> dict:
        row = self._row(key)
        if row is None:
            raise KeyError(key)
        return row

    def __setitem__(self, key: str, value: dict) -> None:
        row = dict(value)
        row.setdefault("id", key)
        now = _now()
        if self._table == "company_profiles":
            for col in (
                "description",
                "service_areas",
                "pricing",
                "hours",
                "guarantees",
                "benefits",
                "booking_rules",
                "prohibited_claims",
                "sales_tone",
                "escalation_phone",
                "escalation_email",
                "website_url",
            ):
                row.setdefault(col, "")
            row.setdefault("name", "")
            row.setdefault("services_json", "[]")
            row.setdefault("faqs_json", "[]")
            row.setdefault("qualification_questions_json", "[]")
            row.setdefault("objection_responses_json", "[]")
            row.setdefault("kind", "freelancer")
            row.setdefault("created_at", now)
            row.setdefault("updated_at", now)
        elif self._table == "knowledge_documents":
            row.setdefault("profile_id", "prof_1")
            if self._owner is not None:
                self._owner.ensure_profile(row["profile_id"])
            row.setdefault("filename", "a.pdf")
            row.setdefault("r2_key", "")
            row.setdefault("content_type", "application/pdf")
            row.setdefault("byte_size", 0)
            row.setdefault("status", "pending")
            row.setdefault("version", 1)
            row.setdefault("active", 1)
            row.setdefault("error", "")
            row.setdefault("uploaded_at", now)
            row.setdefault("processed_at", "")
        elif self._table == "knowledge_chunks":
            row.setdefault("document_id", "doc_1")
            row.setdefault("profile_id", "prof_1")
            if self._owner is not None:
                self._owner.ensure_document(row["document_id"], row["profile_id"])
            row.setdefault("chunk_index", 0)
            row.setdefault("text", "")
            row.setdefault("created_at", now)
        elif self._table == "icps":
            row.setdefault("profile_id", "prof_1")
            if self._owner is not None:
                self._owner.ensure_profile(row["profile_id"])
            row.setdefault("version", 1)
            row.setdefault("status", "draft")
            row.setdefault("title", "")
            row.setdefault("prompt", "")
            row.setdefault("icp_json", "{}")
            row.setdefault("approved_at", "")
            row.setdefault("created_at", now)
            row.setdefault("updated_at", now)
        cols = list(row.keys())
        placeholders = ", ".join("?" for _ in cols)
        col_sql = ", ".join(cols)
        self._conn.execute(
            f"INSERT OR REPLACE INTO {self._table} ({col_sql}) VALUES ({placeholders})",
            tuple(row[c] for c in cols),
        )

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and self._row(key) is not None

    def __eq__(self, other: object) -> bool:
        if other == {}:
            n = self._conn.execute(f"SELECT COUNT(*) FROM {self._table}").fetchone()[0]
            return n == 0
        return NotImplemented

    def __len__(self) -> int:
        return int(self._conn.execute(f"SELECT COUNT(*) FROM {self._table}").fetchone()[0])

    def pop(self, key: str, default: Any = None) -> Any:
        row = self._row(key)
        if row is None:
            return default
        self._conn.execute(f"DELETE FROM {self._table} WHERE id = ?", (key,))
        return row


class AppendRows:
    """List stand-in: `.append(partial_row)` inserts; `== []` checks emptiness."""

    def __init__(self, conn: Any, table: str, fill) -> None:
        self._conn = conn
        self._table = table
        self._fill = fill

    def append(self, row: dict) -> None:
        filled = self._fill(dict(row))
        cols = list(filled.keys())
        placeholders = ", ".join("?" for _ in cols)
        self._conn.execute(
            f"INSERT INTO {self._table} ({', '.join(cols)}) VALUES ({placeholders})",
            tuple(filled[c] for c in cols),
        )

    def __eq__(self, other: object) -> bool:
        if other == []:
            n = self._conn.execute(f"SELECT COUNT(*) FROM {self._table}").fetchone()[0]
            return n == 0
        return NotImplemented

    def __len__(self) -> int:
        return int(self._conn.execute(f"SELECT COUNT(*) FROM {self._table}").fetchone()[0])


class UsageRows:
    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def _rows(self) -> list[dict]:
        cur = self._conn.execute("SELECT * FROM provider_usage")
        return [dict(row) for row in cur.fetchall()]

    def __len__(self) -> int:
        return len(self._rows())

    def __getitem__(self, index: int) -> dict:
        return self._rows()[index]

    def __iter__(self):
        return iter(self._rows())


def make_knowledge_engine():
    return make_engine()


class KnowledgeSqlite:
    """Shared sqlite engine + dict views for knowledge repo/route tests."""

    def __init__(self) -> None:
        self._engine = make_knowledge_engine()
        self._binding = make_binding(self._engine)
        self._conn = self._binding._conn
        self.sqlalchemy_engine = self._engine
        self.database = Database(self._binding)
        self.rows = MutableTable(self._conn, "company_profiles")
        self.profiles = self.rows
        self.documents = MutableTable(self._conn, "knowledge_documents")
        self.chunks_map = MutableTable(self._conn, "knowledge_chunks")
        self.icps = MutableTable(self._conn, "icps")
        self._profiles = self.rows
        self._documents = self.documents
        self.jobs = SqliteTableMap(self._conn, "jobs")
        self.usage_rows = UsageRows(self._conn)
        self.chunks = AppendRows(self._conn, "knowledge_chunks", self._fill_chunk)
        self._doc_list = AppendRows(
            self._conn, "knowledge_documents", self._fill_document
        )
        self._icp_list = AppendRows(self._conn, "icps", self._fill_icp)
        self.rows._owner = self
        self.documents._owner = self
        self.chunks_map._owner = self
        self.icps._owner = self

    def prepare(self, sql: str):
        return self._binding.prepare(sql)

    def disable_foreign_keys(self) -> None:
        self._conn.execute("PRAGMA foreign_keys = OFF")

    def ensure_profile(self, profile_id: str, name: str = "") -> None:
        if self._profiles._row(profile_id) is None:
            self._profiles[profile_id] = {"id": profile_id, "name": name or profile_id}

    def ensure_document(self, document_id: str, profile_id: str = "prof_1") -> None:
        self.ensure_profile(profile_id)
        if self._documents._row(document_id) is None:
            self._documents[document_id] = {
                "id": document_id,
                "profile_id": profile_id,
            }

    def _fill_chunk(self, row: dict) -> dict:
        row.setdefault("id", f"chk_{row.get('document_id', 'x')}_{row.get('profile_id', 'x')}")
        row.setdefault("document_id", "doc_cascade")
        row.setdefault("profile_id", "prof_cascade")
        self.ensure_document(row["document_id"], row["profile_id"])
        row.setdefault("chunk_index", 0)
        row.setdefault("text", "chunk")
        row.setdefault("created_at", _now())
        return row

    def _fill_document(self, row: dict) -> dict:
        row.setdefault("id", f"doc_{row.get('profile_id', 'x')}")
        row.setdefault("profile_id", "prof_cascade")
        self.ensure_profile(row["profile_id"])
        row.setdefault("filename", "a.pdf")
        row.setdefault("r2_key", "k")
        row.setdefault("content_type", "application/pdf")
        row.setdefault("byte_size", 0)
        row.setdefault("status", "pending")
        row.setdefault("version", 1)
        row.setdefault("active", 1)
        row.setdefault("error", "")
        row.setdefault("uploaded_at", _now())
        row.setdefault("processed_at", "")
        return row

    def _fill_icp(self, row: dict) -> dict:
        row.setdefault("id", f"icp_{row.get('profile_id', 'x')}")
        row.setdefault("profile_id", "prof_cascade")
        self.ensure_profile(row["profile_id"])
        row.setdefault("version", 1)
        row.setdefault("status", "draft")
        row.setdefault("title", "")
        row.setdefault("prompt", "")
        row.setdefault("icp_json", "{}")
        row.setdefault("approved_at", "")
        row.setdefault("created_at", _now())
        row.setdefault("updated_at", _now())
        return row


class ProfileRepoDb(KnowledgeSqlite):
    """profiles repo tests: `.rows`, `.chunks`, `.documents`, `.icps` as lists."""

    def __init__(self) -> None:
        super().__init__()
        self.documents = self._doc_list
        self.icps = self._icp_list


class DocumentRepoDb(KnowledgeSqlite):
    def __init__(self) -> None:
        super().__init__()
        self.rows = self.documents
        for profile_id in ("prof_1", "prof_a", "prof_b"):
            self.ensure_profile(profile_id)


class ChunkRepoDb(KnowledgeSqlite):
    def __init__(self) -> None:
        super().__init__()
        self.chunks = self.chunks_map
        self.documents = _ChunkDocuments(self._conn, self)
        for profile_id in ("prof_1", "prof_other"):
            self.ensure_profile(profile_id)
        self.ensure_document("doc_1", "prof_1")
        self.ensure_document("doc_2", "prof_1")


class IcpRepoDb(KnowledgeSqlite):
    def __init__(self) -> None:
        super().__init__()
        self.rows = self.icps
        self.ensure_profile("prof_1")
        self.ensure_profile("prof_2")


class SearchDb(ChunkRepoDb):
    """Keyword-fallback search tests: seed chunks plus ready parent documents."""

    def __init__(self, chunks: list[dict] | None = None) -> None:
        super().__init__()
        seen: set[str] = set()
        for chunk in chunks or []:
            doc_id = chunk["document_id"]
            if doc_id not in seen:
                self.documents[doc_id] = {
                    "active": 1,
                    "status": "ready",
                    "profile_id": chunk.get("profile_id", "prof_1"),
                }
                seen.add(doc_id)
            self.chunks[chunk["id"]] = dict(chunk)


class IngestionDb(KnowledgeSqlite):
    def __init__(self, document: dict) -> None:
        super().__init__()
        self.documents[document["id"]] = dict(document)
        self.chunks = self.chunks_map


class IcpGenerationDb(KnowledgeSqlite):
    def __init__(self, profiles: dict[str, dict] | None = None) -> None:
        super().__init__()
        for profile_id, row in (profiles or {}).items():
            self.profiles[profile_id] = dict(row)


class _ChunkDocuments:
    """`db.documents[id] = {active, status}` as chunks tests do."""

    def __init__(self, conn: Any, owner: KnowledgeSqlite) -> None:
        self._conn = conn
        self._owner = owner

    def __setitem__(self, key: str, value: dict) -> None:
        profile_id = value.get("profile_id", "prof_1")
        self._owner.ensure_profile(profile_id)
        row = {
            "id": key,
            "profile_id": profile_id,
            "filename": value.get("filename", "a.pdf"),
            "r2_key": value.get("r2_key", "k"),
            "content_type": "application/pdf",
            "byte_size": 0,
            "status": value.get("status", "pending"),
            "version": 1,
            "active": value.get("active", 1),
            "error": "",
            "uploaded_at": _now(),
            "processed_at": "",
        }
        cols = list(row.keys())
        placeholders = ", ".join("?" for _ in cols)
        self._conn.execute(
            f"INSERT OR REPLACE INTO knowledge_documents ({', '.join(cols)}) VALUES ({placeholders})",
            tuple(row[c] for c in cols),
        )
