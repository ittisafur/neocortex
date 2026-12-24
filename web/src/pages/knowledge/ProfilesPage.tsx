import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { ListSkeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { errMessage } from "@/features/voice/err";
import { PageHeader } from "@/features/knowledge/PageHeader";
import { DemoUnavailable } from "@/components/DemoUnavailable";
import { api } from "@/lib/api";
import { useIsDemo } from "@/lib/useCurrentUser";
import { PROFILE_KIND_LABELS, type Profile, type ProfileKind } from "@/lib/types";

export function ProfilesPage() {
  const qc = useQueryClient();
  const isDemo = useIsDemo();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<ProfileKind>("freelancer");
  const [description, setDescription] = useState("");
  const [websiteUrl, setWebsiteUrl] = useState("");

  const profilesQuery = useQuery({
    queryKey: ["profiles"],
    queryFn: async () => {
      const res = await api.get<{ ok: boolean; profiles: Profile[] }>("/api/profiles");
      return res.profiles ?? [];
    },
  });

  const createProfile = useMutation({
    mutationFn: (body: {
      name: string;
      kind: ProfileKind;
      description: string;
      website_url: string;
    }) =>
      api.post("/api/profiles", body),
    onSuccess: () => {
      setName("");
      setKind("freelancer");
      setDescription("");
      setWebsiteUrl("");
      void qc.invalidateQueries({ queryKey: ["profiles"] });
    },
  });

  const profiles = profilesQuery.data ?? [];

  function handleCreate(event: React.FormEvent) {
    event.preventDefault();
    if (isDemo) return;
    createProfile.mutate({
      name,
      kind,
      description,
      website_url: websiteUrl,
    });
  }

  return (
    <div className="space-y-8">
      <PageHeader
        title="Company profiles"
        subtitle="Atlas knowledge profiles used for search, ICPs, and voice handoff."
      />

      {isDemo ? (
        <div className="reveal reveal-delay-1 border border-line bg-panel p-5">
          <DemoUnavailable />
        </div>
      ) : (
      <form
        onSubmit={handleCreate}
        className="reveal reveal-delay-1 grid gap-4 border border-line bg-panel p-5 md:grid-cols-2"
      >
        <div className="space-y-1.5">
          <Label htmlFor="profile-name">Name</Label>
          <Input
            id="profile-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            required
            placeholder="Acme HVAC"
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="profile-kind">Profile type</Label>
          <select
            id="profile-kind"
            className="flex h-10 w-full border border-line bg-panel px-3 text-sm text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent/20"
            value={kind}
            onChange={(e) => setKind(e.target.value as ProfileKind)}
          >
            {(Object.keys(PROFILE_KIND_LABELS) as ProfileKind[]).map((value) => (
              <option key={value} value={value}>
                {PROFILE_KIND_LABELS[value]}
              </option>
            ))}
          </select>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="profile-website">Website</Label>
          <Input
            id="profile-website"
            value={websiteUrl}
            onChange={(e) => setWebsiteUrl(e.target.value)}
            placeholder="https://…"
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="profile-description">Description</Label>
          <Input
            id="profile-description"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Short company summary"
          />
        </div>
        <div className="flex items-end justify-end md:col-span-2">
          <Button
            type="submit"
            variant="accent"
            disabled={createProfile.isPending || !name.trim()}
          >
            {createProfile.isPending ? "Creating…" : "Create profile"}
          </Button>
        </div>
        {createProfile.isError ? (
          <p className="text-sm text-danger md:col-span-2">{errMessage(createProfile.error)}</p>
        ) : null}
      </form>
      )}

      {profilesQuery.isError ? (
        <p className="text-sm text-danger">{errMessage(profilesQuery.error)}</p>
      ) : null}

      {profilesQuery.isPending ? (
        <ListSkeleton rows={4} className="reveal reveal-delay-2" />
      ) : (
        <div className="reveal reveal-delay-2 overflow-hidden border border-line bg-panel">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Type</TableHead>
                <TableHead>Website</TableHead>
                <TableHead>Updated</TableHead>
                <TableHead>Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {profiles.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={5} className="py-8 text-center text-ink/50">
                    No profiles yet.
                  </TableCell>
                </TableRow>
              ) : (
                profiles.map((profile) => (
                  <TableRow key={profile.id}>
                    <TableCell>
                      <div className="font-medium text-ink">{profile.name}</div>
                      {profile.description ? (
                        <p className="mt-0.5 text-xs text-ink/50 line-clamp-1">
                          {profile.description}
                        </p>
                      ) : null}
                    </TableCell>
                    <TableCell>
                      <Badge variant="outline">
                        {PROFILE_KIND_LABELS[profile.kind] ?? PROFILE_KIND_LABELS.freelancer}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-ink/70">
                      {profile.website_url || "—"}
                    </TableCell>
                    <TableCell>
                      <Badge variant="outline" className="font-mono normal-case tracking-normal">
                        {profile.updated_at?.slice(0, 10) || "—"}
                      </Badge>
                    </TableCell>
                    <TableCell>
                      <Link
                        to={`/knowledge/documents?profile_id=${profile.id}`}
                        className="text-sm font-medium text-accent hover:underline"
                      >
                        Documents
                      </Link>
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}
