"""Hand-rolled LiveKit AccessToken (JWT HS256) — no livekit-server-sdk.

Pyodide Workers cannot run `livekit-server-sdk` / PyJWT reliably here, so
tokens are built with stdlib `hmac` / `hashlib` / `base64` / `json`.

Claim shape matches LiveKit docs (camelCase video grants):
https://docs.livekit.io/frontends/authentication/tokens/

  iss = API key, sub = identity, video = { roomJoin, room, canPublish, ... }
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_json(obj: dict[str, Any]) -> str:
    raw = json.dumps(obj, separators=(",", ":"), sort_keys=False).encode("utf-8")
    return _b64url(raw)


def sign_hs256(api_secret: str, header: dict[str, Any], payload: dict[str, Any]) -> str:
    """Sign `header.payload` with HS256; return compact JWT string."""
    signing_input = f"{_b64url_json(header)}.{_b64url_json(payload)}".encode("ascii")
    sig = hmac.new(api_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{signing_input.decode('ascii')}.{_b64url(sig)}"


def access_token(
    api_key: str,
    api_secret: str,
    *,
    identity: str = "",
    name: str = "",
    ttl_seconds: int = 3600,
    video: dict[str, Any] | None = None,
    metadata: str = "",
) -> str:
    """Build a LiveKit AccessToken JWT.

    For room join tokens, pass `identity` and `video` with at least
    `roomJoin: True` and `room: <name>`. For RoomService / AgentDispatch
    admin calls, pass roomCreate / roomList / roomAdmin grants (identity
    optional).
    """
    now = int(time.time())
    payload: dict[str, Any] = {
        "iss": api_key,
        "nbf": now,
        "exp": now + max(1, int(ttl_seconds)),
    }
    if identity:
        payload["sub"] = identity
    if name:
        payload["name"] = name
    if metadata:
        payload["metadata"] = metadata
    if video:
        # Drop None / False-only optional noise; keep explicit False for
        # canPublish/canSubscribe when callers set them.
        cleaned = {k: v for k, v in video.items() if v is not None}
        payload["video"] = cleaned

    header = {"alg": "HS256", "typ": "JWT"}
    return sign_hs256(api_secret, header, payload)


def room_join_token(
    api_key: str,
    api_secret: str,
    *,
    identity: str,
    room: str,
    name: str = "",
    can_publish: bool = True,
    can_subscribe: bool = True,
    ttl_seconds: int = 3600,
) -> str:
    """Participant token with roomJoin + publish/subscribe grants."""
    if not identity or not room:
        raise ValueError("identity and room must be set when joining a room")
    return access_token(
        api_key,
        api_secret,
        identity=identity,
        name=name,
        ttl_seconds=ttl_seconds,
        video={
            "roomJoin": True,
            "room": room,
            "canPublish": can_publish,
            "canSubscribe": can_subscribe,
        },
    )


def room_admin_token(
    api_key: str,
    api_secret: str,
    *,
    room: str = "",
    ttl_seconds: int = 120,
    identity: str = "neocortex-api",
) -> str:
    """Server API token: roomCreate + roomList + roomAdmin (+ room when set)."""
    video: dict[str, Any] = {
        "roomCreate": True,
        "roomList": True,
        "roomAdmin": True,
    }
    if room:
        video["room"] = room
    return access_token(
        api_key,
        api_secret,
        identity=identity,
        ttl_seconds=ttl_seconds,
        video=video,
    )
