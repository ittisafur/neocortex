import sys
from pathlib import Path

# No pytest config wires `src` onto sys.path (pyproject.toml is out of scope
# for this package), so bootstrap it locally. Safe/idempotent if something
# else adds it later.
_SRC = str(Path(__file__).resolve().parents[2] / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from neocortex.auth.cookies import build_set_cookie, parse_cookie_header


class TestParseCookieHeader:
    def test_single_cookie(self):
        assert parse_cookie_header("session=abc123") == {"session": "abc123"}

    def test_multiple_cookies(self):
        result = parse_cookie_header("session=abc123; theme=dark; lang=en")
        assert result == {"session": "abc123", "theme": "dark", "lang": "en"}

    def test_none_header(self):
        assert parse_cookie_header(None) == {}

    def test_empty_string_header(self):
        assert parse_cookie_header("") == {}

    def test_whitespace_only_header(self):
        assert parse_cookie_header("   ") == {}

    def test_malformed_segment_without_equals_is_skipped(self):
        result = parse_cookie_header("session=abc123; justaflag; theme=dark")
        assert result == {"session": "abc123", "theme": "dark"}

    def test_extra_whitespace_around_segments(self):
        result = parse_cookie_header("  session=abc123  ;   theme=dark  ")
        assert result == {"session": "abc123", "theme": "dark"}

    def test_value_containing_equals_sign(self):
        # e.g. base64url-padded or JWT-like values
        result = parse_cookie_header("token=abc=123==")
        assert result == {"token": "abc=123=="}

    def test_duplicate_names_last_wins(self):
        result = parse_cookie_header("a=1; a=2")
        assert result == {"a": "2"}

    def test_blank_name_segment_is_skipped(self):
        result = parse_cookie_header("=novalue; session=abc123")
        assert result == {"session": "abc123"}


class TestBuildSetCookie:
    def test_basic_shape(self):
        header = build_set_cookie("session", "abc123", 60 * 60 * 24 * 30)
        assert header.startswith("session=abc123;")
        assert "Path=/" in header
        assert "Max-Age=2592000" in header
        assert "HttpOnly" in header
        assert "SameSite=Lax" in header
        assert "Secure" in header

    def test_secure_can_be_disabled(self):
        header = build_set_cookie("session", "abc123", 100, secure=False)
        assert "Secure" not in header
        assert "HttpOnly" in header

    def test_clearing_cookie_uses_zero_max_age(self):
        header = build_set_cookie("session", "", 0)
        assert "session=;" in header
        assert "Max-Age=0" in header

    def test_round_trip_with_parser(self):
        header = build_set_cookie("session", "xyz789", 3600)
        # The Set-Cookie value itself (before attributes) should parse back
        # via parse_cookie_header the same way a Cookie header would.
        cookie_part = header.split(";")[0]
        parsed = parse_cookie_header(cookie_part)
        assert parsed == {"session": "xyz789"}
