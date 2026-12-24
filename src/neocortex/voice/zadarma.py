"""Zadarma webhook + signed balance/cost API.

Port of `sales-agent/src/zadarma-webhook.ts` and `zadarma-api.ts`.
Outbound HTTP via `workers.fetch` (never httpx). Secrets via getattr only.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

from pydantic import ValidationError

from starlette.responses import Response
from workers import fetch

from neocortex.api.forms import read_form_pairs
from neocortex.api.responses import json_response
from neocortex.db.repos.inbound_texts import InboundTextsRepo
from neocortex.db.repos.runtime_settings import RuntimeSettingsRepo
from neocortex.db.session import Database
from neocortex.voice.phone import to_e164_loose
from neocortex.voice.schemas import ZadarmaBalance, ZadarmaSmsFields

_log = logging.getLogger(__name__)

ZADARMA_BASE = "https://api.zadarma.com"
CACHE_KEY = "zadarma_cost_cache"
CACHE_TTL_MS = 12 * 60 * 1000


class DuplicateZadarmaField(ValueError):
    """Raised when a webhook payload repeats a field name."""


def verify_zadarma_signature(
    secret: str, result_raw: str, header: str | None
) -> bool:
    """HMAC-SHA1 of `result_raw`; header may be raw-b64 or hex-string-b64."""
    if not secret or not header:
        return False
    raw = hmac.new(
        secret.encode("utf-8"),
        result_raw.encode("utf-8"),
        hashlib.sha1,
    ).digest()
    expected_raw = base64.b64encode(raw).decode("ascii")
    expected_hex = base64.b64encode(raw.hex().encode("ascii")).decode("ascii")
    return hmac.compare_digest(header, expected_raw) or hmac.compare_digest(
        header, expected_hex
    )


def _as_record(value: Any) -> dict[str, Any]:
    if value and isinstance(value, dict):
        return value
    if isinstance(value, list) and value and isinstance(value[0], dict):
        return value[0]
    return {}


def _parse_result(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            return _as_record(json.loads(value))
        except (json.JSONDecodeError, TypeError):
            return {}
    return _as_record(value)


def _first_string(*values: Any) -> str:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _signed_text(value: Any) -> str:
    """SMS number or text from the signed result. Numbers become strings."""
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value:
            return ""
        if value.is_integer():
            return str(int(value))
        return str(value)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return ""


def _sms_event(nested: dict[str, Any], fields: dict[str, Any]) -> str:
    """Signed `event` wins. Unsigned top-level `event` only when result has none."""
    signed = nested.get("event")
    if isinstance(signed, str) and signed.strip():
        return signed.strip().upper()
    if signed not in (None, ""):
        return ""
    return _first_string(fields.get("event")).upper()


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for key, value in pairs:
        name = str(key)
        if name in fields:
            raise DuplicateZadarmaField(name)
        fields[name] = value
    return fields


def _sms_fields(data: dict[str, Any]) -> dict[str, Any]:
    """Coerce known SMS keys through `ZadarmaSmsFields` and keep the rest."""
    try:
        parsed = ZadarmaSmsFields.model_validate(data)
    except ValidationError:
        return data
    merged = dict(data)
    for key in ("event", "caller_id", "caller_did", "destination", "text", "message"):
        original = data.get(key)
        if key not in data or isinstance(original, str):
            merged[key] = getattr(parsed, key)
    if parsed.result is not None:
        merged["result"] = parsed.result
    return merged


def _header(request: Any, name: str) -> str | None:
    headers = getattr(request, "headers", None)
    if headers is None:
        return None
    getter = getattr(headers, "get", None)
    if not callable(getter):
        return None
    return getter(name) or getter(name.lower()) or getter(name.title())


def _zd_echo(request: Any) -> str | None:
    """Return the `zd_echo` query value when present (including empty)."""
    from urllib.parse import parse_qs, urlparse

    url = getattr(request, "url", None)
    search = getattr(url, "searchParams", None) if url is not None else None
    if search is not None and hasattr(search, "has"):
        if search.has("zd_echo"):
            return search.get("zd_echo") or ""
        return None

    raw = url if isinstance(url, str) else getattr(url, "href", None) or str(url or "")
    if "?" not in raw:
        return None
    parsed = urlparse(raw if "://" in raw else f"https://x.invalid{raw}")
    qs = parse_qs(parsed.query, keep_blank_values=True)
    if "zd_echo" not in qs:
        return None
    vals = qs.get("zd_echo", [""])
    return vals[0] if vals else ""


async def _request_text(request: Any) -> str:
    body = getattr(request, "body", None)
    if callable(body):
        raw = await body()
        if isinstance(raw, (bytes, bytearray)):
            return bytes(raw).decode("utf-8", "replace").removeprefix("\ufeff")
        return str(raw or "")
    text = getattr(request, "text", None)
    if callable(text):
        return str(await text() or "")
    return ""


async def read_zadarma_payload(
    request: Any,
) -> tuple[dict[str, Any], str]:
    """Return `(fields, result_raw)` from JSON or form body."""
    content_type = (_header(request, "content-type") or "").lower()
    if "json" in content_type:
        body = json.loads(
            await _request_text(request), object_pairs_hook=_unique_fields
        )
        if not isinstance(body, dict):
            body = {}
        body = _sms_fields(body)
        result = body.get("result")
        if isinstance(result, str):
            result_raw = result
        elif result is not None:
            result_raw = json.dumps(result)
        else:
            result_raw = ""
        return body, result_raw

    pairs = await read_form_pairs(request)
    fields = _unique_fields(pairs)
    result_raw = str(fields.get("result") or "")
    return _sms_fields(fields), result_raw


def extract_sms(
    fields: dict[str, Any],
) -> dict[str, str] | None:
    nested = _parse_result(fields.get("result"))
    event = _sms_event(nested, fields)
    from_n = _signed_text(nested.get("caller_id"))
    to_n = _signed_text(nested.get("caller_did")) or _signed_text(
        nested.get("destination")
    )
    body = _signed_text(nested.get("text")) or _signed_text(nested.get("message"))
    if not from_n or not to_n or not body:
        return None
    return {"event": event, "from": from_n, "to": to_n, "body": body}


async def handle_zadarma_webhook(request: Any, env: Any) -> Response:
    """Zadarma SMS webhook — echo challenge, verify signature, store inbound."""
    echo = _zd_echo(request)
    if echo is not None:
        return Response(
            content=echo,
            media_type="text/plain; charset=utf-8",
        )

    method = (getattr(request, "method", None) or "GET").upper()
    if method != "POST":
        return json_response({"detail": "method not allowed"}, status=405)

    secret = getattr(env, "ZADARMA_API_SECRET", "") or ""
    try:
        fields, result_raw = await read_zadarma_payload(request)
    except (DuplicateZadarmaField, json.JSONDecodeError):
        return json_response({"detail": "unauthorized"}, status=401)
    signature = _header(request, "Signature")
    if not verify_zadarma_signature(secret, result_raw, signature):
        return json_response({"detail": "unauthorized"}, status=401)

    nested = _parse_result(fields.get("result"))
    event = _sms_event(nested, fields)
    if event and event != "SMS":
        return json_response({"ok": True, "ignored": event})

    sms = extract_sms(fields)
    if not sms or (sms["event"] and sms["event"] != "SMS"):
        return json_response({"ok": True, "ignored": event or "empty"})

    from_parsed = to_e164_loose(sms["from"])
    to_parsed = to_e164_loose(sms["to"])
    if not from_parsed.get("ok") or not to_parsed.get("ok"):
        return json_response({"detail": "invalid phone"}, status=400)

    db_binding = getattr(env, "DB", None)
    if db_binding is None:
        return json_response({"detail": "DB binding missing"}, status=503)

    saved = await InboundTextsRepo(Database(db_binding)).create(
        from_number=from_parsed["phone"],
        to_number=to_parsed["phone"],
        body=sms["body"],
        provider="zadarma",
    )
    return json_response(
        {"ok": True, "inserted": saved["inserted"], "id": saved["id"]}
    )


def _money_of(value: Any) -> float | None:
    if isinstance(value, (int, float)) and value == value:  # not NaN
        return round(float(value) * 10000) / 10000
    if isinstance(value, str) and value.strip():
        try:
            n = float(value)
        except ValueError:
            return None
        if n == n:
            return round(n * 10000) / 10000
    return None


def _zadarma_stamp(iso: str) -> str:
    return iso[:19].replace("T", " ")


def _query_string(params: dict[str, str]) -> str:
    return "&".join(
        f"{quote(k, safe='')}={quote(params[k], safe='').replace('%20', '+')}"
        for k in sorted(params.keys())
    )


async def _zadarma_get(
    env: Any, method: str, params: dict[str, str] | None = None
) -> dict[str, Any] | None:
    key = getattr(env, "ZADARMA_API_KEY", "") or ""
    secret = getattr(env, "ZADARMA_API_SECRET", "") or ""
    if not key or not secret:
        return None
    params = params or {}
    qs = _query_string(params)
    sign_string = method + qs + hashlib.md5(qs.encode("utf-8")).hexdigest()
    hmac_hex = hmac.new(
        secret.encode("utf-8"),
        sign_string.encode("utf-8"),
        hashlib.sha1,
    ).hexdigest()
    signature = base64.b64encode(hmac_hex.encode("ascii")).decode("ascii")
    auth = base64.b64encode(f"{key}:{signature}".encode("utf-8")).decode("ascii")
    url = f"{ZADARMA_BASE}{method}?{qs}" if qs else f"{ZADARMA_BASE}{method}"
    res = await fetch(url, method="GET", headers={"Authorization": f"Basic {auth}"})
    if not (200 <= int(res.status) < 300):
        raise RuntimeError(f"zadarma {method} {res.status}")
    body = await res.json()
    return _as_record(body)


def _parse_balance(body: dict[str, Any] | None) -> dict[str, Any]:
    if not body:
        return {"balance": None, "currency": "USD"}
    parsed = ZadarmaBalance.model_validate(body)
    currency = parsed.currency
    return {
        "balance": _money_of(parsed.balance),
        "currency": currency if isinstance(currency, str) and currency else "USD",
    }


def _parse_spent(body: dict[str, Any] | None) -> float | None:
    if not body:
        return None
    direct = (
        _money_of(body.get("spent"))
        or _money_of(body.get("cost"))
        or _money_of(body.get("total"))
        or _money_of(body.get("billcost"))
    )
    if direct is not None:
        return direct
    info = _as_record(body.get("info"))
    from_info = (
        _money_of(info.get("spent"))
        or _money_of(info.get("cost"))
        or _money_of(info.get("total"))
    )
    if from_info is not None:
        return from_info
    stats = body.get("stats") if isinstance(body.get("stats"), list) else []
    if not stats:
        return None
    total = 0.0
    found = False
    for row in stats:
        rec = _as_record(row)
        n = _money_of(rec.get("billcost")) or _money_of(rec.get("cost"))
        if n is None:
            continue
        total += n
        found = True
    return round(total * 10000) / 10000 if found else None


def _read_cache(raw: str) -> dict[str, Any] | None:
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(parsed, dict) or not parsed.get("fetched_at"):
        return None
    return parsed


def _cache_fresh(row: dict[str, Any], range_key: str) -> bool:
    if row.get("range_key") != range_key:
        return False
    try:
        fetched = datetime.fromisoformat(
            str(row["fetched_at"]).replace("Z", "+00:00")
        )
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        age_ms = (datetime.now(timezone.utc) - fetched).total_seconds() * 1000
    except (TypeError, ValueError, OverflowError):
        return False
    return 0 <= age_ms < CACHE_TTL_MS


async def get_cached_zadarma_cost(
    env: Any,
    range_: dict[str, str],
) -> dict[str, Any]:
    """Fetch (or return cached) billed + balance snapshot for a shift range.

    `range_` keys: `key` (e.g. ``7d``), `from`, `to` (ISO timestamps).
    """
    empty = {"billed_usd": None, "balance_usd": None, "currency": "USD"}
    db_binding = getattr(env, "DB", None)
    cached: dict[str, Any] | None = None
    if db_binding is not None:
        raw = await RuntimeSettingsRepo(Database(db_binding)).get(CACHE_KEY)
        cached = _read_cache(raw)
        if cached and _cache_fresh(cached, range_["key"]):
            return {
                "billed_usd": cached.get("billed_usd"),
                "balance_usd": cached.get("balance_usd"),
                "currency": cached.get("currency") or "USD",
            }

    api_key = getattr(env, "ZADARMA_API_KEY", "") or ""
    api_secret = getattr(env, "ZADARMA_API_SECRET", "") or ""
    if not api_key or not api_secret:
        if cached:
            return {
                "billed_usd": cached.get("billed_usd"),
                "balance_usd": cached.get("balance_usd"),
                "currency": cached.get("currency") or "USD",
            }
        return empty

    try:
        balance_body = await _zadarma_get(env, "/v1/info/balance/")
        stats_body = await _zadarma_get(
            env,
            "/v1/statistics/",
            {
                "start": _zadarma_stamp(range_["from"]),
                "end": _zadarma_stamp(range_["to"]),
                "cost_only": "1",
            },
        )
        balance = _parse_balance(balance_body)
        next_row = {
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "range_key": range_["key"],
            "billed_usd": _parse_spent(stats_body),
            "balance_usd": balance["balance"],
            "currency": balance["currency"],
        }
        if db_binding is not None:
            await RuntimeSettingsRepo(Database(db_binding)).set(
                CACHE_KEY, json.dumps(next_row)
            )
        return {
            "billed_usd": next_row["billed_usd"],
            "balance_usd": next_row["balance_usd"],
            "currency": next_row["currency"],
        }
    except Exception:
        _log.warning("zadarma cost fetch failed", exc_info=True)
        if cached:
            return {
                "billed_usd": cached.get("billed_usd"),
                "balance_usd": cached.get("balance_usd"),
                "currency": cached.get("currency") or "USD",
            }
        return empty
