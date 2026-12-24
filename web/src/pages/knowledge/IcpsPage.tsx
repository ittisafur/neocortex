import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { PanelSkeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Collapsible, CollapsibleTrigger } from "@/components/ui/collapsible";
import { errMessage } from "@/features/voice/err";
import { PageHeader } from "@/features/knowledge/PageHeader";
import { ProfileSelect } from "@/features/knowledge/ProfileSelect";
import { DemoUnavailable } from "@/components/DemoUnavailable";
import { api } from "@/lib/api";
import { useIsDemo } from "@/lib/useCurrentUser";
import type { Campaign, Icp, Job } from "@/lib/types";

type IcpRow = Icp & {
  icp?: {
    target_industries?: string[];
    geographies?: { country?: string; state?: string; city?: string }[];
    discovery_hints?: { industries?: string[] };
  };
};

function IcpPrompt({ prompt }: { prompt: string }) {
  const [open, setOpen] = useState(false);
  const long = prompt.length > 140;
  return (
    <Collapsible open={open} onOpenChange={setOpen}>
      <p
        className={`mt-1 text-sm text-muted-foreground ${open || !long ? "" : "line-clamp-2"}`}
      >
        {prompt}
      </p>
      {long ? (
        <CollapsibleTrigger asChild>
          <Button type="button" variant="ghost" size="sm" className="mt-1 px-0">
            {open ? "Show less" : "Show full description"}
          </Button>
        </CollapsibleTrigger>
      ) : null}
    </Collapsible>
  );
}

function statusLabel(status: string): string {
  const raw = status.trim().toLowerCase();
  if (raw === "approved") return "Approved";
  if (raw === "draft") return "Draft";
  if (raw === "rejected") return "Rejected";
  return status;
}

/** Starts a lead campaign from an approved target customer: one industry per campaign. */
function FindLeads({ icp, industries }: { icp: IcpRow; industries: string[] }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const isDemo = useIsDemo();
  const usableIndustries = industries.filter((name) => name.trim());
  const [industry, setIndustry] = useState(usableIndustries[0] ?? "");

  const create = useMutation({
    mutationFn: async () => {
      const { campaign } = await api.post<{ ok: boolean; campaign: Campaign }>(
        "/api/campaigns/from-icp",
        { icp_id: icp.id, ...(industry ? { industry } : {}) },
      );
      // The campaign exists from here on, so a failed start is shown on its
      // page (with the button to retry) instead of inviting a duplicate here.
      try {
        const { job } = await api.post<{ ok: boolean; job: Job }>(
          `/api/campaigns/${campaign.id}/discover`,
          {},
        );
        return { campaign, state: { job } };
      } catch (err) {
        return { campaign, state: { error: errMessage(err) } };
      }
    },
    onSuccess: ({ campaign, state }) => {
      void qc.invalidateQueries({ queryKey: ["campaigns"] });
      navigate(`/leads/campaigns/${campaign.id}`, { state });
    },
  });

  if (isDemo) {
    return <DemoUnavailable className="text-xs text-muted-foreground" />;
  }

  return (
    <div className="flex flex-col items-end gap-1.5">
      <div className="flex flex-wrap items-center gap-2">
        {usableIndustries.length > 1 && industry ? (
          <div className="space-y-1">
            <Label htmlFor={`icp-industry-${icp.id}`} className="sr-only">
              Industry to search
            </Label>
            <Select value={industry} onValueChange={setIndustry}>
              <SelectTrigger id={`icp-industry-${icp.id}`} size="sm" className="max-w-56">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {usableIndustries.map((name) => (
                  <SelectItem key={name} value={name}>
                    {name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        ) : null}
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={create.isPending}
          onClick={() => create.mutate()}
        >
          {create.isPending ? "Starting…" : "Find leads"}
        </Button>
      </div>
      {create.isError ? (
        <p className="text-sm text-destructive">{errMessage(create.error)}</p>
      ) : null}
    </div>
  );
}

export function IcpsPage() {
  const qc = useQueryClient();
  const isDemo = useIsDemo();
  const [tab, setTab] = useState("saved");
  const [profileId, setProfileId] = useState("");
  const [title, setTitle] = useState("");
  const [prompt, setPrompt] = useState("");

  const icpsQuery = useQuery({
    queryKey: ["icps", profileId],
    queryFn: async () => {
      const qs = profileId ? `?profile_id=${encodeURIComponent(profileId)}` : "";
      const res = await api.get<{ ok: boolean; icps: IcpRow[] }>(`/api/icps${qs}`);
      return res.icps ?? [];
    },
  });

  const generate = useMutation({
    mutationFn: (body: { profile_id: string; prompt: string; title: string }) =>
      api.post("/api/icps/generate", body),
    onSuccess: () => {
      setPrompt("");
      setTitle("");
      setTab("saved");
      void qc.invalidateQueries({ queryKey: ["icps", profileId] });
    },
  });

  const approve = useMutation({
    mutationFn: (icpId: string) =>
      api.post(`/api/icps/${icpId}/status`, { status: "approved" }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["icps", profileId] });
    },
  });

  const icps = icpsQuery.data ?? [];

  function handleGenerate(event: React.FormEvent) {
    event.preventDefault();
    if (isDemo || !profileId || !prompt.trim()) return;
    generate.mutate({
      profile_id: profileId,
      prompt: prompt.trim(),
      title: title.trim(),
    });
  }

  const mutationError = generate.isError
    ? errMessage(generate.error)
    : approve.isError
      ? errMessage(approve.error)
      : null;

  return (
    <div className="space-y-8">
      <PageHeader
        title="Target customers"
        subtitle="Describe who you want to sell to, approve a description, then find leads."
      />

      <Tabs value={tab} onValueChange={setTab} className="gap-4">
        <TabsList variant="line">
          <TabsTrigger value="saved">Saved</TabsTrigger>
          <TabsTrigger value="create">Create</TabsTrigger>
        </TabsList>

        <TabsContent value="create">
          {isDemo ? (
            <Card className="reveal reveal-delay-1">
              <CardContent>
                <DemoUnavailable />
              </CardContent>
            </Card>
          ) : (
            <Card className="reveal reveal-delay-1">
              <CardHeader>
                <CardTitle>Create a target customer</CardTitle>
                <CardDescription>
                  Pick a company profile and describe the businesses you want to reach.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <form onSubmit={handleGenerate} className="grid gap-4 md:grid-cols-2">
                  <ProfileSelect
                    id="icp-profile"
                    value={profileId}
                    onChange={setProfileId}
                    allowEmpty
                    emptyLabel="Select a profile…"
                  />
                  <div className="space-y-1.5">
                    <Label htmlFor="icp-title">Title (optional)</Label>
                    <Input
                      id="icp-title"
                      value={title}
                      onChange={(e) => setTitle(e.target.value)}
                      placeholder="Texas HVAC owners"
                    />
                  </div>
                  <div className="space-y-1.5 md:col-span-2">
                    <Label htmlFor="icp-prompt">Who you want to reach</Label>
                    <Textarea
                      id="icp-prompt"
                      value={prompt}
                      onChange={(e) => setPrompt(e.target.value)}
                      required
                      rows={3}
                      placeholder="Describe the ideal customer…"
                    />
                  </div>
                  <div className="flex justify-end md:col-span-2">
                    <Button
                      type="submit"
                      variant="accent"
                      disabled={generate.isPending || !profileId || !prompt.trim()}
                    >
                      {generate.isPending ? "Creating…" : "Create"}
                    </Button>
                  </div>
                  {mutationError ? (
                    <p className="text-sm text-destructive md:col-span-2">{mutationError}</p>
                  ) : null}
                </form>
              </CardContent>
            </Card>
          )}
        </TabsContent>

        <TabsContent value="saved" className="space-y-4">
          <Card>
            <CardContent>
              <ProfileSelect
                id="icp-filter-profile"
                value={profileId}
                onChange={setProfileId}
                allowEmpty
              />
            </CardContent>
          </Card>

          {icpsQuery.isError ? (
            <p className="text-sm text-destructive">{errMessage(icpsQuery.error)}</p>
          ) : null}

          {approve.isError ? (
            <p className="text-sm text-destructive">{errMessage(approve.error)}</p>
          ) : null}

          <div className="reveal reveal-delay-2 space-y-3">
            {icpsQuery.isPending ? (
              <>
                <PanelSkeleton lines={3} />
                <PanelSkeleton lines={3} />
                <PanelSkeleton lines={3} />
              </>
            ) : (
              <>
                {icps.map((icp) => {
                  const industries =
                    icp.icp?.target_industries ??
                    (typeof icp.icp_json === "object" &&
                    icp.icp_json &&
                    "target_industries" in icp.icp_json
                      ? (icp.icp_json as { target_industries?: string[] }).target_industries
                      : undefined);

                  return (
                    <Card key={icp.id}>
                      <CardContent>
                        <div className="flex flex-wrap items-start justify-between gap-3">
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <h2 className="font-medium text-foreground">
                                {icp.title || "Untitled target customer"}
                              </h2>
                              <Badge variant={icp.status === "approved" ? "ok" : "outline"}>
                                {statusLabel(icp.status)}
                              </Badge>
                              <span className="font-mono text-[0.7rem] text-muted-foreground">
                                Version {icp.version}
                              </span>
                            </div>
                            <IcpPrompt prompt={icp.prompt} />
                            <p className="mt-2 text-sm text-muted-foreground">
                              {industries?.join(", ") || "No industries listed"}
                            </p>
                            <p className="mt-1 text-sm text-foreground/80">
                              Searches in:{" "}
                              {(icp.icp?.geographies ?? [])
                                .map((g) => [g.city, g.state, g.country].filter(Boolean).join(", "))
                                .filter(Boolean)
                                .join("; ") || "no location set"}
                            </p>
                          </div>
                          <div className="flex flex-wrap gap-2">
                            {icp.status !== "approved" ? (
                              isDemo ? (
                                <DemoUnavailable className="text-xs text-muted-foreground" />
                              ) : (
                                <Button
                                  type="button"
                                  size="sm"
                                  variant="outline"
                                  disabled={approve.isPending && approve.variables === icp.id}
                                  onClick={() => approve.mutate(icp.id)}
                                >
                                  {approve.isPending && approve.variables === icp.id
                                    ? "Approving…"
                                    : "Approve"}
                                </Button>
                              )
                            ) : (
                              <FindLeads
                                icp={icp}
                                industries={[
                                  ...new Set([
                                    ...(icp.icp?.discovery_hints?.industries ?? []),
                                    ...(industries ?? []),
                                  ]),
                                ]}
                              />
                            )}
                          </div>
                        </div>
                      </CardContent>
                    </Card>
                  );
                })}
                {icps.length === 0 ? (
                  <Card>
                    <CardContent className="py-8 text-center">
                      <p className="text-sm text-muted-foreground">
                        {profileId
                          ? "No target customers for this profile. Switch to another profile or choose “All profiles”, or create one."
                          : "No target customers yet. Create one to start finding leads."}
                      </p>
                      {isDemo ? null : (
                        <Button
                          type="button"
                          variant="accent"
                          className="mt-3"
                          onClick={() => setTab("create")}
                        >
                          Create
                        </Button>
                      )}
                    </CardContent>
                  </Card>
                ) : null}
              </>
            )}
          </div>
        </TabsContent>
      </Tabs>
    </div>
  );
}
