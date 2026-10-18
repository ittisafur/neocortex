"""Password hashing — pure stdlib, no I/O, no `workers`/`js` imports.

Uses PBKDF2-HMAC-SHA256 (stdlib `hashlib.pbkdf2_hmac`) with a per-user random
salt. We deliberately avoid argon2-cffi/bcrypt: both require native
extensions that either don't exist for Pyodide/WASM or add import-time cost
we can't afford under the Worker's 1-second cold-start CPU budget (see
`neocortex.auth` package docstring). PBKDF2 via stdlib has zero import cost
and is "good enough" for this stage; revisit if/when Workers Python gets a
WASM-compatible argon2 build.

Storage format: ``"{salt_hex}:{hash_hex}"`` in the `users.password_hash`
column.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

_ALGORITHM = "sha256"
_ITERATIONS = 200_000
_SALT_BYTES = 16


def hash_password(password: str) -> str:
    """Hash `password` with a fresh random salt.

    Returns ``"{salt_hex}:{hash_hex}"``.
    """
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(_ALGORITHM, password.encode("utf-8"), salt, _ITERATIONS)
    return f"{salt.hex()}:{digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Verify `password` against a `stored` value produced by `hash_password`.

    Returns False (never raises) for malformed `stored` values.
    """
    try:
        salt_hex, hash_hex = stored.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except (ValueError, AttributeError):
        return False

    candidate = hashlib.pbkdf2_hmac(_ALGORITHM, password.encode("utf-8"), salt, _ITERATIONS)
    return hmac.compare_digest(candidate, expected)
