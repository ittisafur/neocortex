import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { PanelSkeleton } from "@/components/ui/skeleton";
import { errMessage } from "@/features/voice/err";
import { PageHeader } from "@/features/knowledge/PageHeader";
import { ProfileSelect } from "@/features/knowledge/ProfileSelect";
import { api } from "@/lib/api";
import type { Icp } from "@/lib/types";

type IcpRow = Icp & {
  icp?: {
    target_industries?: string[];
    geographies?: unknown[];
  };
};

export function IcpsPage() {
  const qc = useQueryClient();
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
    if (!profileId || !prompt.trim()) return;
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
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {icp.status !== "approved" ? (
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
                      ) : (
                        <Button type="button" size="sm" variant="outline" asChild>
                          <Link to="/leads/campaigns">Use in campaigns</Link>
                        </Button>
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
