"""Find a business's owner or decision-maker through web search.

One search per business, limited to LinkedIn profile pages. Only the result's
title and snippet are read, never the page. A wrong person would be emailed
under the wrong company, so every rule here rejects when in doubt. Results are
untrusted text: they are matched against patterns and length-capped, nothing
else.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, NamedTuple
from urllib.parse import quote, unquote, urlsplit

from neocortex.scout.enrichment.types import enrich_person
from neocortex.scout.normalize import normalize_domain
from neocortex.scout.web_search import any_configured, web_search

LINKEDIN_PROFILES = "linkedin.com/in"
MAX_PEOPLE = 2
CONFIDENCE = 0.5
MAX_NAME_CHARS = 80
MAX_TITLE_CHARS = 120


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


_LEGAL = _words(
    "llc inc incorporated ltd limited corp corporation co company plc llp lp pllc pc "
    "gmbh pty pvt sa srl sarl bv nv"
)
# Words that say what a business does, never part of a person's name here.
_TRADE = _words(
    "agency air associates auto automotive builders care cleaning clinic conditioning "
    "construction consulting contracting contractors cooling dental dentistry design "
    "electric electrical enterprises flooring group heating holdings home homes hvac "
    "industries insurance landscaping mechanical medical painting plumbing "
    "properties realty remodeling repair restaurant restoration roofing salon services "
    "service solutions spa studio supply systems team technologies"
)
_FILLER = _words(
    "a all american and best city complete elite express first general global local "
    "modern national new of premier premium pro professional quality reliable superior "
    "the total united"
)

_ROLE_WORDS = _words(
    "owner owners cofounder founder ceo president partner principal manager director "
    "operator proprietor chairman"
)
_ROLE_RE = re.compile(
    r"(?:(?:business |small business |franchise |sole )?(?:co ?)?(?:owner|proprietor)(?: operator)?"
    r"|(?:co ?)?founder|founding partner|founder (?:ceo|owner|president)|owner (?:ceo|president)"
    r"|ceo|chief executive(?: officer)?|president(?: ceo)?"
    r"|managing (?:director|partner|principal|member)"
    r"|(?:general |senior )?partner|principal|general manager)"
)
# Titles that may stand beside a matching one ("Owner, Master Plumber").
_SIDE_ROLE_RE = re.compile(
    r"operator|(?:executive )?chair(?:man|woman|person)?|(?:executive )?director|manager"
    r"|c[ofmt]o|(?:master|licensed|lead) \w+"
)
_ROLE_PREFIXES = _words("the a an our proud current currently senior sr")
_NOT_THE_BOSS_RE = re.compile(r"\b(?:assistant|secretary|aide|representative|deputy)\b")
_PAST_RE = re.compile(
    r"\b(?:in (?:19|20)\d\d|former|formerly|ex|previous|previously|past|prior|retired|emeritus|was|were|"
    r"been|used to|until|worked|sold|left|exited|acquired)\b",
    re.I,
)

_DATE = r"(?:[A-Za-z]{3,9}\.?\s+|\d{1,2}/)?"
_DATE_RANGE_RE = re.compile(
    rf"{_DATE}\b(?:19|20)\d\d\s*(?:[-\u2010-\u2015\u2212]|to)\s*"
    rf"(?:{_DATE}((?:19|20)\d\d)\b|(?:present|current|now|today)\b)",
    re.I,
)
_ENDED, _ONGOING = "\x01", "\x02"

_DASHES = "-\u2010-\u2015\u2212"
# Spaced dashes, bars and dots; an em dash also without spaces. A plain hyphen
# or en dash inside a word belongs to a name.
_SEPARATOR = rf"\s+[{_DASHES}]+\s+|\s*[\u2014\u2015]\s*|\s*[|\u00b7\u2022\u25cf\u25aa]\s*"
_SEGMENT_RE = re.compile(_SEPARATOR)
# The same plus sentence ends, except after initials and "St."-like words.
_CLAUSE_RE = re.compile(
    _SEPARATOR + r"|[\n;!?]+|\[|\]"
    r"|(?<!\b\w)(?<!\bSt)(?<!\bMt)(?<!\bFt)(?<!\bDr)(?<!\bMr)(?<!\bMs)(?<!\bMrs)\.(?=\s|$)"
)
# After these, a profile page lists other people.
_OTHER_PEOPLE_RE = re.compile(
    r"people also viewed|others? named|more profiles|similar profiles|"
    r"people you may know|people similar|recommendations received",
    re.I,
)
_LINKEDIN_TAIL_RE = re.compile(rf"\s*(?:[|{_DASHES}]|\bon\b)\s*LinkedIn\b.*$", re.I)
_ELLIPSIS_RE = re.compile(r"\.{3,}|\u2026")
_CUT_OFF_RE = re.compile(r"(?:\.{2,}|\u2026)\s*$")
_LABEL_RE = re.compile(r"^\W*(?:experience|current(?: company)?|company|work)\s*:\s*", re.I)

_BEFORE_COMPANY = _words("at of for the") | _ROLE_WORDS
_AFTER_COMPANY = _words(
    "in since is with where serving based located for as from on who which that"
)
_REGION = _words("greater area metropolitan region united states kingdom")
_SOCIAL_DOMAINS = _words("linkedin.com facebook.com instagram.com")

_HONORIFICS = _words("dr mr mrs ms mx prof professor rev sir dame")
_CREDENTIALS = _words(
    "jr sr ii iii iv phd md dds dmd do dc dvm od rn np pa esq jd llm mba msc ms ma ba bs "
    "bsc cpa cfa cfp pe pmp shrm cissp aia leed ap ra gri crs abr"
)
_PARTICLES = _words("de del della der den di da dos das du la le van von bin ibn al el ter st")


class Mention(NamedTuple):
    start: int
    end: int  # after a legal suffix, if there is one


def _fold(text: str) -> str:
    """Drop accents, apostrophes and abbreviation dots; keep case and layout."""
    text = unicodedata.normalize("NFKD", text)
    text = unicodedata.normalize("NFC", re.sub("[\u0300-\u036f]", "", text))
    text = re.sub("['\u2018\u2019`]", "", text).replace("&", " and ")
    return re.sub(r"\b(?:\w\.){2,}", lambda m: m[0].replace(".", ""), text)


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+", _fold(text).casefold())


def company_tokens(name: str) -> list[str]:
    """Company name words without a leading "the" or trailing legal suffixes."""
    tokens = _tokens(name)
    while len(tokens) > 1 and tokens[0] == "the":
        tokens = tokens[1:]
    while tokens and (tokens[-1] in _LEGAL or tokens[-1] == "and"):
        tokens = tokens[:-1]
    return tokens


class Company:
    """The business a person must belong to."""

    def __init__(self, name: str, location: str = "", domain: str = "") -> None:
        self.tokens = company_tokens(name)
        parts = [part.strip() for part in location.split(",") if part.strip()]
        # A lone part may be just a state or country, which proves little.
        self.city = _tokens(parts[0]) if len(parts) > 1 else []
        self.places = frozenset(_tokens(location))
        domain = normalize_domain(domain) if domain else ""
        self.domain = "" if domain in _SOCIAL_DOMAINS else domain
        # Many businesses share such a name.
        self.is_generic = len(self.tokens) == 1 or all(
            token in _TRADE | _FILLER for token in self.tokens
        )

    def can_be_confirmed(self) -> bool:
        return bool(self.tokens) and bool(
            not self.is_generic or self.city or self.domain
        )

    def mention(self, text: str) -> Mention | None:
        """Where folded `text` names exactly this company, not a longer name
        that contains it."""
        words = list(re.finditer(r"\w+", text))
        size = len(self.tokens)
        for i in range(len(words) - size + 1):
            if [w[0].casefold() for w in words[i : i + size]] != self.tokens:
                continue
            last = i + size - 1
            while last + 1 < len(words) and words[last + 1][0].casefold() in _LEGAL:
                last += 1
            if self._starts_here(text, words, i) and self._ends_here(text, words, last):
                return Mention(words[i].start(), words[last].end())
        return None

    @staticmethod
    def _starts_here(text: str, words: list[re.Match[str]], i: int) -> bool:
        if i == 0:
            return True
        gap = text[words[i - 1].end() : words[i].start()]
        return _is_break(gap) or words[i - 1][0].casefold() in _BEFORE_COMPANY

    def _ends_here(self, text: str, words: list[re.Match[str]], last: int) -> bool:
        if last + 1 == len(words):
            return True
        gap = text[words[last].end() : words[last + 1].start()]
        following = words[last + 1][0].casefold()
        if _is_break(gap):
            # "Acme HVAC, Plumbing and Electrical" is one longer name.
            return not ("," in gap and following in _TRADE)
        if following == "of":  # "Acme HVAC of Dallas" is another branch
            return last + 2 < len(words) and words[last + 2][0].casefold() in self.places
        return following in _AFTER_COMPANY or following in self.places

    def is_confirmed_by(self, text: str) -> bool:
        """For a generic name: folded `text` also has the city or the domain."""
        if not self.is_generic:
            return True
        if self.domain and re.search(
            rf"(?<![\w.-])(?:www\.)?{re.escape(self.domain)}(?![\w-]|\.\w)", text, re.I
        ):
            return True
        # The company's own name must not count as its city.
        while (found := self.mention(text)) is not None:
            text = f"{text[: found.start]} ; {text[found.end :]}"
        words = [w.casefold() for w in re.findall(r"\w+", text)]
        size = len(self.city)
        return size > 0 and any(
            words[i : i + size] == self.city for i in range(len(words) - size + 1)
        )


def _is_break(gap: str) -> bool:
    """Whether the text between two words separates them ("Acme. Next", but
    not "Acme Supply", "Acme-Supply" or "acme.com")."""
    return bool(gap.strip()) and gap not in ("-", ".", "/", "_")


def match_role(text: str, wanted: list[str]) -> str:
    """`text` when it is a wanted or owner-level title and nothing else."""
    text = " ".join(text.split()).strip(" ,:;.()@")
    text = re.sub(r"^(?:the|an?|our)\s+", "", text, flags=re.I)
    folded = " ".join(_tokens(text))
    if not folded or _NOT_THE_BOSS_RE.search(folded):
        return ""
    wanted_titles = {" ".join(_tokens(title)) for title in wanted} - {""}
    if folded in wanted_titles:
        return text[:MAX_TITLE_CHARS]
    matched = False
    for part in re.split(r"[,/+]|\band\b", _fold(text).casefold()):
        words = re.findall(r"\w+", part)
        while words and words[0] in _ROLE_PREFIXES and " ".join(words) not in wanted_titles:
            words = words[1:]
        title = " ".join(words)
        if not title:
            continue
        if title in wanted_titles or _ROLE_RE.fullmatch(title):
            matched = True
        elif not _SIDE_ROLE_RE.fullmatch(title):
            return ""
    return text[:MAX_TITLE_CHARS] if matched else ""


def _is_credential(text: str) -> bool:
    words = re.findall(r"\w+", text.replace(".", ""))
    if not words or any(word.casefold() in _ROLE_WORDS for word in words):
        return False
    return (
        all(word.casefold() in _CREDENTIALS for word in words)
        or (text.isupper() and all(len(word) <= 6 for word in words))
    )


def parse_name(text: str, company: Company) -> tuple[str, str, str] | None:
    """(full, first, last) when `text` looks like a person's name."""
    text = re.sub(r"\([^)]*\)|[\"\u201c][^\"\u201d]*[\"\u201d]", " ", text)
    text = "".join(c for c in text if unicodedata.category(c) not in ("So", "Cf", "Sk"))
    words = text.split()
    while words and words[0].rstrip(".").casefold() in _HONORIFICS:
        words = words[1:]
    # In an all-capitals name "MA" or "DO" may be the surname.
    while len(words) > 2 and not text.isupper():
        tail = words[-1].replace(".", "")
        if tail.casefold() not in _CREDENTIALS or tail.islower():
            break
        if tail.istitle() and tail not in ("Jr", "Sr", "Esq"):
            break
        words = words[:-1]
    if not 2 <= len(words) <= 5:
        return None
    for word in words:
        if not all(unicodedata.category(c)[0] in "LM" or c in "-'\u2010\u2011\u2019." for c in word):
            return None
        pieces = _tokens(word)
        if not pieces or any(p in _TRADE or p in _ROLE_WORDS for p in pieces):
            return None
    full = " ".join(words)
    # A hidden surname ("Jane D.") is no use; one CJK character is a full one.
    last_letters = words[-1].strip(".")
    if len(full) > MAX_NAME_CHARS or (len(last_letters) == 1 and last_letters < "\u2e80"):
        return None
    if _tokens(full) == company.tokens or company.mention(_fold(full)):
        return None
    start = len(words) - 1
    while start > 1 and words[start - 1].casefold() in _PARTICLES:
        start -= 1
    return full, words[0], " ".join(words[start:])


def linkedin_profile_url(url: str) -> str:
    """Canonical profile URL, or `""` for anything but a LinkedIn profile."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https"):
        return ""
    if host != "linkedin.com" and not host.endswith(".linkedin.com"):
        return ""
    found = re.match(r"/in/([^/]+)(?:/|$)", parts.path)
    slug = unquote(found[1]) if found else ""
    if not 3 <= len(slug) <= 100 or not all(
        c in "-_" or unicodedata.category(c)[0] in "LMN" for c in slug
    ):
        return ""
    return f"https://www.linkedin.com/in/{quote(slug)}"


class Evidence(NamedTuple):
    role: str = ""  # a decision-maker title held at the company
    lone_role: str = ""  # a title with no company beside it
    names_company: bool = False
    is_employer: bool = False  # as in "Experience: Acme HVAC"
    is_past: bool = False
    is_other: bool = False  # says something else, maybe another employer


def _split_name(title: str) -> tuple[str, list[str]]:
    """Result title -> (name, headline segments)."""
    title = _LINKEDIN_TAIL_RE.sub("", title)
    name, *segments = _SEGMENT_RE.split(title)
    name, *rest = [part.strip() for part in name.split(",")]
    rest = [part for part in rest if part and not _is_credential(part)]
    if rest:  # "Jane Doe, Owner at Acme HVAC"
        segments.insert(0, ", ".join(rest))
    return name, [segment for segment in segments if segment.strip()]


def _clauses(snippet: str) -> list[str]:
    snippet = _OTHER_PEOPLE_RE.split(_fold(snippet), maxsplit=1)[0]
    snippet = _DATE_RANGE_RE.sub(
        lambda m: f"\n{_ENDED if m[1] else _ONGOING}\n", snippet
    )
    snippet = _ELLIPSIS_RE.sub("\u2026\n", snippet)
    clauses = (clause.strip(" ,#*") for clause in _CLAUSE_RE.split(snippet))
    return [clause for clause in clauses if clause]


def _has_ended(clauses: list[str], i: int) -> bool:
    """Whether the job named in clause `i` is followed by a closed date range."""
    for clause in clauses[i + 1 : i + 4]:
        if clause in (_ENDED, _ONGOING):
            return clause == _ENDED
    return False


def _subject_is_person(prefix: str, name: str) -> bool:
    words = _tokens(prefix)
    return words in ([], ["i"], ["he"], ["she"], ["they"]) or (
        set(words) <= set(_tokens(name)) | _HONORIFICS
    )


def _role_before(text: str, name: str, wanted: list[str]) -> str:
    """The title in "<title> at" or "Jane is the <title> of"."""
    text = re.sub(r"(?:\s+(?:at|of|for)(?:\s+the)?|@|[\s,:(])+$", "", " " + text, flags=re.I)
    spoken = re.match(r"(.*?)\b(?:is|am|Im)\s+(.*)$", text)
    if spoken:
        if not _subject_is_person(spoken[1], name):
            return ""
        text = spoken[2]
    return match_role(text, wanted)


def _read(units: list[str], company: Company, wanted: list[str], name: str) -> Evidence:
    """What headline segments or snippet clauses say about the person."""
    roles: dict[int, str] = {}
    companies: list[int] = []
    linked = ""
    is_past = is_other = is_employer = False
    for i, raw in enumerate(units):
        cut_off = bool(_CUT_OFF_RE.search(raw))
        unit = _LABEL_RE.sub("", _CUT_OFF_RE.sub("", raw)).strip()
        found = company.mention(unit)
        around = f"{unit[: found.start]} ; {unit[found.end :]}" if found else unit
        if found and _PAST_RE.search(around):
            is_past = True
            continue
        if cut_off and (
            (found and found.end == len(unit))
            or " ".join(company.tokens).startswith(" ".join(_tokens(unit)))
        ):
            continue  # maybe this company, maybe a longer name: no evidence
        if found:
            before = unit[: found.start]
            if set(_tokens(around)) <= company.places:
                beside = units[max(i - 1, 0) : i] + units[i + 1 : i + 2]
                if any(_PAST_RE.search(text) for text in beside):
                    is_past = True  # "Former Owner - Acme HVAC"
                elif not _has_ended(units, i):
                    companies.append(i)
                    is_employer = is_employer or bool(_LABEL_RE.match(raw))
                continue
            role = _role_before(before, name, wanted)
            if role and not _has_ended(units, i) and not _follows_someone_else(
                units, i, name, company
            ):
                linked = linked or role
                continue
            is_other = True
            continue
        role = match_role(unit, wanted)
        if role:
            roles[i] = role
        else:
            is_other = True
    if not linked:
        linked = next(
            (
                roles[j]
                for i in companies
                for j in (i - 1, i + 1)
                if j in roles
                and not _follows_someone_else(units, min(i, j), name, company)
            ),
            "",
        )
    return Evidence(
        role=linked,
        lone_role=next(iter(roles.values()), ""),
        names_company=bool(companies),
        is_employer=is_employer,
        is_past=is_past,
        is_other=is_other,
    )


def _follows_someone_else(
    units: list[str], i: int, name: str, company: Company
) -> bool:
    """Whether unit `i` comes after another person's name, as "John Roe -
    Owner at Acme HVAC" does on Jane's page. A shared surname is no match."""
    other = parse_name(units[i - 1], company) if i > 0 else None
    if other is None or set(_tokens(other[0])) <= company.places | _REGION:
        return False
    return not set(_tokens(other[1])) & set(_tokens(name))


def match_person(
    result: dict[str, Any], company: Company, wanted: list[str]
) -> dict[str, Any] | None:
    """A person dict when the result clearly shows a decision-maker of
    `company`, else `None`."""
    linkedin_url = linkedin_profile_url(str(result.get("url") or ""))
    raw_name, segments = _split_name(str(result.get("title") or ""))
    parsed = parse_name(raw_name, company)
    if not linkedin_url or parsed is None:
        return None
    full, first, last = parsed

    headline_text = _fold(" | ".join(segments))
    if _PAST_RE.search(_without_company(headline_text, company)):
        return None
    clauses = _clauses(str(result.get("snippet") or ""))
    headline = _read([_fold(s) for s in segments], company, wanted, full)
    snippet = _read(clauses, company, wanted, full)
    if snippet.is_past:
        return None

    role = headline.role
    if not role and not headline.is_other:
        if headline.lone_role and not headline.names_company:
            # A bare company name in the snippet may be a client.
            role = headline.lone_role if snippet.is_employer or snippet.role else ""
        else:
            role = snippet.role
    if not role or not company.is_confirmed_by(headline_text + "\n" + "\n".join(clauses)):
        return None
    return enrich_person(
        source_provider=DecisionMakerFinder.name,
        full_name=full,
        first_name=first,
        last_name=last,
        title=role,
        linkedin_url=linkedin_url,
        confidence=CONFIDENCE,
    )


def _without_company(text: str, company: Company) -> str:
    found = company.mention(text)
    return f"{text[: found.start]} ; {text[found.end :]}" if found else text


def build_query(company_name: str, location: str, titles: list[str]) -> str:
    """`"Acme HVAC" Austin, TX Owner Founder CEO`"""
    words = company_name.replace('"', " ").split()
    while len(words) > 1 and (not _tokens(words[-1]) or set(_tokens(words[-1])) <= _LEGAL | {"and"}):
        words = words[:-1]
    place = ", ".join(part.strip() for part in location.split(",")[:2] if part.strip())
    wanted = " ".join(titles[:3]) or "Owner Founder CEO"
    return " ".join(
        [f'"{" ".join(words).rstrip(",")}"', f"{place} {wanted}".replace('"', " ").strip()]
    )


class DecisionMakerFinder:
    name = "web_search"

    def __init__(self, env: Any) -> None:
        self._env = env

    def is_configured(self) -> bool:
        return any_configured(self._env)

    async def find_people(self, input: dict[str, Any]) -> list[dict[str, Any]]:
        company_name = str(input.get("company_name") or "")
        location = str(input.get("location") or "")
        titles = [str(t).strip() for t in (input.get("titles") or []) if t and str(t).strip()]
        company = Company(company_name, location, str(input.get("domain") or ""))
        # No result could pass the checks, so do not pay for a search.
        if not self.is_configured() or not company.can_be_confirmed():
            return []
        _, results = await web_search(
            self._env,
            build_query(company_name, location, titles),
            limit=10,
            site=LINKEDIN_PROFILES,
        )
        people: list[dict[str, Any]] = []
        seen: set[str] = set()
        for result in results:
            person = match_person(result, company, titles)
            if person is None:
                continue
            key = (person["linkedin_url"].casefold(), person["full_name"].casefold())
            if not (key[0] in seen or key[1] in seen):
                people.append(person)
            seen.update(key)
        return people[:MAX_PEOPLE]
