import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { PageHeader } from "@/features/voice/PageHeader";
import { errMessage } from "@/features/voice/err";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api } from "@/lib/api";
import type { Profile } from "@/lib/types";

type DialResult = {
  status: string;
  room: string;
  phone: string;
  attempt: number;
};

type CallProgress = {
  phone: string;
  attempt: number;
  max_attempts: number;
  phase: string;
  label: string;
  detail: string;
  room: string;
  exists: boolean;
  participants: number;
  publishers: number;
  retrying: boolean;
  latest_call: {
    outcome?: string;
    reason?: string;
    label?: string;
    detail?: string;
  } | null;
};

type LiveState = { phone: string; room: string } | null;

const selectClass =
  "flex h-10 w-full border border-line bg-white px-3 py-2 text-sm text-ink outline-none transition focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent/20";

export function DialPage() {
  const [live, setLive] = useState<LiveState>(null);
  const [formError, setFormError] = useState("");

  const profiles = useQuery({
    queryKey: ["profiles"],
    queryFn: async () => {
      const res = await api<{ ok: boolean; profiles: Profile[] }>("/api/profiles");
      return res.profiles || [];
    },
  });

  const progress = useQuery({
    queryKey: ["call-progress", live?.phone, live?.room],
    queryFn: () =>
      api<CallProgress>(
        `/api/call-progress?phone=${encodeURIComponent(live!.phone)}&room=${encodeURIComponent(live!.room)}`,
      ),
    enabled: Boolean(live?.phone),
    refetchInterval: live ? 2000 : false,
  });

  const dial = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      api<DialResult>("/api/call", { method: "POST", body }),
    onSuccess: (data) => {
      setLive({ phone: data.phone, room: data.room });
      setFormError("");
    },
    onError: (err) => setFormError(errMessage(err)),
  });

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError("");
    const form = event.currentTarget;
    const phone = (form.elements.namedItem("phone") as HTMLInputElement).value.trim();
    const company_profile_id = (form.elements.namedItem("company_profile_id") as HTMLSelectElement)
      .value;
    if (!phone) {
      setFormError("Phone is required");
      return;
    }
    if (!company_profile_id) {
      setFormError("Select a company profile");
      return;
    }
    dial.mutate({
      phone,
      company_profile_id,
      lead_name: (form.elements.namedItem("lead_name") as HTMLInputElement).value.trim(),
      company_name: (form.elements.namedItem("company_name") as HTMLInputElement).value.trim(),
      call_opener: (form.elements.namedItem("call_opener") as HTMLInputElement).value.trim(),
      messaging_angle: (form.elements.namedItem("messaging_angle") as HTMLInputElement).value.trim(),
    });
  }

  const st = progress.data;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Voice"
        title="Dial"
        description="Place an outbound call with a company profile. Session cookie auth — same as other desk routes."
      />

      <div className="grid gap-4 lg:grid-cols-2">
        <Card className="reveal">
          <CardHeader>
            <CardTitle>Place a call</CardTitle>
            <CardDescription>POST /api/call · requires phone + company_profile_id</CardDescription>
          </CardHeader>
          <CardContent>
            <form className="space-y-4" onSubmit={onSubmit}>
              <div className="space-y-1.5">
                <Label htmlFor="phone">Phone</Label>
                <Input id="phone" name="phone" placeholder="+15551234567" autoComplete="tel" required />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="company_profile_id">Company profile</Label>
                <select
                  id="company_profile_id"
                  name="company_profile_id"
                  className={selectClass}
                  defaultValue=""
                  required
                >
                  <option value="" disabled>
                    {profiles.isLoading ? "Loading profiles…" : "Select profile"}
                  </option>
                  {(profiles.data || []).map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
                {profiles.isError ? (
                  <p className="text-sm text-danger">{errMessage(profiles.error)}</p>
                ) : null}
                {!profiles.isLoading && !(profiles.data || []).length ? (
                  <p className="text-sm text-ink/50">Create a knowledge profile first.</p>
                ) : null}
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor="lead_name">Lead name</Label>
                  <Input id="lead_name" name="lead_name" placeholder="optional" />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="company_name">Company name</Label>
                  <Input id="company_name" name="company_name" placeholder="optional" />
                </div>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="messaging_angle">Messaging angle</Label>
                <Input id="messaging_angle" name="messaging_angle" placeholder="optional" />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="call_opener">Call opener</Label>
                <Input id="call_opener" name="call_opener" placeholder="optional" />
              </div>
              {formError ? <p className="text-sm text-danger">{formError}</p> : null}
              <Button type="submit" variant="accent" disabled={dial.isPending}>
                {dial.isPending ? "Dispatching…" : "Call now"}
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card className="reveal reveal-delay-1">
          <CardHeader>
            <CardTitle>Live status</CardTitle>
            <CardDescription>
              {live ? `Room ${live.room}` : "No active dial from this page"}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {live ? (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="accent">{st?.phase || "dialing"}</Badge>
                  {st?.retrying ? <Badge variant="warn">retrying</Badge> : null}
                  <span className="font-mono text-sm text-ink/70">{live.phone}</span>
                </div>
                <p className="font-display text-lg font-semibold text-ink">
                  {st?.label || "Dialing"}
                </p>
                <p className="text-sm text-ink/55">{st?.detail || "Waiting for agent to join."}</p>
                {st?.latest_call ? (
                  <p className="text-xs text-ink/45">
                    Latest log: {st.latest_call.outcome || "—"}
                    {st.latest_call.reason ? ` · ${st.latest_call.reason}` : ""}
                  </p>
                ) : null}
                <div className="font-mono text-xs text-ink/40">
                  attempt {st?.attempt ?? 1}/{st?.max_attempts ?? 3} · participants{" "}
                  {st?.participants ?? 0}
                </div>
              </>
            ) : (
              <p className="text-sm text-ink/50">
                Submit the form to dispatch. Progress polls GET /api/call-progress.
              </p>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
