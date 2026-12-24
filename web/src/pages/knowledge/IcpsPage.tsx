import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { PanelSkeleton } from "@/components/ui/skeleton";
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

/** Starts a lead campaign from an approved ICP: one industry per campaign. */
function FindLeads({ icp, industries }: { icp: IcpRow; industries: string[] }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const isDemo = useIsDemo();
  const [industry, setIndustry] = useState(industries[0] ?? "");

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
    return <DemoUnavailable className="text-xs text-ink/55" />;
  }

  return (
    <div className="flex flex-col items-end gap-1.5">
      <div className="flex flex-wrap items-center gap-2">
        {industries.length > 1 ? (
          <select
            aria-label="Industry to search"
            value={industry}
            onChange={(e) => setIndustry(e.target.value)}
            className="h-8 max-w-56 border border-line bg-panel px-2 text-sm text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent/20"
          >
            {industries.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        ) : null}
        <Button
          type="button"
          size="sm"
          variant="accent"
          disabled={create.isPending}
          onClick={() => create.mutate()}
        >
          {create.isPending ? "Starting…" : "Find leads"}
        </Button>
      </div>
      {create.isError ? (
        <p className="text-sm text-danger">{errMessage(create.error)}</p>
      ) : null}
    </div>
  );
}

export function IcpsPage() {
  const qc = useQueryClient();
  const isDemo = useIsDemo();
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
        title="ICPs"
        subtitle="Generate Ideal Customer Profiles from company knowledge, then approve for Scout."
      />

      {isDemo ? (
        <div className="reveal reveal-delay-1 border border-line bg-panel p-5">
          <DemoUnavailable />
        </div>
      ) : (
      <form
        onSubmit={handleGenerate}
        className="reveal reveal-delay-1 grid gap-4 border border-line bg-panel p-5 md:grid-cols-2"
      >
        <ProfileSelect value={profileId} onChange={setProfileId} allowEmpty />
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
          <Label htmlFor="icp-prompt">Prompt</Label>
          <textarea
            id="icp-prompt"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            required
            rows={3}
            placeholder="Describe the ideal customer…"
            className="flex w-full border border-line bg-panel px-3 py-2 text-sm text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent/20"
          />
        </div>
        <div className="flex justify-end md:col-span-2">
          <Button
            type="submit"
            variant="accent"
            disabled={generate.isPending || !profileId || !prompt.trim()}
          >
            {generate.isPending ? "Generating…" : "Generate ICP"}
          </Button>
        </div>
        {mutationError ? (
          <p className="text-sm text-danger md:col-span-2">{mutationError}</p>
        ) : null}
      </form>
      )}

      {icpsQuery.isError ? (
        <p className="text-sm text-danger">{errMessage(icpsQuery.error)}</p>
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
                <div key={icp.id} className="border border-line bg-panel p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="font-medium text-ink">{icp.title || icp.id}</h3>
                        <Badge variant={icp.status === "approved" ? "ok" : "outline"}>
                          {icp.status}
                        </Badge>
                        <span className="font-mono text-[0.7rem] text-ink/40">v{icp.version}</span>
                      </div>
                      <p className="mt-1 text-sm text-ink/60">{icp.prompt}</p>
                      <p className="mt-2 font-mono text-[0.7rem] text-ink/40">
                        {industries?.join(", ") || "—"}
                      </p>
                      <p className="mt-1 text-sm text-ink/70">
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
                          <DemoUnavailable className="text-xs text-ink/55" />
                        ) : (
                        <Button
                          type="button"
                          size="sm"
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
                </div>
              );
            })}
            {icps.length === 0 ? (
              <p className="text-sm text-ink/50">
                {profileId
                  ? "No ICPs for this profile. Switch to another profile or choose “All profiles”, or generate one above."
                  : "No ICPs yet. Generate one above."}
              </p>
            ) : null}
          </>
        )}
      </div>
    </div>
  );
}
