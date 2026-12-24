"""Password hashing — PBKDF2-HMAC-SHA256, async for the Worker runtime.

On the latest Cloudflare compatibility date (Python 3.14) `hashlib.pbkdf2_hmac`
is missing, so login cannot use the stdlib KDF. WebCrypto
(`js.crypto.subtle`, PBKDF2 / SHA-256, 256 bits) returns byte-identical
output, but production Workers may reject more than 100000 iterations while
this code uses 200000; the local runtime accepts the higher count. When
WebCrypto is unavailable or raises, an exact pure-Python PBKDF2-HMAC-SHA256
runs instead. `js` / `pyodide` are imported only inside functions so this
module stays importable under plain CPython.

We still avoid argon2-cffi/bcrypt: both need native extensions that either
do not exist for Pyodide/WASM or add import-time cost we cannot afford.

Storage format: ``"{salt_hex}:{hash_hex}"`` in the `users.password_hash`
column. Salt size, iteration count, and format are unchanged so existing
hashes keep verifying and a rollback can still read hashes written here.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Any

_ALGORITHM = "sha256"
_ITERATIONS = 200_000
_SALT_BYTES = 16
_DKLEN = 32
_SHA256_BLOCK = 64
_SHA256_DIGEST = 32
# Well-formed dummy used when login cannot find the email. Built at import
# without hashing so unknown emails still pay the same PBKDF2 cost.
DUMMY_PASSWORD_HASH = f"{'00' * _SALT_BYTES}:{'00' * _DKLEN}"


def _js_to_bytes(value: Any) -> bytes:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    to_py = getattr(value, "to_py", None)
    if callable(to_py):
        converted = to_py()
        if converted is not value:
            return _js_to_bytes(converted)
    to_bytes = getattr(value, "to_bytes", None)
    if callable(to_bytes):
        return bytes(to_bytes())
    try:
        return bytes(value)
    except Exception:
        import js

        return _js_to_bytes(js.Uint8Array.new(value))


def _maybe_to_js(value: Any) -> Any:
    try:
        from pyodide.ffi import to_js
    except ImportError:
        return value

    # Pyodide's default dict conversion is a JS Map; WebCrypto needs a plain object.
    dict_converter = None
    if isinstance(value, dict):
        try:
            import js

            dict_converter = getattr(getattr(js, "Object", None), "fromEntries", None)
        except Exception:
            dict_converter = None

    try:
        if dict_converter is not None:
            return to_js(value, dict_converter=dict_converter)
    except Exception:
        pass

    try:
        return to_js(value)
    except Exception:
        return value


def _hmac_sha256_states(key: bytes) -> tuple[Any, Any]:
    if len(key) > _SHA256_BLOCK:
        key = hashlib.sha256(key).digest()
    key = key.ljust(_SHA256_BLOCK, b"\x00")
    inner = hashlib.sha256(bytes(b ^ 0x36 for b in key))
    outer = hashlib.sha256(bytes(b ^ 0x5C for b in key))
    return inner, outer


def _hmac_sha256(inner: Any, outer: Any, message: bytes) -> bytes:
    inner_copy = inner.copy()
    inner_copy.update(message)
    outer_copy = outer.copy()
    outer_copy.update(inner_copy.digest())
    return outer_copy.digest()


def _pbkdf2_python(
    password: bytes, salt: bytes, iterations: int, dklen: int = _DKLEN
) -> bytes:
    """Exact PBKDF2-HMAC-SHA256 using precomputed HMAC pad states."""
    inner, outer = _hmac_sha256_states(password)
    blocks = (dklen + _SHA256_DIGEST - 1) // _SHA256_DIGEST
    derived = bytearray()
    from_bytes = int.from_bytes
    for block_index in range(1, blocks + 1):
        u = _hmac_sha256(inner, outer, salt + block_index.to_bytes(4, "big"))
        acc = from_bytes(u, "big")
        for _ in range(iterations - 1):
            u = _hmac_sha256(inner, outer, u)
            acc ^= from_bytes(u, "big")
        derived.extend(acc.to_bytes(_SHA256_DIGEST, "big"))
    return bytes(derived[:dklen])


async def _derive_webcrypto(
    password: bytes, salt: bytes, iterations: int, dklen: int
) -> bytes:
    import js

    subtle = js.crypto.subtle
    key = await subtle.importKey(
        "raw",
        _maybe_to_js(password),
        "PBKDF2",
        False,
        _maybe_to_js(["deriveBits"]),
    )
    bits = await subtle.deriveBits(
        _maybe_to_js(
            {
                "name": "PBKDF2",
                "hash": "SHA-256",
                "salt": salt,
                "iterations": iterations,
            }
        ),
        key,
        dklen * 8,
    )
    derived = _js_to_bytes(bits)
    if len(derived) != dklen:
        raise ValueError("WebCrypto PBKDF2 returned an unexpected length")
    return derived


async def _derive_key(
    password: bytes,
    salt: bytes,
    iterations: int = _ITERATIONS,
    dklen: int = _DKLEN,
) -> bytes:
    pbkdf2 = getattr(hashlib, "pbkdf2_hmac", None)
    if callable(pbkdf2):
        return pbkdf2(_ALGORITHM, password, salt, iterations, dklen)

    try:
        return await _derive_webcrypto(password, salt, iterations, dklen)
    except Exception:
        return _pbkdf2_python(password, salt, iterations, dklen)


async def hash_password(password: str) -> str:
    """Hash `password` with a fresh random salt.

    Returns ``"{salt_hex}:{hash_hex}"``.
    """
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = await _derive_key(password.encode("utf-8"), salt)
    return f"{salt.hex()}:{digest.hex()}"


async def verify_password(password: str, stored: str) -> bool:
    """Verify `password` against a `stored` value produced by `hash_password`.

    Returns False (never raises) for malformed `stored` values. A failure of
    every derivation method propagates; it is not treated as a wrong password.
    """
    try:
        salt_hex, hash_hex = stored.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except (ValueError, AttributeError):
        return False

    candidate = await _derive_key(password.encode("utf-8"), salt)
    return hmac.compare_digest(candidate, expected)
