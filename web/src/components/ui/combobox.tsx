import * as React from "react";
import { Check, ChevronsUpDown, Plus, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { useIsPhone } from "@/lib/useIsPhone";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  Command,
  CommandEmpty,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { Button } from "@/components/ui/button";
import { fieldTitle, PhoneFullscreen } from "@/components/ui/phone-panel";
import { useTapGesture } from "@/components/ui/tap-open";

export type ComboOption = {
  value: string;
  label: string;
  /** Secondary text shown to the right (e.g. a code or count). Also searched. */
  hint?: string;
};

const MAX_RENDERED = 300;

const triggerClass =
  "flex min-h-10 w-full items-center justify-between gap-2 border border-line bg-panel px-3 py-2 text-left text-sm text-ink outline-none transition focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent/20 disabled:cursor-not-allowed disabled:opacity-50 max-sm:active:bg-surface";

function fold(text: string): string {
  return text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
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

function useTriggerTap(onTap: () => void) {
  const tap = useTapGesture();
  return {
    onPointerDown: tap.onPointerDown,
    onPointerMove: tap.onPointerMove,
    onPointerUp: tap.onPointerUp,
    onPointerCancel: tap.onPointerCancel,
    onClick: (event: React.MouseEvent) => {
      if (tap.consumeDrag()) {
        event.preventDefault();
        event.stopPropagation();
        return;
      }
      onTap();
    },
  };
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
  const phone = useIsPhone();
  const [open, setOpen] = React.useState(false);
  const [query, setQuery] = React.useState("");
  const triggerRef = React.useRef<HTMLButtonElement>(null);
  const selected = options.find((o) => o.value === value);
  const shown = React.useMemo(() => filterOptions(options, query), [options, query]);
  const title = fieldTitle(id, placeholder);
  const phoneTap = useTriggerTap(() => setOpen(true));

  function pick(next: string) {
    onChange(next);
    setOpen(false);
    setQuery("");
  }

  function handleOpen(next: boolean) {
    setOpen(next);
    if (!next) setQuery("");
  }

  const list = (
    <Command shouldFilter={false} className={phone ? "min-h-0 flex-1" : undefined}>
      <CommandInput
        value={query}
        onValueChange={setQuery}
        placeholder={searchPlaceholder}
      />
      <CommandList className={phone ? "max-h-none min-h-0 flex-1" : undefined}>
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
            <span className="truncate max-sm:min-w-0 max-sm:whitespace-normal max-sm:break-words">{opt.label}</span>
            {opt.hint ? (
              <span className="ml-auto font-mono text-xs text-ink/40">{opt.hint}</span>
            ) : null}
          </CommandItem>
        ))}
      </CommandList>
    </Command>
  );

  const triggerInner = (
    <>
      <span className={cn("truncate", !value && "text-ink/40")}>
        {selected?.label ?? (value ? fallbackLabel ?? value : placeholder)}
      </span>
      <ChevronsUpDown className="h-4 w-4 shrink-0 text-ink/40" aria-hidden />
    </>
  );

  if (phone) {
    return (
      <>
        <button
          ref={triggerRef}
          id={id}
          type="button"
          role="combobox"
          aria-expanded={open}
          disabled={disabled}
          className={cn(triggerClass, className)}
          {...phoneTap}
        >
          {triggerInner}
        </button>
        <PhoneFullscreen
          open={open}
          onOpenChange={handleOpen}
          title={title}
          returnFocusRef={triggerRef}
        >
          {list}
        </PhoneFullscreen>
      </>
    );
  }

  return (
    <Popover open={open} onOpenChange={handleOpen}>
      <PopoverTrigger asChild>
        <button
          id={id}
          type="button"
          role="combobox"
          aria-expanded={open}
          disabled={disabled}
          className={cn(triggerClass, className)}
        >
          {triggerInner}
        </button>
      </PopoverTrigger>
      <PopoverContent
        className="w-[var(--radix-popover-trigger-width)] min-w-56 p-0"
        onOpenAutoFocus={(event) => {
          if (window.matchMedia("(pointer: coarse)").matches) event.preventDefault();
        }}
      >
        {list}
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
  onCreate?: (text: string) => string | { error: string } | null;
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
  const phone = useIsPhone();
  const [open, setOpen] = React.useState(false);
  const [query, setQuery] = React.useState("");
  const [createError, setCreateError] = React.useState("");
  const triggerRef = React.useRef<HTMLButtonElement>(null);
  const shown = React.useMemo(() => filterOptions(options, query), [options, query]);
  const selected = React.useMemo(() => new Set(values.map(fold)), [values]);
  const full = max !== undefined && values.length >= max;
  const trimmed = query.trim();
  const exact = trimmed
    ? options.some((o) => fold(o.label) === fold(trimmed))
    : true;
  const title = fieldTitle(id, placeholder);
  const phoneTap = useTriggerTap(() => setOpen(true));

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
    if (value && typeof value === "object") {
      setCreateError(value.error);
      return;
    }
    if (value && !isSelected(value)) onChange([...values, value]);
    setQuery("");
    setCreateError("");
  }

  function handleOpen(next: boolean) {
    setOpen(next);
    if (!next) {
      setQuery("");
      setCreateError("");
    }
  }

  const chips = values.length ? (
    <div className="flex flex-wrap gap-1.5">
      {values.map((value) => (
        <span
          key={value}
          className="inline-flex items-center gap-1 border border-line bg-surface px-2 py-0.5 text-xs text-ink"
        >
          {labelFor(value)}
          <button
            type="button"
            className="relative text-ink/40 hover:text-danger max-sm:flex max-sm:size-10 max-sm:items-center max-sm:justify-center"
            aria-label={`Remove ${labelFor(value)}`}
            disabled={disabled}
            onClick={() => onChange(values.filter((v) => v !== value))}
          >
            <X className="h-3 w-3" />
          </button>
        </span>
      ))}
    </div>
  ) : null;

  const list = (
    <Command shouldFilter={false} className={phone ? "min-h-0 flex-1" : undefined}>
      <CommandInput
        value={query}
        onValueChange={(next) => {
          setQuery(next);
          if (createError) setCreateError("");
        }}
        placeholder={searchPlaceholder}
        aria-invalid={createError ? true : undefined}
        aria-describedby={createError ? `${id ?? "combo"}-create-error` : undefined}
        onKeyDown={(e) => {
          if (e.key === "Enter" && onCreate && !exact && shown.length === 0) {
            e.preventDefault();
            create();
          }
        }}
      />
      {createError ? (
        <p
          id={`${id ?? "combo"}-create-error`}
          role="alert"
          className="px-3 py-1.5 text-sm text-danger"
        >
          {createError}
        </p>
      ) : null}
      <CommandList className={phone ? "max-h-none min-h-0 flex-1" : undefined}>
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
              <span className="truncate max-sm:min-w-0 max-sm:whitespace-normal max-sm:break-words">{opt.label}</span>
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
  );

  const triggerInner = (
    <>
      <span className={cn("truncate", values.length === 0 && "text-ink/40")}>
        {values.length === 0
          ? placeholder
          : `${values.length} selected${max !== undefined ? ` of ${max}` : ""}`}
      </span>
      <ChevronsUpDown className="h-4 w-4 shrink-0 text-ink/40" aria-hidden />
    </>
  );

  return (
    <div className={cn("space-y-2", className)}>
      {phone ? (
        <>
          <button
            ref={triggerRef}
            id={id}
            type="button"
            role="combobox"
            aria-expanded={open}
            disabled={disabled}
            className={triggerClass}
            {...phoneTap}
          >
            {triggerInner}
          </button>
          <PhoneFullscreen
            open={open}
            onOpenChange={handleOpen}
            title={title}
            returnFocusRef={triggerRef}
            footer={
              <div className="space-y-2">
                {chips ? <div className="max-h-32 overflow-y-auto">{chips}</div> : null}
                <Button type="button" className="w-full" onClick={() => handleOpen(false)}>
                  Done
                </Button>
              </div>
            }
          >
            {list}
          </PhoneFullscreen>
        </>
      ) : (
        <Popover open={open} onOpenChange={handleOpen}>
          <PopoverTrigger asChild>
            <button
              id={id}
              type="button"
              role="combobox"
              aria-expanded={open}
              disabled={disabled}
              className={triggerClass}
            >
              {triggerInner}
            </button>
          </PopoverTrigger>
          <PopoverContent
            className="w-[var(--radix-popover-trigger-width)] min-w-56 p-0"
            onOpenAutoFocus={(event) => {
              if (window.matchMedia("(pointer: coarse)").matches) event.preventDefault();
            }}
          >
            {list}
          </PopoverContent>
        </Popover>
      )}
      {phone && open ? null : chips}
    </div>
  );
}
