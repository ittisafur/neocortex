"""Country helpers over the generated GeoNames table in `geo_countries`."""

from __future__ import annotations

from neocortex.scout.geo_countries import COUNTRIES

_BY_NAME = {name.casefold(): code for code, name in COUNTRIES.items()}
# Common aliases ICPs and people use that GeoNames names differently.
_ALIASES = {
    "usa": "US",
    "united states of america": "US",
    "uk": "GB",
    "great britain": "GB",
    "england": "GB",
    "uae": "AE",
}

MAX_CAMPAIGN_CITIES = 10


def to_iso2(value: object) -> str | None:
    """Return the ISO-2 code for a code or country name (case-insensitive),
    or None when it isn't recognised."""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    if raw.upper() in COUNTRIES:
        return raw.upper()
    key = raw.casefold()
    return _BY_NAME.get(key) or _ALIASES.get(key)


def country_name(value: object) -> str:
    """Human country name for an ISO-2 code; any other value is returned
    unchanged, so legacy rows that stored a full name still work."""
    if not isinstance(value, str):
        return ""
    raw = value.strip()
    if len(raw) == 2:
        return COUNTRIES.get(raw.upper(), raw)
    return raw
