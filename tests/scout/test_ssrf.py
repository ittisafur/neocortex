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


@pytest.mark.parametrize(
    "url",
    [
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:7f00:1]/",
        "http://[0:0:0:0:0:ffff:127.0.0.1]/",
        "http://[::ffff:169.254.169.254]/",
        "http://[::ffff:a9fe:a9fe]/",
        "http://[::127.0.0.1]/",
        "http://[0:0:0:0:0:0:127.0.0.1]/",
        "http://[64:ff9b::127.0.0.1]/",
        "http://[64:ff9b::7f00:1]/",
        "http://[64:ff9b:0:0:0:0:169.254.169.254]/",
        "http://[2002:7f00:1::]/",
        "http://[2002:7f00:0001:0:0:0:0:0]/",
        "http://[2002:a9fe:a9fe::1]/",
        "http://[::ffff:10.0.0.1]/",
        "http://[::ffff:192.168.1.1]/",
        "http://[::ffff:172.16.0.1]/",
        "http://[0000:0000:0000:0000:0000:ffff:127.0.0.1]/",
        "http://[::7f00:1]/",
        "http://[64:ff9b::c0a8:1]/",
        "http://[64:ff9b:0:0:0:0:7f00:1]/",
        "http://[2002:c0a8:1::]/",
        "http://[2002:7f00:0001::1]/",
        "http://[::FFFF:169.254.169.254]/",
        "http://[::]/",
        "http://[0:0:0:0:0:0:0:0]/",
        "http://[::ffff:0:127.0.0.1]/",
        "http://[64:ff9b:1::127.0.0.1]/",
        "http://[2001:0:4136:e378:8000:63bf:80ff:fffe]/",
        "http://[ff02::1]/",
    ],
)
def test_blocks_ipv6_forms_that_embed_private_ipv4(url):
    assert is_safe_url(url) is False
    with pytest.raises(SsrfError):
        assert_safe_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://[2606:4700:4700::1111]/",
        "https://[::ffff:8.8.8.8]/",
        "https://[::8.8.8.8]/",
        "https://[64:ff9b::8.8.8.8]/",
        "https://[2002:0808:0808::1]/",
        "https://example.com/",
    ],
)
def test_allows_public_ipv6_and_embedded_public_ipv4(url):
    assert is_safe_url(url) is True
    assert_safe_url(url)
