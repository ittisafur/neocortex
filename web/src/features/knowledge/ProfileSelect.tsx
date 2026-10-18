import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Profile } from "@/lib/types";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

type Props = {
  value: string;
  onChange: (profileId: string) => void;
  className?: string;
  label?: string;
};

export function ProfileSelect({ value, onChange, className, label = "Profile" }: Props) {
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void api
      .get<{ ok: boolean; profiles: Profile[] }>("/api/profiles")
      .then((res) => {
        const list = Array.isArray(res.profiles) ? res.profiles : [];
        setProfiles(list);
        if (!value && list[0]?.id) {
          onChange(list[0].id);
        }
      })
      .catch((err: unknown) =>
        setError(err instanceof Error ? err.message : "Failed to load profiles"),
      );
    // intentionally mount-only; parent owns value
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className={cn("space-y-1.5", className)}>
      <Label htmlFor="profile-select">{label}</Label>
      <select
        id="profile-select"
        className="flex h-10 w-full border border-line bg-panel px-3 text-sm text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent/20"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
        <option value="">Select a profile…</option>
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
