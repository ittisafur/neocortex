"""Website-signal extraction for Scout research — plain regex over raw HTML
strings, no HTML parser (matches the TS original, which never pulled in a
real DOM/parser library either).

Ported from `extractSignals` in
`scout-legacy/apps/api/src/services/website-signals.ts` — same regex
patterns, same per-page loop, same "first non-empty wins" logic for title/
meta description, same `rawLower` (unstripped HTML, used for `<script src=...>`
fingerprints) vs `lower` (script/style-stripped HTML, used for visible-text
signals) distinction.

Deviation from the TS source: `WebsiteSignals` there types `websiteTitle`/
`metaDescription` as `string | null`. Here they default to `""` instead of
`None` (this repo's never-null-for-D1-bound-fields convention); `headings`/
`technology`/`evidence` were already `[]`-on-empty in the TS version, kept
as `[]` here too.
"""

from __future__ import annotations

import re
from urllib.parse import unquote

_SCRIPT_RE = re.compile(r"<script[\s\S]*?</script>", re.IGNORECASE)
_STYLE_RE = re.compile(r"<style[\s\S]*?</style>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")

_TITLE_RE = re.compile(r"<title[^>]*>([\s\S]*?)</title>", re.IGNORECASE)
_META_DESC_RE = re.compile(
    r"""<meta[^>]+name=["']description["'][^>]+content=["']([^"']+)["']""",
    re.IGNORECASE,
)
_VIEWPORT_RE = re.compile(r"""name=["']viewport["']""", re.IGNORECASE)
_HEADING_RE = re.compile(r"<h[1-3][^>]*>([\s\S]*?)</h[1-3]>", re.IGNORECASE)
_FORM_RE = re.compile(r"<form[\s>]", re.IGNORECASE)

# Vendors live in script src / widget URLs, so they are matched on raw HTML.
_BOOKING_VENDOR_RE = re.compile(
    r"scheduler\.servicetitan\.com|scheduleengine\.net"
    r"|book\.housecallpro\.com|client\.housecallpro\.com"
    r"|clienthub\.getjobber\.com|calendly\.com|acuityscheduling"
    r"|booksy\.com|setmore|squareup\.com/appointments|square\.site/book"
    r"|vagaro\.com|fresha\.com|schedulicity\.com|zocdoc\.com"
    r"|nexhealth|localmed|scheduler\.netic\.ai|neticscheduler",
    re.IGNORECASE,
)
# Real booking pages: /book, /booking, /book-now. Phrase-only CTAs such as
# "schedule online" do not count unless they point at one of these or a vendor.
_BOOKING_HREF_RE = re.compile(
    r"""(?:href|action)=["'][^"']{0,500}(?:"""
    r"""/book(?:ing|-now)?(?:["'/?#]|$)|"""
    r"""scheduler\.servicetitan\.com|scheduleengine\.net|"""
    r"""book\.housecallpro\.com|client\.housecallpro\.com|"""
    r"""clienthub\.getjobber\.com|calendly\.com|acuityscheduling|"""
    r"""booksy\.com|setmore|squareup\.com/appointments|square\.site/book|"""
    r"""vagaro\.com|fresha\.com|schedulicity\.com|zocdoc\.com|"""
    r"""nexhealth|localmed|scheduler\.netic\.ai|neticscheduler)""",
    re.IGNORECASE,
)
_CHAT_RE = re.compile(
    r"tawk\.to|intercom|drift\.com|crisp\.chat|zendesk|livechat|tidio"
    r"|hubspot.?conversations|chatgpt"
    r"|webchat\.scheduleengine\.net|connect\.podium\.com",
    re.IGNORECASE,
)
_PAYMENT_RE = re.compile(
    r"stripe|paypal|square\.js|shopify|woocommerce|clover", re.IGNORECASE
)
_PAYMENT_TEXT_RE = re.compile(
    r"pay online|pay my bill|pay your bill", re.IGNORECASE
)
_ANALYTICS_RE = re.compile(
    r"google-analytics|gtag\(|googletagmanager|ga\(|facebook\.net/en_us/fbevents"
    r"|hotjar|segment\.com",
    re.IGNORECASE,
)
_SOCIAL_RE = re.compile(
    r"facebook\.com|instagram\.com|linkedin\.com|twitter\.com|x\.com|yelp\.com",
    re.IGNORECASE,
)
_TEL_HREF_RE = re.compile(r"""href=["']tel:""", re.IGNORECASE)
_CALL_CTA_RE = re.compile(r"call us|call now", re.IGNORECASE)
_MAILTO_HREF_RE = re.compile(r"""href=["']mailto:""", re.IGNORECASE)
_MAILTO_ADDR_RE = re.compile(r"""href=["']mailto:([^"'?>\s]+)""", re.IGNORECASE)
_TEL_ADDR_RE = re.compile(r"""href=["']tel:([^"'?>]+)""", re.IGNORECASE)
# Bounded and anchored: page text is untrusted, and the open-ended form is
# quadratic on long runs of address characters.
_EMAIL_RE = re.compile(
    r"(?<![a-zA-Z0-9._%+-])[a-zA-Z0-9._%+-]{1,64}@[a-zA-Z0-9.-]{1,253}\.[a-zA-Z]{2,24}"
)
# Only bracketed obfuscation ("name [at] site [dot] com") is reversed; bare
# "at"/"dot" words are far too common in prose to rewrite safely.
_OBF_AT_RE = re.compile(r"\s*[\[\(\{]\s*at\s*[\]\)\}]\s*", re.IGNORECASE)
_OBF_DOT_RE = re.compile(r"\s*[\[\(\{]\s*dot\s*[\]\)\}]\s*", re.IGNORECASE)
_JUNK_EMAIL_DOMAINS = (
    "sentry.io",
    "sentry-next.wixpress.com",
    "wixpress.com",
    "example.com",
    "example.org",
    "domain.com",
    "yourdomain.com",
    "email.com",
)
_NON_TLDS = frozenset(
    {"png", "jpg", "jpeg", "gif", "svg", "webp", "css", "js", "woff", "woff2", "ico"}
)
_MAX_CONTACT_HITS = 20
_GOOGLE_PROFILE_RE = re.compile(
    r"google\.com/maps|maps\.app\.goo\.gl|g\.page/", re.IGNORECASE
)

_WORDPRESS_RE = re.compile(r"wp-content|wordpress", re.IGNORECASE)
_WIX_RE = re.compile(r"wix\.com|wixstatic", re.IGNORECASE)
_SQUARESPACE_RE = re.compile(r"squarespace", re.IGNORECASE)
_SHOPIFY_RE = re.compile(r"shopify", re.IGNORECASE)
_WEBFLOW_RE = re.compile(r"webflow", re.IGNORECASE)


def _strip_tags(html: str) -> str:
    """Port of `stripTags`: blank out `<script>...</script>` and
    `<style>...</style>` elements (including their content) so visible-text
    signal checks don't false-positive on script/style bodies. Script *tag*
    fingerprints (analytics/chat/tech vendor src attributes) are instead
    matched against the un-stripped raw HTML, since stripping removes the
    whole `<script src="...">` element."""
    return _STYLE_RE.sub(" ", _SCRIPT_RE.sub(" ", html))


def _clean_email(raw: str) -> str:
    """Lower-case a candidate address and reject obvious non-mailboxes
    (asset filenames like `logo@2x.png`, tracking/placeholder domains)."""
    email = unquote(raw or "").strip().strip(".,;:<>()[]\"'").lower()
    if not _EMAIL_RE.fullmatch(email):
        return ""
    local, _, domain = email.rpartition("@")
    if not local or domain.rsplit(".", 1)[-1] in _NON_TLDS:
        return ""
    if any(domain == d or domain.endswith("." + d) for d in _JUNK_EMAIL_DOMAINS):
        return ""
    return email


def _clean_phone(raw: str) -> str:
    phone = unquote(raw or "").strip()
    digits = re.sub(r"\D", "", phone)
    if not 7 <= len(digits) <= 15:
        return ""
    return ("+" if phone.startswith("+") else "") + digits


def extract_contact_hits(page_html: str, path: str) -> list[dict]:
    """Real contact points on one page: `mailto:` / `tel:` hrefs plus emails
    written in visible text (including `name [at] site [dot] com`). Each hit
    is `{kind: "email"|"phone", value, source_path}`."""
    hits: list[dict] = []
    for match in _MAILTO_ADDR_RE.finditer(page_html):
        # `mailto:a@x.com,b@x.com` is legal; take each address.
        for part in unquote(match.group(1)).split(","):
            email = _clean_email(part)
            if email:
                hits.append({"kind": "email", "value": email, "source_path": path})
    for match in _TEL_ADDR_RE.finditer(page_html):
        phone = _clean_phone(match.group(1))
        if phone:
            hits.append({"kind": "phone", "value": phone, "source_path": path})

    visible = _TAG_RE.sub(" ", _strip_tags(page_html))
    # Collapse first: the obfuscation patterns are quadratic on long blank runs.
    visible = " ".join(visible.split())
    visible = _OBF_DOT_RE.sub(".", _OBF_AT_RE.sub("@", visible))
    for match in _EMAIL_RE.finditer(visible):
        email = _clean_email(match.group(0))
        if email:
            hits.append({"kind": "email", "value": email, "source_path": path})
    return hits


def extract_signals(pages: list[dict]) -> dict:
    """Port of `extractSignals`. Each `page` dict needs at least `html`
    (str) and `path` (str) keys — matches `FetchedPage` from
    `website_fetcher.py`.
    """
    evidence: list[str] = []
    technology: dict[str, None] = {}  # insertion-ordered set (dict preserves order)
    headings: list[str] = []
    website_title = ""
    meta_description = ""

    has_contact_form = False
    has_booking = False
    has_chat = False
    has_online_payment = False
    has_analytics = False
    has_social_links = False
    has_phone_cta = False
    has_email_cta = False
    has_google_profile = False
    has_viewport_meta = False
    contact_hits: list[dict] = []
    seen_hits: set[tuple[str, str]] = set()

    for page in pages:
        raw = page.get("html") or ""
        if not raw:
            continue
        path = page.get("path", "")
        raw_lower = raw.lower()
        html = _strip_tags(raw)
        lower = html.lower()

        if not website_title:
            title_match = _TITLE_RE.search(html)
            title = title_match.group(1).strip() if title_match else ""
            if title:
                website_title = title[:300]
                evidence.append(f"title@{path}: {website_title}")

        if not meta_description:
            meta_match = _META_DESC_RE.search(html)
            if meta_match:
                meta_description = meta_match.group(1)[:500]

        if _VIEWPORT_RE.search(html):
            has_viewport_meta = True

        for h_match in _HEADING_RE.finditer(html):
            clean = _TAG_RE.sub("", h_match.group(1)).strip()
            if clean:
                headings.append(clean[:120])

        if _FORM_RE.search(html):
            has_contact_form = True
            evidence.append(f"form detected on {path}")

        if _BOOKING_VENDOR_RE.search(raw_lower) or _BOOKING_HREF_RE.search(raw_lower):
            has_booking = True
            evidence.append(f"booking signal on {path}")

        if _CHAT_RE.search(raw_lower):
            has_chat = True
            evidence.append(f"chat widget signal on {path}")

        if _PAYMENT_RE.search(raw_lower) or _PAYMENT_TEXT_RE.search(lower):
            has_online_payment = True
            evidence.append(f"payment signal on {path}")

        if _ANALYTICS_RE.search(raw_lower):
            has_analytics = True
            evidence.append(f"analytics signal on {path}")

        if _SOCIAL_RE.search(lower):
            has_social_links = True

        if _TEL_HREF_RE.search(html) or _CALL_CTA_RE.search(lower):
            has_phone_cta = True
            evidence.append(f"phone CTA on {path}")

        if _MAILTO_HREF_RE.search(html):
            has_email_cta = True
            evidence.append(f"mailto CTA on {path}")

        for hit in extract_contact_hits(raw, path):
            key = (hit["kind"], hit["value"])
            if key not in seen_hits and len(contact_hits) < _MAX_CONTACT_HITS:
                seen_hits.add(key)
                contact_hits.append(hit)

        if _GOOGLE_PROFILE_RE.search(lower):
            has_google_profile = True

        if _WORDPRESS_RE.search(raw_lower):
            technology["WordPress"] = None
        if _WIX_RE.search(raw_lower):
            technology["Wix"] = None
        if _SQUARESPACE_RE.search(raw_lower):
            technology["Squarespace"] = None
        if _SHOPIFY_RE.search(raw_lower):
            technology["Shopify"] = None
        if _WEBFLOW_RE.search(raw_lower):
            technology["Webflow"] = None

    return {
        "website_title": website_title,
        "meta_description": meta_description,
        "headings": headings[:20],
        "has_contact_form": has_contact_form,
        "has_booking": has_booking,
        "has_chat": has_chat,
        "has_online_payment": has_online_payment,
        "has_analytics": has_analytics,
        "has_social_links": has_social_links,
        "has_phone_cta": has_phone_cta,
        "has_email_cta": has_email_cta,
        "has_google_profile": has_google_profile,
        "has_viewport_meta": has_viewport_meta,
        "technology": list(technology.keys()),
        "evidence": evidence[:40],
        "contact_hits": contact_hits,
    }
