import { useMemo } from "react";
import { Combobox, MultiCombobox, type ComboOption } from "@/components/ui/combobox";
import {
  MAX_CITIES,
  cityKey,
  intlCountryName,
  parseCityKey,
  useCountries,
  useCountryData,
  type CityPick,
} from "./geo";

export function CountrySelect({
  id,
  value,
  onChange,
  disabled,
}: {
  id?: string;
  value: string;
  onChange: (code: string) => void;
  disabled?: boolean;
}) {
  const countries = useCountries();
  const options = useMemo<ComboOption[]>(
    () => (countries.data ?? []).map((c) => ({ value: c.code, label: c.name, hint: c.code })),
    [countries.data],
  );
  return (
    <Combobox
      id={id}
      value={value}
      onChange={onChange}
      options={options}
      loading={countries.isPending}
      placeholder="Select a country"
      searchPlaceholder="Search countries…"
      fallbackLabel={intlCountryName(value)}
      disabled={disabled}
    />
  );
}

export function StateMultiSelect({
  id,
  country,
  values,
  onChange,
  disabled,
}: {
  id?: string;
  country: string;
  values: string[];
  onChange: (names: string[]) => void;
  disabled?: boolean;
}) {
  const data = useCountryData(country);
  const options = useMemo<ComboOption[]>(
    () => (data.data?.states ?? []).map((s) => ({ value: s.name, label: s.name })),
    [data.data],
  );
  return (
    <MultiCombobox
      id={id}
      values={values}
      onChange={onChange}
      options={options}
      loading={data.isPending}
      placeholder={country ? "All states / regions" : "Pick a country first"}
      searchPlaceholder="Search states…"
      emptyText="No states listed for this country."
      disabled={disabled || !country}
    />
  );
}

export function CityMultiSelect({
  id,
  country,
  states,
  values,
  onChange,
  disabled,
}: {
  id?: string;
  country: string;
  /** Selected state names; cities are limited to these when non-empty. */
  states: string[];
  values: CityPick[];
  onChange: (cities: CityPick[]) => void;
  disabled?: boolean;
}) {
  const data = useCountryData(country);
  const options = useMemo<ComboOption[]>(() => {
    const geo = data.data;
    if (!geo) return [];
    const nameByCode = new Map(geo.states.map((s) => [s.code, s.name]));
    const wanted = new Set(states);
    return geo.cities
      .map((c) => ({ name: c.name, state: nameByCode.get(c.state) ?? "" }))
      .filter((c) => wanted.size === 0 || wanted.has(c.state))
      .map((c) => ({ value: cityKey(c), label: c.name, hint: c.state }));
  }, [data.data, states]);

  const keys = values.map(cityKey);
  return (
    <div className="space-y-1.5">
      <MultiCombobox
        id={id}
        values={keys}
        onChange={(next) => onChange(next.map(parseCityKey))}
        options={options}
        loading={data.isPending}
        max={MAX_CITIES}
        placeholder={
          !country
            ? "Pick a country first"
            : states.length
              ? "Cities in the selected states"
              : "Any city in the country"
        }
        searchPlaceholder="Search, or type a town to add it…"
        emptyText="No matching cities."
        onCreate={(text) => cityKey({ name: text, state: "" })}
        renderValue={(key) => {
          const c = parseCityKey(key);
          return c.state ? `${c.name}, ${c.state}` : c.name;
        }}
        disabled={disabled || !country}
      />
      <p className="text-xs text-muted-foreground">
        Up to {MAX_CITIES} cities. Each city is searched on its own. Leave empty to
        search the selected states as a whole.
      </p>
    </div>
  );
}
