import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { api } from "@/lib/api";
import type { Icp } from "@/lib/types";
import { PageHeader } from "@/features/knowledge/PageHeader";
import { ProfileSelect } from "@/features/knowledge/ProfileSelect";

type IcpRow = Icp & {
  icp?: {
    target_industries?: string[];
    geographies?: unknown[];
  };
};

export function IcpsPage() {
  const [profileId, setProfileId] = useState("");
  const [icps, setIcps] = useState<IcpRow[]>([]);
  const [title, setTitle] = useState("");
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const [approving, setApproving] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const qs = profileId ? `?profile_id=${encodeURIComponent(profileId)}` : "";
    const res = await api.get<{ ok: boolean; icps: IcpRow[] }>(`/api/icps${qs}`);
    setIcps(res.icps ?? []);
  }, [profileId]);

  useEffect(() => {
    void load().catch((err: unknown) =>
      setError(err instanceof Error ? err.message : "Failed to load ICPs"),
    );
  }, [load]);

  async function generate(event: React.FormEvent) {
    event.preventDefault();
    if (!profileId || !prompt.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await api.post("/api/icps/generate", {
        profile_id: profileId,
        prompt: prompt.trim(),
        title: title.trim(),
      });
      setPrompt("");
      setTitle("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Generate failed");
    } finally {
      setBusy(false);
    }
  }

  async function approve(icpId: string) {
    setApproving(icpId);
    setError(null);
    try {
      await api.post(`/api/icps/${icpId}/status`, { status: "approved" });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Approve failed");
    } finally {
      setApproving(null);
    }
  }

  return (
    <div className="space-y-8">
      <PageHeader
        title="ICPs"
        subtitle="Generate Ideal Customer Profiles from company knowledge, then approve for Scout."
      />

      <form
        onSubmit={(e) => void generate(e)}
        className="reveal reveal-delay-1 grid gap-4 border border-line bg-panel p-5 md:grid-cols-2"
      >
        <ProfileSelect value={profileId} onChange={setProfileId} />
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
            className="flex w-full border border-line bg-white px-3 py-2 text-sm text-ink outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent/20"
          />
        </div>
        <div className="flex justify-end md:col-span-2">
          <Button
            type="submit"
            variant="accent"
            disabled={busy || !profileId || !prompt.trim()}
          >
            {busy ? "Generating…" : "Generate ICP"}
          </Button>
        </div>
        {error ? <p className="text-sm text-danger md:col-span-2">{error}</p> : null}
      </form>

      <div className="reveal reveal-delay-2 space-y-3">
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
                      disabled={approving === icp.id}
                      onClick={() => void approve(icp.id)}
                    >
                      {approving === icp.id ? "Approving…" : "Approve"}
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
          <p className="text-sm text-ink/50">No ICPs yet. Generate one above.</p>
        ) : null}
      </div>
    </div>
  );
}
