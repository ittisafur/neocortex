import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Profile } from "@/lib/types";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

type Props = {
  value: string;
  onChange: (profileId: string) => void;
  className?: string;
  label?: string;
  /** When true, do not auto-select the first profile; empty value is valid. */
  allowEmpty?: boolean;
  /** Label for the empty option when allowEmpty is true. */
  emptyLabel?: string;
};

export function ProfileSelect({
  value,
  onChange,
  className,
  label = "Profile",
  allowEmpty = false,
  emptyLabel = "All profiles",
}: Props) {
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

  return (
    <div className={cn("space-y-1.5", className)}>
      <Label htmlFor="profile-select">{label}</Label>
      <select
        id="profile-select"
        className="flex h-10 w-full border border-line bg-panel px-3 text-sm text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent/20"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
        <option value="">{allowEmpty ? emptyLabel : "Select a profile…"}</option>
        {profiles.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
      {error ? <p className="text-sm text-danger">{error}</p> : null}
    </div>
  );
}
