#!/usr/bin/env python3
"""Create or reset the demo desk user in remote D1 from .dev.vars.

Reads DEMO_EMAIL / DEMO_PASSWORD / DEMO_NAME from `.dev.vars` (or env).
Requires `wrangler` auth (CLOUDFLARE_API_TOKEN) and remote D1 `neocortex-db`.

Usage:
  PYTHONPATH=src uv run python scripts/create_demo_user.py
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

from neocortex.auth.password import hash_password
from neocortex.auth.roles import demo_expires_at_iso, normalize_email


def _load_dev_vars(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        out[key.strip()] = val.strip()
    return out


def q(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    vars_ = _load_dev_vars(root / ".dev.vars")
    # Same normalization as the auth code (`neocortex.auth.roles.normalize_email`):
    # stored emails are trimmed + lowercased, so the delete/insert/verify
    # below match the row login will look up.
    email = normalize_email(vars_.get("DEMO_EMAIL") or "demo@example.com")
    password = vars_.get("DEMO_PASSWORD")
    name = vars_.get("DEMO_NAME") or "Demo User"
    if not password:
        raise SystemExit("DEMO_PASSWORD missing in .dev.vars")

    now = datetime.now(timezone.utc).isoformat()
    expires = demo_expires_at_iso(now)
    user_id = uuid.uuid4().hex
    pw_hash = asyncio.run(hash_password(password))

    subprocess.run(
        [
            "npx",
            "wrangler",
            "d1",
            "execute",
            "neocortex-db",
            "--remote",
            "--command",
            f"DELETE FROM users WHERE email = {q(email)};",
        ],
        cwd=root,
        check=True,
    )
    sql = (
        "INSERT INTO users (id, email, name, password_hash, role, created_at, updated_at, expires_at) "
        f"VALUES ({q(user_id)}, {q(email)}, {q(name)}, {q(pw_hash)}, "
        f"{q('demo')}, {q(now)}, {q(now)}, {q(expires)});"
    )
    subprocess.run(
        [
            "npx",
            "wrangler",
            "d1",
            "execute",
            "neocortex-db",
            "--remote",
            "--command",
            sql,
        ],
        cwd=root,
        check=True,
    )
    verify = subprocess.run(
        [
            "npx",
            "wrangler",
            "d1",
            "execute",
            "neocortex-db",
            "--remote",
            "--json",
            "--command",
            f"SELECT id, email, role, expires_at FROM users WHERE email = {q(email)};",
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    print(verify.stdout)
    print(f"ok: {email} (password from .dev.vars DEMO_PASSWORD)")


if __name__ == "__main__":
    main()
