import { useQuery } from "@tanstack/react-query";

/** Static GeoNames-derived data served from `web/public/geo/` (see
 *  `scripts/build_geo.py`). Fetched lazily and cached for the session. */
export type GeoCountry = { code: string; name: string };
export type GeoState = { code: string; name: string };
/** `state` is the admin1 code ("" when unknown). */
export type GeoCity = { name: string; state: string };
export type GeoCountryData = { states: GeoState[]; cities: GeoCity[] };

/** A picked city: `state` is the state NAME ("" for free-text towns). */
export type CityPick = { name: string; state: string };

export const MAX_CITIES = 10;

const base = import.meta.env.BASE_URL.replace(/\/$/, "");

async function fetchJson<T>(path: string): Promise<T> {
  const res = await fetch(`${base}${path}`);
  if (!res.ok) throw new Error(`Failed to load ${path}`);
  return (await res.json()) as T;
}

const forever = { staleTime: Infinity, gcTime: Infinity, retry: 1 } as const;

export function useCountries() {
  return useQuery({
    queryKey: ["geo", "countries"],
    queryFn: () => fetchJson<GeoCountry[]>("/geo/countries.json"),
    ...forever,
  });
}

export function useCountryData(code: string) {
  const cc = code.trim().toUpperCase();
  return useQuery({
    queryKey: ["geo", "country", cc],
    queryFn: () => fetchJson<GeoCountryData>(`/geo/${cc}.json`),
    enabled: /^[A-Z]{2}$/.test(cc),
    ...forever,
  });
}

let displayNames: Intl.DisplayNames | null | undefined;

/** Country name for an ISO-2 code via `Intl.DisplayNames` (fallback when
 *  `countries.json` hasn't loaded or lacks the code). */
export function intlCountryName(code: string): string {
  if (displayNames === undefined) {
    try {
      displayNames = new Intl.DisplayNames(["en"], { type: "region" });
    } catch {
      displayNames = null;
    }
  }
  if (!displayNames || !/^[A-Za-z]{2}$/.test(code)) return code;
  try {
    return displayNames.of(code.toUpperCase()) ?? code;
  } catch {
    return code;
  }
}

export function cityKey(city: CityPick): string {
  return `${city.name}\u0000${city.state}`;
}

export function parseCityKey(key: string): CityPick {
  const [name, state = ""] = key.split("\u0000");
  return { name, state };
}

/** Drop picked cities whose state is no longer selected. Free-text towns
 *  (no state) and every city when no state is selected are kept. */
export function pruneCities(cities: CityPick[], states: string[]): CityPick[] {
  if (states.length === 0) return cities;
  const keep = new Set(states);
  return cities.filter((c) => !c.state || keep.has(c.state));
}
