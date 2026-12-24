import { useMemo } from "react";
import { MultiCombobox, type ComboOption } from "@/components/ui/combobox";
import { NICHES, normalizeNicheName } from "@/features/leads/niches";

function fold(text: string): string {
  return text.trim().replace(/\s+/g, " ").toLowerCase();
}

export function NichePicker({
  id,
  values,
  onChange,
  suggested,
  disabled,
  className,
}: {
  id?: string;
  values: string[];
  onChange: (values: string[]) => void;
  suggested?: string[];
  disabled?: boolean;
  className?: string;
}) {
  const options = useMemo<ComboOption[]>(() => {
    const seen = new Set<string>();
    const rows: ComboOption[] = [];
    for (const raw of suggested ?? []) {
      const name = normalizeNicheName(raw);
      if (!name) continue;
      const key = fold(name);
      if (seen.has(key)) continue;
      seen.add(key);
      const known = NICHES.find((niche) => fold(niche.name) === key);
      rows.push({
        value: known?.name ?? name,
        label: known?.name ?? name,
        hint: known?.group ?? "Suggested",
      });
    }
    for (const niche of NICHES) {
      const key = fold(niche.name);
      if (seen.has(key)) continue;
      seen.add(key);
      rows.push({ value: niche.name, label: niche.name, hint: niche.group });
    }
    return rows;
  }, [suggested]);

  return (
    <MultiCombobox
      id={id}
      values={values}
      onChange={onChange}
      options={options}
      max={5}
      placeholder="Pick industries or niches"
      searchPlaceholder="Search, or type your own…"
      emptyText="No matching niches."
      onCreate={(text) => {
        const collapsed = text.trim().replace(/\s+/g, " ");
        if (collapsed.length > 120) return { error: "Use 120 characters or fewer." };
        const name = normalizeNicheName(text);
        if (!name) return null;
        if (values.some((value) => fold(value) === fold(name))) return null;
        const known = NICHES.find((niche) => fold(niche.name) === fold(name));
        return known?.name ?? name;
      }}
      disabled={disabled}
      className={className}
    />
  );
}
