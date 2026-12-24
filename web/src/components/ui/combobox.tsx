import * as React from "react";
import { Check, ChevronsUpDown, Plus, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  Command,
  CommandEmpty,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";

export type ComboOption = {
  value: string;
  label: string;
  /** Secondary text shown to the right (e.g. a code or count). Also searched. */
  hint?: string;
};

const MAX_RENDERED = 150;

const triggerClass =
  "flex min-h-10 w-full items-center justify-between gap-2 border border-line bg-panel px-3 py-2 text-left text-sm text-ink outline-none transition focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent/20 disabled:cursor-not-allowed disabled:opacity-50";

function fold(text: string): string {
  return text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
}

/** Prefix matches first, then substring matches; original order otherwise.
 *  Capped so huge lists (thousands of cities) stay fast. */
function filterOptions(options: ComboOption[], query: string): ComboOption[] {
  const q = fold(query.trim());
  if (!q) return options.slice(0, MAX_RENDERED);
  const prefix: ComboOption[] = [];
  const contains: ComboOption[] = [];
  for (const opt of options) {
    const label = fold(opt.label);
    if (label.startsWith(q)) prefix.push(opt);
    else if (label.includes(q) || fold(opt.hint ?? "").includes(q) || fold(opt.value) === q)
      contains.push(opt);
    if (prefix.length >= MAX_RENDERED) break;
  }
  return [...prefix, ...contains].slice(0, MAX_RENDERED);
}

type ComboboxProps = {
  id?: string;
  value: string;
  onChange: (value: string) => void;
  options: ComboOption[];
  placeholder?: string;
  searchPlaceholder?: string;
  emptyText?: string;
  /** When set, an extra first item clears the value, labelled with this text. */
  clearLabel?: string;
  disabled?: boolean;
  loading?: boolean;
  className?: string;
  /** Label for a value that isn't in `options` (e.g. a stored legacy value). */
  fallbackLabel?: string;
};

export function Combobox({
  id,
  value,
  onChange,
  options,
  placeholder = "Select…",
  searchPlaceholder = "Search…",
  emptyText = "No matches.",
  clearLabel,
  disabled,
  loading,
  className,
  fallbackLabel,
}: ComboboxProps) {
  const [open, setOpen] = React.useState(false);
  const [query, setQuery] = React.useState("");
  const selected = options.find((o) => o.value === value);
  const shown = React.useMemo(() => filterOptions(options, query), [options, query]);

  function pick(next: string) {
    onChange(next);
    setOpen(false);
    setQuery("");
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          id={id}
          type="button"
          role="combobox"
          aria-expanded={open}
          disabled={disabled}
          className={cn(triggerClass, className)}
        >
          <span className={cn("truncate", !value && "text-ink/40")}>
            {selected?.label ?? (value ? fallbackLabel ?? value : placeholder)}
          </span>
          <ChevronsUpDown className="h-4 w-4 shrink-0 text-ink/40" aria-hidden />
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-[var(--radix-popover-trigger-width)] min-w-56 p-0">
        <Command shouldFilter={false}>
          <CommandInput
            value={query}
            onValueChange={setQuery}
            placeholder={searchPlaceholder}
          />
          <CommandList>
            <CommandEmpty>{loading ? "Loading…" : emptyText}</CommandEmpty>
            {clearLabel && !query ? (
              <CommandItem value="__clear__" onSelect={() => pick("")}>
                <Check className={cn("h-4 w-4", value ? "opacity-0" : "opacity-100")} />
                <span className="text-ink/60">{clearLabel}</span>
              </CommandItem>
            ) : null}
            {shown.map((opt) => (
              <CommandItem key={opt.value} value={opt.value} onSelect={() => pick(opt.value)}>
                <Check
                  className={cn("h-4 w-4", opt.value === value ? "opacity-100" : "opacity-0")}
                />
                <span className="truncate">{opt.label}</span>
                {opt.hint ? (
                  <span className="ml-auto font-mono text-xs text-ink/40">{opt.hint}</span>
                ) : null}
              </CommandItem>
            ))}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}

type MultiComboboxProps = {
  id?: string;
  values: string[];
  onChange: (values: string[]) => void;
  options: ComboOption[];
  placeholder?: string;
  searchPlaceholder?: string;
  emptyText?: string;
  /** Maximum number of selections. */
  max?: number;
  /** Allow adding free text that isn't in `options`; returns the new value. */
  onCreate?: (text: string) => string | null;
  /** Chip label for a value (defaults to its option label, then the value). */
  renderValue?: (value: string) => string;
  disabled?: boolean;
  loading?: boolean;
  className?: string;
};

export function MultiCombobox({
  id,
  values,
  onChange,
  options,
  placeholder = "Add…",
  searchPlaceholder = "Search…",
  emptyText = "No matches.",
  max,
  onCreate,
  renderValue,
  disabled,
  loading,
  className,
}: MultiComboboxProps) {
  const [open, setOpen] = React.useState(false);
  const [query, setQuery] = React.useState("");
  const shown = React.useMemo(() => filterOptions(options, query), [options, query]);
  const selected = React.useMemo(() => new Set(values.map(fold)), [values]);
  const full = max !== undefined && values.length >= max;
  const trimmed = query.trim();
  const exact = trimmed
    ? options.some((o) => fold(o.label) === fold(trimmed))
    : true;

  const labelFor = (value: string) =>
    renderValue?.(value) ?? options.find((o) => o.value === value)?.label ?? value;

  function isSelected(value: string) {
    return selected.has(fold(value));
  }

  function toggle(value: string) {
    if (isSelected(value)) onChange(values.filter((v) => fold(v) !== fold(value)));
    else if (!full) onChange([...values, value]);
  }

  function create() {
    if (!onCreate || full || !trimmed) return;
    const value = onCreate(trimmed);
    if (value && !isSelected(value)) onChange([...values, value]);
    setQuery("");
  }

  return (
    <div className={cn("space-y-2", className)}>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <button
            id={id}
            type="button"
            role="combobox"
            aria-expanded={open}
            disabled={disabled}
            className={triggerClass}
          >
            <span className={cn("truncate", values.length === 0 && "text-ink/40")}>
              {values.length === 0
                ? placeholder
                : `${values.length} selected${max !== undefined ? ` of ${max}` : ""}`}
            </span>
            <ChevronsUpDown className="h-4 w-4 shrink-0 text-ink/40" aria-hidden />
          </button>
        </PopoverTrigger>
        <PopoverContent className="w-[var(--radix-popover-trigger-width)] min-w-56 p-0">
          <Command shouldFilter={false}>
            <CommandInput
              value={query}
              onValueChange={setQuery}
              placeholder={searchPlaceholder}
              onKeyDown={(e) => {
                if (e.key === "Enter" && onCreate && !exact && shown.length === 0) {
                  e.preventDefault();
                  create();
                }
              }}
            />
            <CommandList>
              {!onCreate || !trimmed ? (
                <CommandEmpty>{loading ? "Loading…" : emptyText}</CommandEmpty>
              ) : null}
              {shown.map((opt) => {
                const isOn = isSelected(opt.value);
                return (
                  <CommandItem
                    key={opt.value}
                    value={opt.value}
                    disabled={!isOn && full}
                    onSelect={() => toggle(opt.value)}
                  >
                    <Check className={cn("h-4 w-4", isOn ? "opacity-100" : "opacity-0")} />
                    <span className="truncate">{opt.label}</span>
                    {opt.hint ? (
                      <span className="ml-auto truncate text-xs text-ink/40">{opt.hint}</span>
                    ) : null}
                  </CommandItem>
                );
              })}
              {onCreate && trimmed && !exact ? (
                <CommandItem value="__create__" disabled={full} onSelect={create}>
                  <Plus className="h-4 w-4" />
                  <span className="truncate">Add “{trimmed}”</span>
                </CommandItem>
              ) : null}
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
      {values.length ? (
        <div className="flex flex-wrap gap-1.5">
          {values.map((value) => (
            <span
              key={value}
              className="inline-flex items-center gap-1 border border-line bg-surface px-2 py-0.5 text-xs text-ink"
            >
              {labelFor(value)}
              <button
                type="button"
                className="text-ink/40 hover:text-danger"
                aria-label={`Remove ${labelFor(value)}`}
                disabled={disabled}
                onClick={() => onChange(values.filter((v) => v !== value))}
              >
                <X className="h-3 w-3" />
              </button>
            </span>
          ))}
        </div>
      ) : null}
    </div>
  );
}
