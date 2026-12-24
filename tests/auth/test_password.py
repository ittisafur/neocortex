import hashlib
import sys
import types
from pathlib import Path

import pytest

# No pytest config wires `src` onto sys.path (pyproject.toml is out of scope
# for this package), so bootstrap it locally. Safe/idempotent if something
# else adds it later.
_SRC = str(Path(__file__).resolve().parents[2] / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from neocortex.auth import password as password_mod
from neocortex.auth.password import DUMMY_PASSWORD_HASH, hash_password, verify_password

_ORACLE = hashlib.pbkdf2_hmac
_SALT = b"0123456789abcdef"
_ITERATIONS = 200_000


def _as_bytes(value) -> bytes:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    to_py = getattr(value, "to_py", None)
    if callable(to_py):
        return _as_bytes(to_py())
    return bytes(value)


def _param(params, name):
    if isinstance(params, dict):
        return params[name]
    return getattr(params, name)


class _FakeKey:
    def __init__(self, password: bytes) -> None:
        self.password = password


class _FakeSubtle:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.import_calls = 0
        self.derive_calls = 0

    async def importKey(self, fmt, key_data, algorithm, extractable, usages):
        self.import_calls += 1
        if self.fail:
            raise RuntimeError("webcrypto importKey rejected")
        return _FakeKey(_as_bytes(key_data))

    async def deriveBits(self, params, key, length):
        self.derive_calls += 1
        if self.fail:
            raise RuntimeError("webcrypto deriveBits rejected")
        salt = _as_bytes(_param(params, "salt"))
        iterations = int(_param(params, "iterations"))
        return _ORACLE("sha256", key.password, salt, iterations, length // 8)


def _install_fake_js(monkeypatch, subtle: _FakeSubtle) -> None:
    js = types.ModuleType("js")
    js.crypto = types.SimpleNamespace(subtle=subtle)
    monkeypatch.setitem(sys.modules, "js", js)


def _hide_hashlib_pbkdf2(monkeypatch) -> None:
    monkeypatch.delattr(hashlib, "pbkdf2_hmac")


@pytest.mark.asyncio
async def test_hash_verify_roundtrip():
    stored = await hash_password("correct horse battery staple")
    assert await verify_password("correct horse battery staple", stored) is True


@pytest.mark.asyncio
async def test_wrong_password_rejected():
    stored = await hash_password("correct horse battery staple")
    assert await verify_password("incorrect password", stored) is False


@pytest.mark.asyncio
async def test_same_password_produces_different_hashes_salted():
    stored_a = await hash_password("same-password")
    stored_b = await hash_password("same-password")
    assert stored_a != stored_b
    # but both still verify against the original password
    assert await verify_password("same-password", stored_a) is True
    assert await verify_password("same-password", stored_b) is True


@pytest.mark.asyncio
async def test_stored_format_is_salt_colon_hash():
    stored = await hash_password("whatever")
    parts = stored.split(":")
    assert len(parts) == 2
    salt_hex, hash_hex = parts
    # must be valid hex strings
    bytes.fromhex(salt_hex)
    bytes.fromhex(hash_hex)


@pytest.mark.asyncio
async def test_verify_password_handles_malformed_stored_value():
    assert await verify_password("anything", "not-a-valid-stored-hash") is False
    assert await verify_password("anything", "") is False
    assert await verify_password("anything", "zz:not-hex") is False
    assert await verify_password("anything", None) is False  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_verify_password_empty_password_against_real_hash():
    stored = await hash_password("real-password")
    assert await verify_password("", stored) is False


@pytest.mark.asyncio
async def test_existing_hashlib_hash_still_verifies():
    password = "legacy-password"
    digest = _ORACLE("sha256", password.encode("utf-8"), _SALT, _ITERATIONS)
    stored = f"{_SALT.hex()}:{digest.hex()}"
    assert await verify_password(password, stored) is True
    assert await verify_password("other", stored) is False


@pytest.mark.asyncio
async def test_new_hash_is_readable_by_hashlib_rollback():
    stored = await hash_password("rollback-password")
    salt_hex, hash_hex = stored.split(":")
    digest = _ORACLE(
        "sha256",
        "rollback-password".encode("utf-8"),
        bytes.fromhex(salt_hex),
        _ITERATIONS,
    )
    assert digest.hex() == hash_hex


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "password",
    [
        "short",
        "a" * 64,
        "a" * 65,
        "x" * 80,
        "pässwörd-🔐-你好",
        "unicode-over-64-" + ("β" * 40),
        "",
    ],
)
async def test_hashlib_path_matches_oracle(password):
    encoded = password.encode("utf-8")
    derived = await password_mod._derive_key(encoded, _SALT)
    assert derived == _ORACLE("sha256", encoded, _SALT, _ITERATIONS)


@pytest.mark.asyncio
async def test_hashlib_path_is_not_skipped(monkeypatch):
    called = {"webcrypto": 0, "python": 0}

    async def boom_webcrypto(*_a, **_k):
        called["webcrypto"] += 1
        raise AssertionError("WebCrypto must not run when hashlib.pbkdf2_hmac exists")

    def boom_python(*_a, **_k):
        called["python"] += 1
        raise AssertionError("pure Python must not run when hashlib.pbkdf2_hmac exists")

    monkeypatch.setattr(password_mod, "_derive_webcrypto", boom_webcrypto)
    monkeypatch.setattr(password_mod, "_pbkdf2_python", boom_python)
    derived = await password_mod._derive_key(b"secret", _SALT)
    assert derived == _ORACLE("sha256", b"secret", _SALT, _ITERATIONS)
    assert called == {"webcrypto": 0, "python": 0}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "password",
    [b"short", b"a" * 80, "pässwörd-🔐".encode("utf-8")],
)
async def test_webcrypto_path_matches_oracle(monkeypatch, password):
    _hide_hashlib_pbkdf2(monkeypatch)
    subtle = _FakeSubtle()
    _install_fake_js(monkeypatch, subtle)

    def boom_python(*_a, **_k):
        raise AssertionError("pure Python must not run when WebCrypto succeeds")

    monkeypatch.setattr(password_mod, "_pbkdf2_python", boom_python)
    derived = await password_mod._derive_key(password, _SALT)
    assert derived == _ORACLE("sha256", password, _SALT, _ITERATIONS)
    assert subtle.import_calls == 1
    assert subtle.derive_calls == 1


@pytest.mark.asyncio
async def test_webcrypto_raise_falls_back_to_python(monkeypatch):
    _hide_hashlib_pbkdf2(monkeypatch)
    subtle = _FakeSubtle(fail=True)
    _install_fake_js(monkeypatch, subtle)
    python_calls = {"n": 0}
    real_python = password_mod._pbkdf2_python

    def wrapped_python(*args, **kwargs):
        python_calls["n"] += 1
        return real_python(*args, **kwargs)

    monkeypatch.setattr(password_mod, "_pbkdf2_python", wrapped_python)
    password = b"fallback-password-" + b"z" * 70
    derived = await password_mod._derive_key(password, _SALT)
    assert derived == _ORACLE("sha256", password, _SALT, _ITERATIONS)
    assert subtle.import_calls == 1
    assert python_calls["n"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "password",
    [b"short", b"a" * 64, b"a" * 65, b"x" * 100, "🔐-unicode-パスワード".encode("utf-8")],
)
async def test_python_path_matches_oracle(monkeypatch, password):
    _hide_hashlib_pbkdf2(monkeypatch)
    monkeypatch.delitem(sys.modules, "js", raising=False)

    async def boom_webcrypto(*_a, **_k):
        raise RuntimeError("no webcrypto")

    monkeypatch.setattr(password_mod, "_derive_webcrypto", boom_webcrypto)
    derived = await password_mod._derive_key(password, _SALT, iterations=4096)
    assert derived == _ORACLE("sha256", password, _SALT, 4096)


@pytest.mark.asyncio
async def test_python_path_used_when_js_missing(monkeypatch):
    _hide_hashlib_pbkdf2(monkeypatch)
    monkeypatch.delitem(sys.modules, "js", raising=False)
    derived = await password_mod._derive_key(b"no-js", _SALT, iterations=2048)
    assert derived == _ORACLE("sha256", b"no-js", _SALT, 2048)


@pytest.mark.asyncio
async def test_verify_does_not_hide_total_derivation_failure(monkeypatch):
    stored = await hash_password("real-password")

    async def boom(*_a, **_k):
        raise RuntimeError("all derivation methods failed")

    monkeypatch.setattr(password_mod, "_derive_key", boom)
    with pytest.raises(RuntimeError, match="all derivation methods failed"):
        await verify_password("real-password", stored)


@pytest.mark.asyncio
async def test_malformed_stored_value_does_not_derive(monkeypatch):
    async def boom(*_a, **_k):
        raise AssertionError("malformed stored values must not derive")

    monkeypatch.setattr(password_mod, "_derive_key", boom)
    assert await verify_password("anything", "not-a-valid-stored-hash") is False


def test_dummy_password_hash_is_well_formed_and_not_hashed():
    salt_hex, digest_hex = DUMMY_PASSWORD_HASH.split(":", 1)
    assert len(bytes.fromhex(salt_hex)) == password_mod._SALT_BYTES
    assert len(bytes.fromhex(digest_hex)) == password_mod._DKLEN
    assert DUMMY_PASSWORD_HASH == (
        f"{'00' * password_mod._SALT_BYTES}:{'00' * password_mod._DKLEN}"
    )


@pytest.mark.asyncio
async def test_dummy_password_hash_still_runs_derivation(monkeypatch):
    seen: list[tuple[bytes, bytes]] = []
    real = password_mod._derive_key

    async def spy(password, salt, iterations=password_mod._ITERATIONS, dklen=password_mod._DKLEN):
        seen.append((password, salt))
        return await real(password, salt, iterations, dklen)

    monkeypatch.setattr(password_mod, "_derive_key", spy)
    assert await verify_password("guess", DUMMY_PASSWORD_HASH) is False
    assert seen == [(b"guess", bytes(password_mod._SALT_BYTES))]
