#!/usr/bin/env python3
"""Build the static country/state/city dataset from GeoNames.

Data source: GeoNames (https://www.geonames.org), licensed CC-BY 4.0.

Downloads `countryInfo.txt`, `admin1CodesASCII.txt` and `cities5000.zip`
(populated places with population >= 5,000) and writes:

- `web/public/geo/countries.json`  -> [{"code", "name"}] sorted by name
- `web/public/geo/<CC>.json`       -> {"states": [{"code", "name"}],
                                       "cities": [{"name", "state"}]}
  where a city's `state` is the admin1 `code` (empty when unknown).
  Cities are de-duplicated per (name, state) and sorted by population
  desc, then name.
- `src/neocortex/scout/geo_countries.py` -> ISO-2 -> country name dict

The downloads are treated as untrusted data: they are only parsed as
tab-separated text, never executed. Usage:

    python3 -I scripts/build_geo.py [--cache DIR] [--offline]
"""

from __future__ import annotations

import argparse
import io
import json
import re
import tempfile
import urllib.request
import zipfile
from pathlib import Path

BASE_URL = "https://download.geonames.org/export/dump/"
FILES = ("countryInfo.txt", "admin1CodesASCII.txt", "cities5000.zip")
ROOT = Path(__file__).resolve().parent.parent
GEO_OUT = ROOT / "web" / "public" / "geo"
PY_OUT = ROOT / "src" / "neocortex" / "scout" / "geo_countries.py"
_CC_RE = re.compile(r"^[A-Z]{2}$")


def _clean(value: str) -> str:
    # Strip control characters; keep the visible text as-is.
    return "".join(ch for ch in value if ch.isprintable()).strip()


def download(cache: Path, offline: bool) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        target = cache / name
        if target.exists() and target.stat().st_size > 0:
            continue
        if offline:
            raise SystemExit(f"missing {target} (offline mode)")
        print(f"downloading {name}")
        with urllib.request.urlopen(BASE_URL + name, timeout=120) as resp:
            target.write_bytes(resp.read())


def parse_countries(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) < 5:
            continue
        code, name = cols[0].strip(), _clean(cols[4])
        if _CC_RE.match(code) and name:
            out[code] = name
    return out


def parse_admin1(path: Path) -> dict[str, dict[str, str]]:
    """-> {CC: {admin1_code: name}}"""
    out: dict[str, dict[str, str]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        cols = line.split("\t")
        if len(cols) < 2 or "." not in cols[0]:
            continue
        cc, _, code = cols[0].partition(".")
        name = _clean(cols[1])
        if _CC_RE.match(cc) and code and name:
            out.setdefault(cc, {})[_clean(code)] = name
    return out


def parse_cities(path: Path) -> dict[str, list[tuple[int, str, str]]]:
    """-> {CC: [(population, name, admin1_code)]}"""
    out: dict[str, list[tuple[int, str, str]]] = {}
    with zipfile.ZipFile(path) as zf:
        member = next(n for n in zf.namelist() if n.endswith(".txt"))
        with zf.open(member) as raw:
            for line in io.TextIOWrapper(raw, encoding="utf-8"):
                cols = line.rstrip("\n").split("\t")
                if len(cols) < 15:
                    continue
                name, cc, admin1 = _clean(cols[1]), cols[8].strip(), _clean(cols[10])
                try:
                    pop = int(cols[14] or 0)
                except ValueError:
                    pop = 0
                if name and _CC_RE.match(cc):
                    out.setdefault(cc, []).append((pop, name, admin1))
    return out


def _dump(path: Path, data: object) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def build(cache: Path) -> None:
    countries = parse_countries(cache / "countryInfo.txt")
    admin1 = parse_admin1(cache / "admin1CodesASCII.txt")
    cities = parse_cities(cache / "cities5000.zip")

    GEO_OUT.mkdir(parents=True, exist_ok=True)
    for old in GEO_OUT.glob("*.json"):
        old.unlink()

    ordered = sorted(countries.items(), key=lambda kv: (kv[1].casefold(), kv[0]))
    _dump(GEO_OUT / "countries.json", [{"code": c, "name": n} for c, n in ordered])

    for cc, _name in ordered:
        states_map = admin1.get(cc, {})
        states = sorted(
            ({"code": code, "name": name} for code, name in states_map.items()),
            key=lambda s: (s["name"].casefold(), s["code"]),
        )
        seen: set[tuple[str, str]] = set()
        city_rows = []
        for pop, name, code in sorted(
            cities.get(cc, []), key=lambda r: (-r[0], r[1].casefold())
        ):
            state = code if code in states_map else ""
            key = (name.casefold(), state)
            if key in seen:
                continue
            seen.add(key)
            city_rows.append({"name": name, "state": state})
        _dump(GEO_OUT / f"{cc}.json", {"states": states, "cities": city_rows})

    lines = [
        '"""ISO 3166-1 alpha-2 -> country name.',
        "",
        "GENERATED by scripts/build_geo.py from GeoNames countryInfo.txt",
        "(https://www.geonames.org, CC-BY 4.0). Do not edit by hand.",
        '"""',
        "",
        "COUNTRIES: dict[str, str] = {",
    ]
    for cc in sorted(countries):
        lines.append(f"    {cc!r}: {countries[cc]!r},")
    lines.append("}")
    PY_OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"wrote {len(ordered)} countries to {GEO_OUT} and {PY_OUT}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", type=Path, default=Path(tempfile.gettempdir()) / "geonames")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    download(args.cache, args.offline)
    build(args.cache)


if __name__ == "__main__":
    main()
