"""Pure string-normalization helpers for the Scout dedupe/discovery pipeline.

Ported from `normalizeDomain`/`normalizePhone`/`normalizeBusinessName`/
`normalizeAddressKey` in `scout-legacy/apps/api/src/lib/normalize.ts`
(TypeScript `lead-gen` monorepo) — logic only, not syntax.

Deviation from the TS source: every function there returns `string | null`
(TS `null` for "nothing to normalize"). This repo never uses `None` as a
"no value" sentinel for fields that end up stored in D1, so every function
here returns `""` instead of `None` in the equivalent case. Callers can
treat an empty string as falsy exactly the way TS callers treat `null` as
falsy.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

_BUSINESS_SUFFIX_RE = re.compile(r"\b(llc|inc|ltd|co|corp|company|the)\b")
_NON_ALNUM_SPACE_RE = re.compile(r"[^a-z0-9\s]")
_WHITESPACE_RE = re.compile(r"\s+")
_NON_DIGIT_RE = re.compile(r"\D")
_SCHEME_RE = re.compile(r"^https?://")
_WWW_RE = re.compile(r"^www\.")


def normalize_domain(input: str) -> str:
    """Port of `normalizeDomain`.

    Tries to parse `input` as a URL (prefixing `https://` if it has no
    `://` already) and take its lowercased hostname with a leading `www.`
    stripped. Falls back to a manual string-trim when that "URL" has no
    parseable hostname — mirrors the TS `try { new URL(...) } catch { ... }`
    fallback, since `urlsplit` (unlike WHATWG `URL`) doesn't raise for most
    malformed input, it just comes back with an empty `hostname`.
    """
    if not input:
        return ""

    with_protocol = input if "://" in input else f"https://{input}"
    hostname = urlsplit(with_protocol).hostname
    if hostname:
        hostname = hostname.lower()
        return _WWW_RE.sub("", hostname)

    cleaned = input.strip().lower()
    cleaned = _SCHEME_RE.sub("", cleaned)
    cleaned = _WWW_RE.sub("", cleaned)
    cleaned = cleaned.split("/")[0]
    return cleaned


# Sites where many businesses keep a page. Their domain is not the business's
# own, so it says nothing about its email addresses or identity.
_SHARED_HOSTS = frozenset(
    """
    facebook.com fb.com fb.me m.me instagram.com linkedin.com tiktok.com twitter.com x.com
    youtube.com youtu.be pinterest.com whatsapp.com wa.me nextdoor.com threads.net
    google.com goo.gl g.page business.site negocio.site linktr.ee beacons.ai bio.link
    yelp.com yellowpages.com tripadvisor.com angi.com thumbtack.com houzz.com bbb.org
    booksy.com vagaro.com fresha.com square.site squareup.com glossgenius.com
    doordash.com ubereats.com grubhub.com opentable.com toasttab.com booking.com airbnb.com
    wixsite.com weebly.com wordpress.com blogspot.com godaddysites.com webflow.io
    myshopify.com squarespace.com carrd.co canva.site notion.site github.io netlify.app
    vercel.app pages.dev jimdosite.com strikingly.com ueniweb.com site123.me etsy.com
    zillow.com realtor.com justdial.com healthgrades.com zocdoc.com
    """.split()
)


def is_shared_host(domain: str) -> bool:
    """True for a listed site or any of its subdomains."""
    labels = (domain or "").lower().split(".")
    return any(".".join(labels[i:]) in _SHARED_HOSTS for i in range(len(labels)))


def normalize_phone(input: str) -> str:
    """Port of `normalizePhone`: strip to digits, reject anything under 7
    digits, and collapse an 11-digit NANP number with a leading `1` down
    to the bare 10-digit form."""
    if not input:
        return ""
    digits = _NON_DIGIT_RE.sub("", input)
    if len(digits) < 7:
        return ""
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits


def normalize_business_name(input: str) -> str:
    """Port of `normalizeBusinessName`: lowercase, blank out non-alphanumeric
    characters, drop common legal-entity suffix words, and collapse
    whitespace."""
    text = input.lower()
    text = _NON_ALNUM_SPACE_RE.sub(" ", text)
    text = _BUSINESS_SUFFIX_RE.sub(" ", text)
    text = _WHITESPACE_RE.sub(" ", text)
    return text.strip()


def normalize_address_key(name: str, address: str = "") -> str:
    """Port of `normalizeAddressKey`: `{normalized name}|{normalized address}`.

    `address` defaults to `""` (the TS version defaults a `null`/`undefined`
    `address` to `""` internally via `address ?? ""` before normalizing it).
    """
    n = normalize_business_name(name)
    a = (address or "").lower()
    a = _NON_ALNUM_SPACE_RE.sub(" ", a)
    a = _WHITESPACE_RE.sub(" ", a)
    a = a.strip()
    return f"{n}|{a}"
