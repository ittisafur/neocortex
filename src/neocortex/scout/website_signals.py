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

_BOOKING_RE = re.compile(
    r"calendly|acuityscheduling|booksy|setmore|squareup\.com/appointments"
    r"|/book\b|book.?now|schedule.?online|appointment",
    re.IGNORECASE,
)
_CHAT_RE = re.compile(
    r"tawk\.to|intercom|drift\.com|crisp\.chat|zendesk|livechat|tidio"
    r"|hubspot.?conversations|chatgpt",
    re.IGNORECASE,
)
_PAYMENT_RE = re.compile(
    r"stripe|paypal|square\.js|shopify|woocommerce|clover", re.IGNORECASE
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

        if _BOOKING_RE.search(lower):
            has_booking = True
            evidence.append(f"booking signal on {path}")

        if _CHAT_RE.search(raw_lower):
            has_chat = True
            evidence.append(f"chat widget signal on {path}")

        if _PAYMENT_RE.search(raw_lower):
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
    }
