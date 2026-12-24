import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ListSkeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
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
import { DesktopOnly, EmptyRecord, PhoneOnly, RecordCard } from "@/features/phone/RecordCards";
import { wrapTabsList } from "@/features/phone/tabs";
import { phoneFormButton, wrapSelectTrigger, wrapText } from "@/features/phone/wrap";
import { api } from "@/lib/api";
import { useIsDemo } from "@/lib/useCurrentUser";
import { PROFILE_KIND_LABELS, type Profile, type ProfileKind } from "@/lib/types";

export function ProfilesPage() {
  const qc = useQueryClient();
  const isDemo = useIsDemo();
  const [tab, setTab] = useState("list");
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
      setTab("list");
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
        subtitle="The businesses you sell as. Search, target customers, and calls use these."
      />

      <Tabs value={tab} onValueChange={setTab} className="gap-4">
        <TabsList variant="line" className={wrapTabsList}>
          <TabsTrigger value="list">Your profiles</TabsTrigger>
          <TabsTrigger value="add">Add a profile</TabsTrigger>
        </TabsList>

        <TabsContent value="add">
          {isDemo ? (
            <Card className="reveal reveal-delay-1">
              <CardContent>
                <DemoUnavailable />
              </CardContent>
            </Card>
          ) : (
            <Card className="reveal reveal-delay-1">
              <CardHeader>
                <CardTitle>Add a profile</CardTitle>
                <CardDescription>Name the business and how you sell: as yourself, or as an agency.</CardDescription>
              </CardHeader>
              <CardContent>
                <form onSubmit={handleCreate} className="grid gap-4 md:grid-cols-2">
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
                    <Select value={kind} onValueChange={(next) => setKind(next as ProfileKind)}>
                      <SelectTrigger id="profile-kind" className={wrapSelectTrigger}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {(Object.keys(PROFILE_KIND_LABELS) as ProfileKind[]).map((value) => (
                          <SelectItem key={value} value={value}>
                            {PROFILE_KIND_LABELS[value]}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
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
                      className={phoneFormButton}
                      disabled={createProfile.isPending || !name.trim()}
                    >
                      {createProfile.isPending ? "Creating…" : "Create profile"}
                    </Button>
                  </div>
                  {createProfile.isError ? (
                    <p className="text-sm text-destructive md:col-span-2">{errMessage(createProfile.error)}</p>
                  ) : null}
                </form>
              </CardContent>
            </Card>
          )}
        </TabsContent>

        <TabsContent value="list" className="space-y-4">
          {profilesQuery.isError ? (
            <p className="text-sm text-destructive">{errMessage(profilesQuery.error)}</p>
          ) : null}

          {profilesQuery.isPending ? (
            <ListSkeleton rows={4} className="reveal reveal-delay-2" />
          ) : (
            <>
              <PhoneOnly className="reveal reveal-delay-2">
                {profiles.length === 0 ? (
                  <EmptyRecord>
                    <p>No profiles yet. Add one so search and calls know who you are.</p>
                    {isDemo ? null : (
                      <Button
                        type="button"
                        variant="accent"
                        className="mt-3 w-full"
                        onClick={() => setTab("add")}
                      >
                        Add a profile
                      </Button>
                    )}
                  </EmptyRecord>
                ) : (
                  profiles.map((profile) => (
                    <RecordCard
                      key={profile.id}
                      title={profile.name}
                      fields={[
                        ...(profile.description
                          ? [{ label: "Description", value: profile.description }]
                          : []),
                        {
                          label: "Type",
                          value: PROFILE_KIND_LABELS[profile.kind] ?? PROFILE_KIND_LABELS.freelancer,
                        },
                        { label: "Website", value: profile.website_url || "—" },
                        { label: "Updated", value: profile.updated_at?.slice(0, 10) || "—" },
                      ]}
                      actions={
                        <Button asChild variant="outline">
                          <Link to={`/knowledge/documents?profile_id=${profile.id}`}>Documents</Link>
                        </Button>
                      }
                    />
                  ))
                )}
              </PhoneOnly>
              <DesktopOnly>
                <Card className="reveal reveal-delay-2 overflow-hidden">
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
                          <TableCell colSpan={5} className="py-8 text-center text-muted-foreground">
                            <p>No profiles yet. Add one so search and calls know who you are.</p>
                            {isDemo ? null : (
                              <Button
                                type="button"
                                variant="accent"
                                className="mt-3"
                                onClick={() => setTab("add")}
                              >
                                Add a profile
                              </Button>
                            )}
                          </TableCell>
                        </TableRow>
                      ) : (
                        profiles.map((profile) => (
                          <TableRow key={profile.id}>
                            <TableCell>
                              <div className={`font-medium text-foreground ${wrapText}`}>{profile.name}</div>
                              {profile.description ? (
                                <p className={`mt-0.5 text-xs text-muted-foreground ${wrapText}`}>
                                  {profile.description}
                                </p>
                              ) : null}
                            </TableCell>
                            <TableCell>
                              <Badge variant="outline">
                                {PROFILE_KIND_LABELS[profile.kind] ?? PROFILE_KIND_LABELS.freelancer}
                              </Badge>
                            </TableCell>
                            <TableCell className={`text-muted-foreground ${wrapText}`}>
                              {profile.website_url || "—"}
                            </TableCell>
                            <TableCell>
                              <Badge variant="outline" className="font-mono normal-case tracking-normal">
                                {profile.updated_at?.slice(0, 10) || "—"}
                              </Badge>
                            </TableCell>
                            <TableCell>
                              <Button asChild variant="outline" size="sm">
                                <Link to={`/knowledge/documents?profile_id=${profile.id}`}>
                                  Documents
                                </Link>
                              </Button>
                            </TableCell>
                          </TableRow>
                        ))
                      )}
                    </TableBody>
                  </Table>
                </Card>
              </DesktopOnly>
            </>
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}
