import { useEffect, useId } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Profile } from "@/lib/types";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { wrapSelectTrigger } from "@/features/phone/wrap";
import { cn } from "@/lib/utils";

/** Radix Select cannot use an empty string; map it only inside this control. */
const EMPTY_VALUE = "__empty__";

type Props = {
  value: string;
  onChange: (profileId: string) => void;
  className?: string;
  label?: string;
  /** When true, do not auto-select the first profile; empty value is valid. */
  allowEmpty?: boolean;
  /** Label for the empty option when allowEmpty is true. */
  emptyLabel?: string;
  id?: string;
};

export function ProfileSelect({
  value,
  onChange,
  className,
  label = "Profile",
  allowEmpty = false,
  emptyLabel = "All profiles",
  id,
}: Props) {
  const autoId = useId();
  const selectId = id ?? autoId;
  const profilesQuery = useQuery({
    queryKey: ["profiles"],
    queryFn: async () => {
      const res = await api.get<{ ok: boolean; profiles: Profile[] }>("/api/profiles");
      return Array.isArray(res.profiles) ? res.profiles : [];
    },
  });

  const profiles = profilesQuery.data ?? [];
  const error =
    profilesQuery.error instanceof Error
      ? profilesQuery.error.message
      : profilesQuery.isError
        ? "Failed to load profiles"
        : null;

  useEffect(() => {
    if (allowEmpty || value) return;
    const first = profiles[0]?.id;
    if (first) onChange(first);
  }, [allowEmpty, profiles, value, onChange]);

  const emptyText = allowEmpty ? emptyLabel : "Select a profile…";

  return (
    <div className={cn("space-y-1.5", className)}>
      <Label htmlFor={selectId}>{label}</Label>
      <Select
        value={value || EMPTY_VALUE}
        onValueChange={(next) => onChange(next === EMPTY_VALUE ? "" : next)}
      >
        <SelectTrigger id={selectId} className={wrapSelectTrigger}>
          <SelectValue placeholder={emptyText} />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={EMPTY_VALUE}>{emptyText}</SelectItem>
          {profiles.map((p) => (
            <SelectItem key={p.id} value={p.id}>
              {p.name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {error ? <p className="text-sm text-destructive">{error}</p> : null}
    </div>
  );
}
