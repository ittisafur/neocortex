"""Port of `ssrf.test.ts` (`scout-legacy/apps/api/src/lib/`)."""

from __future__ import annotations

import pytest

from neocortex.scout.ssrf import SsrfError, assert_safe_url, is_safe_url


def test_allows_public_https_urls():
    assert is_safe_url("https://example.com/about") is True
    # `assert_safe_url` returns a normalized URL *string* here (not a TS
    # `URL` object with a `.hostname` property) — check the hostname shows
    # up in it instead.
    assert "example.com" in assert_safe_url("https://example.com")


def test_blocks_localhost_and_private_ips():
    assert is_safe_url("http://localhost/admin") is False
    assert is_safe_url("http://127.0.0.1/") is False
    assert is_safe_url("http://10.0.0.5/") is False
    assert is_safe_url("http://192.168.1.1/") is False
    assert is_safe_url("http://169.254.169.254/latest/meta-data") is False
    with pytest.raises(SsrfError):
        assert_safe_url("http://172.16.0.1")


def test_blocks_non_http_schemes():
    assert is_safe_url("file:///etc/passwd") is False
    assert is_safe_url("ftp://example.com") is False


def test_rejects_userinfo():
    assert is_safe_url("https://user:pass@example.com/") is False
    assert is_safe_url("https://user@example.com/") is False
    with pytest.raises(SsrfError):
        assert_safe_url("http://evil.com@127.0.0.1/")


def test_blocks_evil_maps_style_urls():
    assert is_safe_url("http://127.0.0.1/@google.com/maps") is False
    assert is_safe_url("http://169.254.169.254/latest/meta-data") is False
    assert is_safe_url("http://2130706433/") is False
    assert is_safe_url("http://0x7f000001/") is False
    with pytest.raises(SsrfError):
        assert_safe_url("https://user@www.google.com/maps/place/?q=place_id:x")
