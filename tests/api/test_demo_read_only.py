"""Demo sessions: deny writes by default, allowlisted routes stay open."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import pytest

from neocortex.api.app import app
from neocortex.api.deps import DEMO_WRITE_ALLOWLIST, require_operator
from neocortex.auth.password import hash_password
from neocortex.auth.roles import DEMO_CAMPAIGN_DAILY_LIMIT
from neocortex.auth.sessions import new_expiry
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaign_leads import CampaignLeadsRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo
from neocortex.db.session import Database
from support import call

_ROOT = Path(__file__).resolve().parents[2]
_SUPPORT_PATH = _ROOT / "tests" / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location(
    "neocortex_test_db_support_api_demo", _SUPPORT_PATH
)
_support = importlib.util.module_from_spec(_support_spec)
assert _support_spec.loader is not None
_support_spec.loader.exec_module(_support)

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_PARAM_RE = re.compile(r"\{[^{}]+\}")
_SKIP_PATHS = frozenset({"/{full_path:path}", "/internal/{full_path:path}"})

# Task allowlist, independent of the implementation constant so a silent
# widening of DEMO_WRITE_ALLOWLIST still fails this suite.
_TASK_ALLOWLIST = frozenset(
    {
        ("POST", "/api/campaigns"),
        ("POST", "/api/campaigns/{}/discover"),
        ("POST", "/api/campaigns/{}/research"),
        ("POST", "/api/businesses/{}/research"),
        ("POST", "/api/businesses/{}/analyze"),
        ("POST", "/api/businesses/{}/dossier"),
        ("POST", "/api/businesses/{}/brief"),
        ("POST", "/api/knowledge/search"),
        ("POST", "/api/auth/login"),
        ("POST", "/api/auth/logout"),
    }
)

_REQUIRED_DENIED = (
    ("POST", "/api/call"),
    ("POST", "/api/call-tasks/{}/dial"),
    ("POST", "/internal/redial"),
    ("POST", "/api/call/drop"),
    ("POST", "/api/call-tasks"),
    ("PATCH", "/api/call-tasks/{}"),
    ("POST", "/api/call-tasks/{}/cancel"),
    ("POST", "/api/notify"),
    ("POST", "/api/auth/users"),
    ("DELETE", "/api/auth/users/{}"),
    ("POST", "/api/businesses/{}/handoff"),
    ("POST", "/api/settings"),
    ("POST", "/api/profiles"),
    ("PATCH", "/api/profiles/{}"),
    ("DELETE", "/api/profiles/{}"),
    ("POST", "/api/profiles/{}/documents"),
    ("PATCH", "/api/documents/{}"),
    ("DELETE", "/api/documents/{}"),
    ("POST", "/api/icps/generate"),
    ("POST", "/api/icps/{}/status"),
    ("POST", "/api/campaigns/from-icp"),
    ("GET", "/api/shift"),
    ("GET", "/api/texts"),
    ("POST", "/api/jobs/spike"),
    ("POST", "/api/businesses/{}/enrich"),
    ("POST", "/api/sandbox/token"),
    ("POST", "/api/spike/workflow"),
)


class FakeRawD1:
    def __init__(self) -> None:
        engine = _support.make_engine()
        self._inner = _support.make_binding(engine)
        self.sqlalchemy_engine = engine
        self._conn = self._inner._conn

    def prepare(self, sql: str) -> Any:
        return self._inner.prepare(sql)


class FakeRequest:
    def __init__(
        self,
        *,
        headers: dict | None = None,
        body: Any = None,
        url: str = "",
    ) -> None:
        self.headers = headers or {}
        self._body = body
        self.url = url


class FakeEnv:
    def __init__(self) -> None:
        self.DB = FakeRawD1()
        self.AGENT_API_TOKEN = "test-agent-token"
        self.SCOUT_API_TOKEN = "test-scout-token"
        self.ENVIRONMENT = "test"


def _normalize(path: str) -> str:
    return _PARAM_RE.sub("{}", path)


def _concrete(path: str) -> str:
    return _PARAM_RE.sub("demo-test-id", path)


def _iter_routes(routes=None):
    """Yield leaf routes, including nested `include_router` mounts."""
    stack = list(app.routes if routes is None else routes)
    while stack:
        item = stack.pop(0)
        orig = getattr(item, "original_router", None)
        nested = getattr(item, "routes", None)
        if orig is not None and getattr(orig, "routes", None) is not None:
            stack[0:0] = list(orig.routes)
            continue
        if nested and getattr(item, "path", None) is None:
            stack[0:0] = list(nested)
            continue
        yield item


def _write_routes() -> list[tuple[str, str, Any]]:
    found: list[tuple[str, str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for route in _iter_routes():
        path = getattr(route, "path", "") or ""
        if path in _SKIP_PATHS:
            continue
        methods = getattr(route, "methods", None) or set()
        for method in methods:
            method = str(method).upper()
            if method in _SAFE_METHODS:
                continue
            key = (method, path)
            if key in seen:
                continue
            seen.add(key)
            found.append((method, path, route))
    return found


def _route_auth(route: Any) -> Any:
    return getattr(type(route), "auth_dependency", None)


def _json(resp) -> Any:
    if not resp.body:
        return None
    try:
        return json.loads(resp.body)
    except json.JSONDecodeError:
        return resp.body


def _error_code(resp) -> str:
    body = _json(resp)
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, str):
            return err
        detail = body.get("detail")
        if isinstance(detail, str):
            return detail
    return ""


async def _session(
    env: FakeEnv,
    *,
    user_id: str,
    role: str,
    token: str,
    expires_at: str = "",
) -> str:
    db = Database(env.DB)
    await UsersRepo(db).create(
        id=user_id,
        email=f"{user_id}@example.com",
        password_hash=await hash_password("x"),
        role=role,
        expires_at=expires_at,
    )
    await SessionsRepo(db).create(user_id=user_id, token=token, expires_at=new_expiry())
    return token


def _cookie(token: str) -> dict[str, str]:
    return {"cookie": f"session={token}"}


def test_implementation_allowlist_matches_task():
    assert DEMO_WRITE_ALLOWLIST == _TASK_ALLOWLIST


def test_live_route_table_includes_required_writes():
    writes = _write_routes()
    normalized = {(method, _normalize(path)) for method, path, _ in writes}
    assert writes, "live route table produced no write routes"
    for method, template in _REQUIRED_DENIED:
        if method in _SAFE_METHODS:
            continue
        assert (method, template) in normalized, (
            f"missing live write route {method} {template}"
        )

    gets = {
        getattr(route, "path", "")
        for route in _iter_routes()
        if "GET" in (getattr(route, "methods", None) or set())
    }
    assert "/api/shift" in gets
    assert "/api/texts" in gets


@pytest.mark.asyncio
async def test_every_live_write_route_is_denied_for_demo_unless_allowlisted():
    env = FakeEnv()
    writes = _write_routes()
    assert writes, "live route table produced no write routes"

    denied_operator = 0
    for index, (method, path, route) in enumerate(writes):
        token = await _session(
            env, user_id=f"demo{index}", role="demo", token=f"demo-sess-{index}"
        )
        headers = _cookie(token)
        concrete = _concrete(path)
        resp = await call(
            FakeRequest(headers=headers, body={}),
            env,
            concrete,
            method,
        )
        key = (method, _normalize(path))
        auth = _route_auth(route)
        if key in _TASK_ALLOWLIST:
            assert _error_code(resp) != "demo_read_only", (
                f"allowlisted {method} {path} returned demo_read_only"
            )
            continue
        if auth is require_operator:
            assert resp.status == 403, f"{method} {path} status {resp.status} body {resp.body}"
            assert _json(resp) == {"error": "demo_read_only"}
            denied_operator += 1
            continue
        # Admin, machine, agent, webhook, and seed writes keep their own gate.
        # A demo cookie must not succeed.
        assert resp.status >= 400, f"{method} {path} succeeded for demo: {resp.status} {resp.body}"
        assert _error_code(resp) != "demo_read_only" or resp.status == 403

    assert denied_operator >= 10


@pytest.mark.asyncio
async def test_required_named_writes_are_demo_read_only():
    env = FakeEnv()
    token = await _session(env, user_id="demo1", role="demo", token="demo-sess")
    headers = _cookie(token)
    paths = {
        ("POST", "/api/call"): "/api/call",
        ("POST", "/api/call-tasks/demo-test-id/dial"): "/api/call-tasks/demo-test-id/dial",
        ("POST", "/api/call/drop"): "/api/call/drop",
        ("PATCH", "/api/call-tasks/demo-test-id"): "/api/call-tasks/demo-test-id",
        ("POST", "/api/call-tasks/demo-test-id/cancel"): "/api/call-tasks/demo-test-id/cancel",
        ("POST", "/api/businesses/demo-test-id/handoff"): "/api/businesses/demo-test-id/handoff",
        ("POST", "/api/settings"): "/api/settings",
        ("POST", "/api/profiles"): "/api/profiles",
        ("PATCH", "/api/profiles/demo-test-id"): "/api/profiles/demo-test-id",
        ("DELETE", "/api/profiles/demo-test-id"): "/api/profiles/demo-test-id",
        ("POST", "/api/profiles/demo-test-id/documents"): "/api/profiles/demo-test-id/documents",
        ("PATCH", "/api/documents/demo-test-id"): "/api/documents/demo-test-id",
        ("DELETE", "/api/documents/demo-test-id"): "/api/documents/demo-test-id",
        ("POST", "/api/icps/generate"): "/api/icps/generate",
        ("POST", "/api/icps/demo-test-id/status"): "/api/icps/demo-test-id/status",
        ("POST", "/api/campaigns/from-icp"): "/api/campaigns/from-icp",
        ("POST", "/api/jobs/spike"): "/api/jobs/spike",
        ("POST", "/api/businesses/demo-test-id/enrich"): "/api/businesses/demo-test-id/enrich",
        ("POST", "/api/sandbox/token"): "/api/sandbox/token",
    }
    for (method, _), path in paths.items():
        resp = await call(FakeRequest(headers=headers, body={}), env, path, method)
        assert resp.status == 403, f"{method} {path}: {resp.status} {resp.body}"
        assert _json(resp) == {"error": "demo_read_only"}

    machine = await call(
        FakeRequest(headers=headers, body={}),
        env,
        "/api/call-tasks",
        "POST",
    )
    assert machine.status == 401

    redial = await call(
        FakeRequest(headers=headers, body={}),
        env,
        "/internal/redial",
        "POST",
    )
    assert redial.status == 401


@pytest.mark.asyncio
async def test_demo_can_read_and_use_allowlisted_writes():
    env = FakeEnv()
    token = await _session(env, user_id="demo1", role="demo", token="demo-sess")
    headers = _cookie(token)

    listed = await call(FakeRequest(headers=headers), env, "/api/campaigns", "GET")
    assert listed.status == 200

    shift = await call(FakeRequest(headers=headers), env, "/api/shift", "GET")
    assert shift.status == 200
    texts = await call(FakeRequest(headers=headers), env, "/api/texts", "GET")
    assert texts.status == 200

    created = await call(
        FakeRequest(
            headers=headers,
            body={
                "name": "Demo campaign",
                "industry": "plumbing",
                "geography": {"country": "US", "states": ["TX"]},
            },
        ),
        env,
        "/api/campaigns",
        "POST",
    )
    assert created.status == 201, created.body
    campaign_id = json.loads(created.body)["campaign"]["id"]

    discover = await call(
        FakeRequest(headers=headers, body={}),
        env,
        f"/api/campaigns/{campaign_id}/discover",
        "POST",
    )
    assert _error_code(discover) != "demo_read_only"
    assert discover.status != 403

    research = await call(
        FakeRequest(headers=headers, body={}),
        env,
        f"/api/campaigns/{campaign_id}/research",
        "POST",
    )
    assert _error_code(research) != "demo_read_only"

    search = await call(
        FakeRequest(
            headers=headers,
            body={"profile_id": "missing", "question": "hours?"},
        ),
        env,
        "/api/knowledge/search",
        "POST",
    )
    assert _error_code(search) != "demo_read_only"

    logout = await call(FakeRequest(headers=headers), env, "/api/auth/logout", "POST")
    assert logout.status == 200
    assert _error_code(logout) != "demo_read_only"


@pytest.mark.asyncio
async def test_demo_campaign_daily_limit_still_applies():
    env = FakeEnv()
    token = await _session(env, user_id="demo1", role="demo", token="demo-sess")
    campaigns = CampaignsRepo(Database(env.DB))
    for i in range(DEMO_CAMPAIGN_DAILY_LIMIT):
        await campaigns.create(
            name=f"Existing {i}",
            industry="plumbing",
            geography={"country": "US"},
            filters={},
            created_by_user_id="demo1",
        )
    resp = await call(
        FakeRequest(
            headers=_cookie(token),
            body={
                "name": "One too many",
                "industry": "plumbing",
                "geography": {"country": "US"},
            },
        ),
        env,
        "/api/campaigns",
        "POST",
    )
    assert resp.status == 429
    assert json.loads(resp.body)["error"] == "demo_campaign_limit"


@pytest.mark.asyncio
async def test_allowlisted_business_writes_keep_owner_check():
    env = FakeEnv()
    owner = await _session(env, user_id="owner1", role="operator", token="owner-sess")
    demo = await _session(env, user_id="demo1", role="demo", token="demo-sess")
    db = Database(env.DB)
    campaign = await CampaignsRepo(db).create(
        name="Owner camp",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        created_by_user_id="owner1",
    )
    business = await BusinessesRepo(db).create(
        name="Owner biz", website_url="https://owner.example"
    )
    await CampaignLeadsRepo(db).attach(
        campaign_id=campaign["id"], business_id=business["id"]
    )

    for suffix in ("research", "analyze", "dossier"):
        resp = await call(
            FakeRequest(headers=_cookie(demo), body={}),
            env,
            f"/api/businesses/{business['id']}/{suffix}",
            "POST",
        )
        assert resp.status == 404, f"{suffix}: {resp.status} {resp.body}"
        assert json.loads(resp.body) == {"ok": False, "error": "not found"}

    own = await call(
        FakeRequest(headers=_cookie(owner), body={}),
        env,
        f"/api/businesses/{business['id']}/research",
        "POST",
    )
    assert own.status != 404
    assert _error_code(own) != "demo_read_only"


@pytest.mark.asyncio
async def test_signed_out_write_stays_401_before_demo_403():
    env = FakeEnv()
    resp = await call(FakeRequest(body={}), env, "/api/settings", "POST")
    assert resp.status == 401
    assert json.loads(resp.body) == {"error": "unauthorized"}

    scout = await call(FakeRequest(body={}), env, "/api/profiles", "POST")
    assert scout.status == 401


@pytest.mark.asyncio
async def test_expired_demo_stays_demo_expired():
    env = FakeEnv()
    token = await _session(
        env,
        user_id="demo1",
        role="demo",
        token="demo-sess",
        expires_at="2020-01-01T00:00:00+00:00",
    )
    resp = await call(
        FakeRequest(headers=_cookie(token), body={}),
        env,
        "/api/settings",
        "POST",
    )
    assert resp.status == 403
    assert json.loads(resp.body) == {"error": "demo_expired"}


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["operator", "admin", "superadmin"])
async def test_non_demo_roles_are_not_demo_read_only(role: str):
    env = FakeEnv()
    token = await _session(env, user_id=f"{role}1", role=role, token=f"{role}-sess")
    resp = await call(
        FakeRequest(headers=_cookie(token), body={}),
        env,
        "/api/settings",
        "POST",
    )
    assert _error_code(resp) != "demo_read_only"
    assert resp.status != 403 or _error_code(resp) != "demo_read_only"


@pytest.mark.asyncio
async def test_machine_token_writes_are_unchanged():
    env = FakeEnv()
    resp = await call(
        FakeRequest(
            headers={"authorization": f"Bearer {env.AGENT_API_TOKEN}"},
            body={},
        ),
        env,
        "/api/settings",
        "POST",
    )
    assert _error_code(resp) != "demo_read_only"
    assert resp.status != 401


@pytest.mark.asyncio
async def test_demo_write_denied_before_body_parse():
    env = FakeEnv()
    token = await _session(env, user_id="demo1", role="demo", token="demo-sess")
    resp = await call(
        FakeRequest(headers=_cookie(token), body="{not-json"),
        env,
        "/api/settings",
        "POST",
    )
    assert resp.status == 403
    assert json.loads(resp.body) == {"error": "demo_read_only"}


@pytest.mark.asyncio
async def test_path_and_method_tricks_do_not_bypass_demo_deny():
    env = FakeEnv()
    token = await _session(env, user_id="demo1", role="demo", token="demo-sess")
    headers = _cookie(token)

    for path in (
        "/api/settings/",
        "/API/settings",
        "/api/Settings",
        "/api/campaigns/demo-test-id/../settings",
        "/api/campaigns/%2e%2e/settings",
    ):
        resp = await call(FakeRequest(headers=headers, body={}), env, path, "POST")
        assert resp.status in (403, 404), f"{path}: {resp.status} {resp.body}"
        if resp.status == 403:
            assert json.loads(resp.body) == {"error": "demo_read_only"}
        else:
            assert _error_code(resp) != ""

    # Allowlisted template must not open a different method.
    put_campaigns = await call(
        FakeRequest(headers=headers, body={}),
        env,
        "/api/campaigns",
        "PUT",
    )
    assert put_campaigns.status in (403, 404)
    if put_campaigns.status == 403:
        assert json.loads(put_campaigns.body) == {"error": "demo_read_only"}

    get_settings = await call(
        FakeRequest(headers=headers),
        env,
        "/api/settings",
        "GET",
    )
    assert get_settings.status == 200
