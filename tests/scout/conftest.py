"""Shared test fixtures for `tests/scout/*`.

Two concerns, both scoped to this test package only (mirrors `tests/jobs/
conftest.py` / `tests/knowledge/conftest.py`'s own scoping):

1. Make `src/` importable (same `sys.path` bootstrap every other test
   package does) and install a minimal fake `workers` module (`Response`
   only — nothing under `neocortex.scout` needs `Blob`/R2/AI bindings).

2. `FakeD1`: unlike the hand-rolled per-table `FakeD1`s in `tests/jobs/
   test_jobs_repo.py` / `tests/knowledge/test_profiles_repo.py` (which
   pattern-match specific SQL text per query), this one is backed by a
   REAL in-memory `sqlite3` connection with the actual migration SQL
   (`0001_init.sql` for `jobs`, `0003_scout.sql` for every Scout table)
   executed against it. Justification for diverging from the established
   per-file-handwritten-fake convention: this phase introduces five new
   repos plus two orchestration modules plus a routes module, all
   genuinely exercising JOINs (`CampaignsRepo.get_stats`), dynamic WHERE
   clauses (`BusinessesRepo.list`), and foreign-key-constrained inserts
   across tables (`business_sources`/`campaign_leads`/`business_research`
   all reference `businesses`/`campaigns`) — hand-matching every exact SQL
   string across that many call sites would be a large amount of brittle,
   low-value code that re-implements a SQL engine one query at a time.
   SQLite is what D1 actually runs on, so executing the REAL migration SQL
   against stdlib `sqlite3` is a strictly more faithful fake than a
   string-matching switch statement — it validates real `JOIN`/`EXISTS`/
   `UNIQUE INDEX`/`FOREIGN KEY` behavior, not just "did we send roughly the
   right columns". It still enforces this codebase's "never bind None"
   rule the same way `neocortex.db.d1.D1._prepare` does, so a regression
   that defaults a field to `None` instead of `""`/`0` fails the test the
   same way it would against a hand-rolled fake. Flagged to the integrator
   as a pattern worth lifting into `tests/knowledge`/`tests/jobs` too, not
   just left here.

3. Fake stand-ins for sibling `neocortex.scout.*` modules that may not have
   landed on disk yet when these tests run (`dedupe`, `gbp_claim`,
   `website_fetcher`, `website_signals`, `deterministic_scores`,
   `providers.google_places` — `normalize` already exists on disk at the
   time this was written, so it's never faked). Each fake is installed
   into `sys.modules` ONLY if `importlib.util.find_spec` can't find a real
   module AND nothing has already claimed that name — so if/when the
   sibling's real files land, these fakes get out of the way automatically
   on the next fresh test run (each `pytest` invocation re-evaluates
   `find_spec` from scratch; nothing here is cached across runs). Every
   fake implements the EXACT function/class signatures documented in the
   task brief (and cross-checked against each real TS source file where
   named), with simple-but-real logic (not empty stubs) so tests against
   `discovery.py`/`research.py` exercise meaningful behavior even before
   the sibling's real implementations exist.
"""

from __future__ import annotations

import importlib.util
import sqlite3
import sys
import types
from pathlib import Path
from typing import Any

_SUPPORT_PATH = Path(__file__).resolve().parents[1] / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location("neocortex_test_db_support", _SUPPORT_PATH)
_support = importlib.util.module_from_spec(_support_spec)
assert _support_spec.loader is not None
_support_spec.loader.exec_module(_support)

_ROOT = Path(__file__).resolve().parents[2]
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

_MIGRATION_PATHS = (
    _ROOT / "infra" / "migrations" / "0001_init.sql",
    _ROOT / "infra" / "migrations" / "0002_atlas.sql",  # icps FK for dossiers
    _ROOT / "infra" / "migrations" / "0003_scout.sql",
    _ROOT / "infra" / "migrations" / "0004_scout_ai.sql",
    _ROOT / "infra" / "migrations" / "0006_fk_indexes.sql",
    _ROOT / "infra" / "migrations" / "0007_rbac_demo.sql",
    _ROOT / "infra" / "migrations" / "0013_profile_kind.sql",
    _ROOT / "infra" / "migrations" / "0015_contacts_merge.sql",
    _ROOT / "infra" / "migrations" / "0018_lead_briefs.sql",
)

# ---------------------------------------------------------------------------
# 1. Fake `workers` module (Response only).
# ---------------------------------------------------------------------------
if "workers" not in sys.modules:
    try:
        import workers  # noqa: F401
    except ModuleNotFoundError:
        fake_workers = types.ModuleType("workers")

        class _FakeResponse:
            def __init__(self, body: str = "", status: int = 200, headers: dict | None = None) -> None:
                self.body = body
                self.status = status
                self.headers = headers or {}

        fake_workers.Response = _FakeResponse
        sys.modules["workers"] = fake_workers

# Ensure `fetch` exists on whatever ended up in `sys.modules["workers"]`,
# regardless of who installed it — mirrors `tests/knowledge/conftest.py`'s
# own defensive pattern for `Blob` (a sibling test package's conftest
# might get collected first and install ITS OWN fake `workers` module
# with `Response` but no `fetch`, since nothing under e.g. `tests/jobs`
# needs it). `neocortex.scout.{gbp_claim,website_fetcher,
# providers.google_places}` all do `from workers import fetch` at module
# import time, so this must exist as an importable symbol regardless of
# whether any individual test actually calls it — tests in this package
# that exercise research/discovery end-to-end monkeypatch the
# higher-level `fetch_website`/`scrape_gbp_claim_status` functions
# instead of relying on this fake's exact response shape (see
# `test_discovery.py`/`test_research.py`), so this fake's behavior is
# intentionally minimal: a generic always-200-empty-body response.
if not hasattr(sys.modules["workers"], "fetch"):

    class _FakeFetchHeaders:
        def __init__(self, data: dict | None = None) -> None:
            self._data = {k.lower(): v for k, v in (data or {}).items()}

        def get(self, key: str, default: Any = None) -> Any:
            return self._data.get(key.lower(), default)

    class _FakeFetchResponse:
        def __init__(self, status: int = 200, headers: dict | None = None, body: str = "") -> None:
            self.status = status
            self.headers = _FakeFetchHeaders(headers)
            self._body = body

        async def text(self) -> str:
            return self._body

    async def _fake_fetch(url: str, **kwargs: Any) -> _FakeFetchResponse:
        return _FakeFetchResponse(status=200, headers={"content-type": "text/html"}, body="")

    sys.modules["workers"].fetch = _fake_fetch


# ---------------------------------------------------------------------------
# FakeFetchResponse + fixture used by test_google_places_provider.py
# (and available to any scout test that needs a controllable fetch body).
# ---------------------------------------------------------------------------
import json as _json

import pytest as _pytest


class FakeFetchResponse:
    """Minimal stand-in for `workers.Response` / pyodide FetchResponse —
    `.status`, `.headers.get()`, `await .text()`, `await .json()`."""

    def __init__(
        self,
        *,
        status: int = 200,
        headers: dict | None = None,
        body: str = "",
        json_data: Any = None,
    ) -> None:
        self.status = status
        self.headers = headers or {"content-type": "application/json"}
        if json_data is not None:
            self._body = _json.dumps(json_data)
            self._json = json_data
        else:
            self._body = body
            self._json = None

    def get(self, key: str, default: Any = None) -> Any:
        # Allow both Mapping-style headers and a plain dict with .get.
        if hasattr(self.headers, "get"):
            return self.headers.get(key, default)
        return default

    async def text(self) -> str:
        return self._body

    async def json(self) -> Any:
        if self._json is not None:
            return self._json
        return _json.loads(self._body) if self._body else {}


@_pytest.fixture
def fake_fetch_response():
    """Factory: `fake_fetch_response(status=200, json_data={...})`."""

    def _factory(
        *,
        status: int = 200,
        headers: dict | None = None,
        body: str = "",
        json_data: Any = None,
    ) -> FakeFetchResponse:
        # Headers need a .get() that is case-insensitive enough for the
        # provider (it only reads content-type via response.json() path).
        hdrs = headers or {}
        if not hasattr(hdrs, "get"):
            hdrs = dict(hdrs)

        class _Headers:
            def __init__(self, data: dict) -> None:
                self._data = {k.lower(): v for k, v in data.items()}

            def get(self, key: str, default: Any = None) -> Any:
                return self._data.get(key.lower(), default)

        return FakeFetchResponse(
            status=status,
            headers=_Headers(hdrs),
            body=body,
            json_data=json_data,
        )

    return _factory


# ---------------------------------------------------------------------------
# 2. FakeD1 — real sqlite3 against the real migration SQL.
# ---------------------------------------------------------------------------
class FakeD1:
    """In-memory stand-in for `neocortex.db.d1.D1`, backed by a real
    `sqlite3` connection with the actual migration SQL applied. Implements
    the same `all`/`first`/`run` async surface, and the same "never bind
    None" guard `neocortex.db.d1.D1._prepare` enforces for real.
    """

    def __init__(self, conn: sqlite3.Connection | None = None) -> None:
        self._conn = conn or _new_sqlite_conn()
        # Converted repos open a SQLAlchemy session on this engine.
        self.sqlalchemy_engine = _support.engine_from_connection(self._conn)

    def _assert_no_none(self, sql: str, params: tuple[Any, ...]) -> None:
        for i, value in enumerate(params):
            assert value is not None, (
                f"FakeD1 received None at position {i} for SQL: {sql!r} — "
                "this would raise D1Error against the real D1 binding "
                "(see neocortex.db.d1 module docstring)."
            )

    async def all(self, sql: str, *params: Any) -> list[dict]:
        self._assert_no_none(sql, params)
        cur = self._conn.execute(sql, params)
        return [dict(row) for row in cur.fetchall()]

    async def first(self, sql: str, *params: Any) -> dict | None:
        self._assert_no_none(sql, params)
        cur = self._conn.execute(sql, params)
        row = cur.fetchone()
        return dict(row) if row is not None else None

    async def run(self, sql: str, *params: Any) -> dict:
        self._assert_no_none(sql, params)
        cur = self._conn.execute(sql, params)
        self._conn.commit()
        return {"changes": cur.rowcount, "last_row_id": cur.lastrowid}


def _new_sqlite_conn() -> sqlite3.Connection:
    """Fresh in-memory sqlite3 connection with the real migration SQL
    applied — shared setup for both `FakeD1` (D1-wrapper-level, used
    directly by repo tests) and `FakeRawD1Binding` (binding-level, used as
    `env.DB` so `discovery.py`/`research.py`/`routes.py`'s own `Database(env.DB)`
    calls exercise the REAL `neocortex.db.d1.D1` wrapper too)."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    for path in _MIGRATION_PATHS:
        conn.executescript(path.read_text())
    conn.commit()
    return conn


class _FakeD1Result:
    def __init__(self, cur: sqlite3.Cursor) -> None:
        self.success = True
        self.results: list[dict] = []
        self.meta = {"changes": cur.rowcount, "last_row_id": cur.lastrowid}


class _FakeD1Stmt:
    """Raw-binding-level stand-in for one `env.DB.prepare(sql)` call —
    `.bind(*params).run()/.first()`, mirroring the real D1 Worker API
    (`neocortex.db.d1`'s module docstring) and `tests/jobs/test_routes.py`'s
    `_FakeD1Stmt`."""

    def __init__(self, conn: sqlite3.Connection, sql: str) -> None:
        self._conn = conn
        self._sql = sql
        self._params: tuple[Any, ...] = ()

    def bind(self, *params: Any) -> "_FakeD1Stmt":
        self._params = params
        return self

    async def run(self) -> _FakeD1Result:
        cur = self._conn.execute(self._sql, self._params)
        self._conn.commit()
        result = _FakeD1Result(cur)
        if self._sql.strip().upper().startswith("SELECT"):
            result.results = [dict(row) for row in cur.fetchall()]
        return result

    async def first(self) -> dict | None:
        cur = self._conn.execute(self._sql, self._params)
        row = cur.fetchone()
        return dict(row) if row is not None else None


class FakeRawD1Binding:
    """Raw-binding-level stand-in for `env.DB` itself (NOT the
    `neocortex.db.d1.D1` wrapper) — just the `.prepare(sql).bind(*params)
    .run()/.first()` surface, backed by the same real sqlite3 + migration
    SQL as `FakeD1`. Use this for `env.DB` in any test that exercises
    `discovery.py`/`research.py`/`routes.py` (all of which build their own
    `Database(env.DB)` internally), so those tests also exercise the real
    `neocortex.db.d1.D1` wrapper's None-guard/`.to_py()`-unwrapping, not
    just this fake's behavior.
    """

    def __init__(self, conn: sqlite3.Connection | None = None) -> None:
        self._conn = conn or _new_sqlite_conn()
        self.sqlalchemy_engine = _support.engine_from_connection(self._conn)

    def prepare(self, sql: str) -> _FakeD1Stmt:
        return _FakeD1Stmt(self._conn, sql)


# ---------------------------------------------------------------------------
# 3. Fake sibling `neocortex.scout.*` modules (installed only if missing).
# ---------------------------------------------------------------------------
def _module_exists(dotted: str) -> bool:
    try:
        return importlib.util.find_spec(dotted) is not None
    except (ImportError, ValueError):
        return False


def _install_fake(dotted: str, module: types.ModuleType) -> None:
    if dotted in sys.modules or _module_exists(dotted):
        return
    sys.modules[dotted] = module


# --- neocortex.scout.dedupe -------------------------------------------------
if not (("neocortex.scout.dedupe" in sys.modules) or _module_exists("neocortex.scout.dedupe")):
    from neocortex.scout.normalize import normalize_address_key, normalize_domain, normalize_phone

    _dedupe = types.ModuleType("neocortex.scout.dedupe")

    def _find_duplicate_business_id(candidate: dict, existing: list) -> str:
        """Faithful fake of `find_duplicate_business_id` — same 4-tier
        matching order as `scout-legacy/apps/api/src/services/dedupe.ts`
        (provider id -> domain -> phone -> normalized name+address key),
        built on the REAL `normalize.py` (already landed on disk)."""
        candidate_ref = candidate.get("provider_record_id") or candidate.get("google_place_id") or ""
        if candidate_ref:
            for row in existing:
                if row.get("google_place_id") and row["google_place_id"] == candidate_ref:
                    return row.get("id", "")

        candidate_domain = normalize_domain(candidate.get("domain") or candidate.get("website_url") or "")
        if candidate_domain:
            for row in existing:
                if row.get("domain") and normalize_domain(row["domain"]) == candidate_domain:
                    return row.get("id", "")

        candidate_phone = normalize_phone(candidate.get("phone") or "")
        if candidate_phone:
            for row in existing:
                if row.get("phone") and normalize_phone(row["phone"]) == candidate_phone:
                    return row.get("id", "")

        candidate_key = normalize_address_key(candidate.get("name", ""), candidate.get("address", ""))
        for row in existing:
            if normalize_address_key(row.get("name", ""), row.get("address", "")) == candidate_key:
                return row.get("id", "")

        return ""

    _dedupe.find_duplicate_business_id = _find_duplicate_business_id
    _install_fake("neocortex.scout.dedupe", _dedupe)

# --- neocortex.scout.gbp_claim ----------------------------------------------
if not (("neocortex.scout.gbp_claim" in sys.modules) or _module_exists("neocortex.scout.gbp_claim")):
    _gbp = types.ModuleType("neocortex.scout.gbp_claim")

    async def _scrape_gbp_claim_status(place_id: str, maps_uri: str = "", retries: int = 2) -> dict:
        """Deterministic fake — no network. Real sibling impl scrapes
        public Maps HTML; tests only need a stable, non-429/503 result."""
        return {"status": "unknown", "snippet": "fake_scrape"}

    def _infer_claim_from_places_signals(
        *, review_count: int = 0, photo_count: int = 0, has_website: bool = False, rating: float = 0
    ) -> dict:
        if review_count >= 1 and (photo_count >= 1 or has_website) and (rating or 0) > 0:
            return {"status": "claimed", "snippet": "heuristic_reviews_photos"}
        return {}

    def _parse_gbp_claim_html(html: str) -> dict:
        return {"status": "unknown", "snippet": ""}

    def _maps_place_url(place_id: str, maps_uri: str = "") -> str:
        return maps_uri or f"https://www.google.com/maps/place/?q=place_id:{place_id}"

    class _SsrfErrorStub(Exception):
        pass

    _gbp.scrape_gbp_claim_status = _scrape_gbp_claim_status
    _gbp.infer_claim_from_places_signals = _infer_claim_from_places_signals
    _gbp.parse_gbp_claim_html = _parse_gbp_claim_html
    _gbp.maps_place_url = _maps_place_url
    _install_fake("neocortex.scout.gbp_claim", _gbp)

# --- neocortex.scout.website_fetcher ----------------------------------------
if not (
    ("neocortex.scout.website_fetcher" in sys.modules)
    or _module_exists("neocortex.scout.website_fetcher")
):
    _wf = types.ModuleType("neocortex.scout.website_fetcher")
    _wf.RESEARCH_PATHS = ["/", "/contact", "/about"]

    async def _fetch_website(website_url: str) -> dict:
        """Deterministic fake — no network. Returns a homepage with a
        contact form + booking cue so `extract_signals`'s fake below has
        something real to detect."""
        return {
            "origin": website_url,
            "ssl_enabled": website_url.startswith("https://"),
            "pages": [
                {
                    "url": website_url,
                    "path": "/",
                    "status": 200,
                    "final_url": website_url,
                    "content_type": "text/html",
                    "html": "<html><body>Contact us! <form>Book now</form></body></html>",
                    "error": "",
                }
            ],
            "robots_txt": "",
        }

    _wf.fetch_website = _fetch_website
    _install_fake("neocortex.scout.website_fetcher", _wf)

# --- neocortex.scout.website_signals -----------------------------------------
if not (
    ("neocortex.scout.website_signals" in sys.modules)
    or _module_exists("neocortex.scout.website_signals")
):
    _ws = types.ModuleType("neocortex.scout.website_signals")

    def _extract_signals(pages: list) -> dict:
        html = " ".join((p.get("html") or "") for p in pages).lower()
        return {
            "website_title": "Fake Title",
            "meta_description": "",
            "headings": [],
            "has_contact_form": "form" in html,
            "has_booking": "book" in html,
            "has_chat": "chat" in html,
            "has_online_payment": False,
            "has_analytics": False,
            "has_social_links": False,
            "has_phone_cta": False,
            "has_email_cta": False,
            "has_google_profile": False,
            "has_viewport_meta": False,
            "technology": [],
            "evidence": [],
        }

    _ws.extract_signals = _extract_signals
    _install_fake("neocortex.scout.website_signals", _ws)

# --- neocortex.scout.deterministic_scores ------------------------------------
if not (
    ("neocortex.scout.deterministic_scores" in sys.modules)
    or _module_exists("neocortex.scout.deterministic_scores")
):
    _ds = types.ModuleType("neocortex.scout.deterministic_scores")

    def _compute_deterministic_scores(signals: dict, ssl_enabled: bool) -> dict:
        return {
            "conversion_score": 0.5 if signals.get("has_contact_form") else 0.1,
            "lead_capture_score": 0.6 if signals.get("has_booking") else 0.2,
            "technical_score": 0.7 if ssl_enabled else 0.3,
            "mobile_score": 0.5,
            "seo_score": 0.5,
        }

    def _should_analyze_with_ai(scores: dict) -> bool:
        return (scores.get("lead_capture_score") or 0) >= 0.5

    _ds.compute_deterministic_scores = _compute_deterministic_scores
    _ds.should_analyze_with_ai = _should_analyze_with_ai
    _install_fake("neocortex.scout.deterministic_scores", _ds)

# --- neocortex.scout.providers / providers.google_places ---------------------
if not (
    ("neocortex.scout.providers" in sys.modules) or _module_exists("neocortex.scout.providers")
):
    _providers_pkg = types.ModuleType("neocortex.scout.providers")
    _providers_pkg.__path__ = []  # mark as a package for submodule imports
    _install_fake("neocortex.scout.providers", _providers_pkg)

if not (
    ("neocortex.scout.providers.google_places" in sys.modules)
    or _module_exists("neocortex.scout.providers.google_places")
):
    _gp = types.ModuleType("neocortex.scout.providers.google_places")

    def _map_place(place: dict, industry_fallback: str) -> dict:
        mapped = dict(place)
        mapped["industry"] = place.get("industry") or industry_fallback
        return mapped

    class _MockDiscoveryProvider:
        name = "mock_places"

        async def search_businesses(
            self, *, industry: str, geography: dict, max_results: int, on_progress=None
        ) -> list:
            country = geography.get("country", "US") if isinstance(geography, dict) else "US"
            count = max(0, min(max_results, 2))
            items = []
            for i in range(count):
                items.append(
                    {
                        "provider": "mock_places",
                        "provider_record_id": f"mock_places_{i}",
                        "name": f"Fake {industry} Co {i}",
                        "address": f"{100 + i} Main St",
                        "city": "Faketown",
                        "state": "CA",
                        "country": country,
                        "postal_code": "90210",
                        "latitude": 0,
                        "longitude": 0,
                        "phone": f"555-000-{i:04d}",
                        "website_url": f"https://fake{i}.example.com",
                        "domain": f"fake{i}.example.com",
                        "industry": industry,
                        "types": [],
                        "business_status": "OPERATIONAL",
                        "google_maps_uri": "",
                        "rating": 4.5,
                        "review_count": 10,
                        "photo_count": 5,
                        "raw_reference": f"mock_places_{i}",
                    }
                )
            return items

        async def get_business_details(self, provider_record_id: str) -> dict:
            if not provider_record_id.startswith("mock_places_"):
                return {}
            return {"provider": "mock_places", "provider_record_id": provider_record_id, "name": "Mock Business"}

    class _GooglePlacesProvider:
        name = "google_places"

        def __init__(self, api_key: str) -> None:
            self.api_key = api_key

        async def search_businesses(
            self, *, industry: str, geography: dict, max_results: int, on_progress=None
        ) -> list:
            return []

        async def get_business_details(self, provider_record_id: str) -> dict:
            return {}

    _gp.map_place = _map_place
    _gp.MockDiscoveryProvider = _MockDiscoveryProvider
    _gp.GooglePlacesProvider = _GooglePlacesProvider
    _install_fake("neocortex.scout.providers.google_places", _gp)
    if hasattr(sys.modules.get("neocortex.scout.providers"), "__dict__"):
        sys.modules["neocortex.scout.providers"].google_places = _gp

# --- neocortex.scout.enrichment.router (sibling; may not be on disk yet) -----
if not (
    ("neocortex.scout.enrichment.router" in sys.modules)
    or _module_exists("neocortex.scout.enrichment.router")
):
    _enr_router = types.ModuleType("neocortex.scout.enrichment.router")

    class _FakeEnrichmentRouter:
        def __init__(self, env: Any) -> None:
            self.env = env

        async def enrich_business(
            self, business_id: str, input: dict, on_progress=None
        ) -> list:
            return [
                {
                    "full_name": "Ada Owner",
                    "first_name": "Ada",
                    "last_name": "Owner",
                    "title": "Owner",
                    "email": "ada@example.com",
                    "email_status": "valid",
                    "phone": "555-0100",
                    "linkedin_url": "",
                    "source_provider": "fake",
                    "confidence": 0.9,
                }
            ]

    def _create_enrichment_router(env: Any) -> _FakeEnrichmentRouter:
        return _FakeEnrichmentRouter(env)

    _enr_router.EnrichmentRouter = _FakeEnrichmentRouter
    _enr_router.create_enrichment_router = _create_enrichment_router
    _install_fake("neocortex.scout.enrichment.router", _enr_router)
