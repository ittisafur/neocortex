import sys
from pathlib import Path

# No pytest config wires `src` onto sys.path (pyproject.toml is out of scope
# for this package), so bootstrap it locally. Safe/idempotent if something
# else adds it later.
_SRC = str(Path(__file__).resolve().parents[2] / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from neocortex.auth.password import hash_password, verify_password


def test_hash_verify_roundtrip():
    stored = hash_password("correct horse battery staple")
    assert verify_password("correct horse battery staple", stored) is True


def test_wrong_password_rejected():
    stored = hash_password("correct horse battery staple")
    assert verify_password("incorrect password", stored) is False


def test_same_password_produces_different_hashes_salted():
    stored_a = hash_password("same-password")
    stored_b = hash_password("same-password")
    assert stored_a != stored_b
    # but both still verify against the original password
    assert verify_password("same-password", stored_a) is True
    assert verify_password("same-password", stored_b) is True


def test_stored_format_is_salt_colon_hash():
    stored = hash_password("whatever")
    parts = stored.split(":")
    assert len(parts) == 2
    salt_hex, hash_hex = parts
    # must be valid hex strings
    bytes.fromhex(salt_hex)
    bytes.fromhex(hash_hex)


def test_verify_password_handles_malformed_stored_value():
    assert verify_password("anything", "not-a-valid-stored-hash") is False
    assert verify_password("anything", "") is False


def test_verify_password_empty_password_against_real_hash():
    stored = hash_password("real-password")
    assert verify_password("", stored) is False
