import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { DemoUnavailable } from "@/components/DemoUnavailable";
import { PageHeader } from "@/features/voice/PageHeader";
import { errMessage } from "@/features/voice/err";
import { useIsDemo } from "@/lib/useCurrentUser";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ListSkeleton, Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { Profile } from "@/lib/types";

type DialResult = {
  status: string;
  room: string;
  phone: string;
  attempt: number;
};

type LiveRoom = {
  room: string;
  phone: string;
  lead_name: string;
  participants: number;
  attempt: number;
  operator_drop?: boolean;
  call_log_id?: string;
  outcome?: string;
  reason?: string;
};

type LiveRoomsResponse = {
  active_calls: number;
  rooms: LiveRoom[];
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

const selectClass =
  "flex h-10 w-full border border-line bg-panel px-3 py-2 text-sm text-ink outline-none transition focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent/20";

export function DialPage() {
  const qc = useQueryClient();
  const isDemo = useIsDemo();
  const [formError, setFormError] = useState("");
  const [focusRoom, setFocusRoom] = useState<string | null>(null);
  const [pendingDropRoom, setPendingDropRoom] = useState<string | null>(null);

  const profiles = useQuery({
    queryKey: ["profiles"],
    queryFn: async () => {
      const res = await api<{ ok: boolean; profiles: Profile[] }>("/api/profiles");
      return res.profiles || [];
    },
  });

  const liveRooms = useQuery({
    queryKey: ["calls", "live"],
    queryFn: () => api<LiveRoomsResponse>("/api/calls/live"),
    refetchInterval: 2000,
  });

  const rooms = liveRooms.data?.rooms || [];
  const focused = rooms.find((r) => r.room === focusRoom) || rooms[0] || null;

  const progress = useQuery({
    queryKey: ["call-progress", focused?.phone, focused?.room],
    queryFn: () =>
      api<CallProgress>(
        `/api/call-progress?phone=${encodeURIComponent(focused!.phone)}&room=${encodeURIComponent(focused!.room)}`,
      ),
    enabled: Boolean(focused?.phone && focused?.room),
    refetchInterval: focused ? 2000 : false,
  });

  const dial = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      api<DialResult>("/api/call", { method: "POST", body }),
    onSuccess: (data) => {
      setFocusRoom(data.room);
      setFormError("");
      toast.success("Dialing …");
      void qc.invalidateQueries({ queryKey: ["calls"] });
    },
    onError: (err) => setFormError(errMessage(err)),
  });

  const drop = useMutation({
    mutationFn: (room: string) =>
      api<{ ok: boolean; dropped: string[] }>("/api/call/drop", {
        method: "POST",
        body: { room },
      }),
    onSuccess: (_data, room) => {
      if (focusRoom === room) setFocusRoom(null);
      setPendingDropRoom(null);
      toast.success("Call dropped");
      void qc.invalidateQueries({ queryKey: ["calls"] });
      void qc.invalidateQueries({ queryKey: ["call-progress"] });
    },
    onError: (err) => {
      toast.error(errMessage(err));
    },
  });

  const pendingDrop =
    pendingDropRoom != null
      ? rooms.find((r) => r.room === pendingDropRoom) || focused
      : null;

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isDemo) return;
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
        description="Place outbound calls. Live rooms poll every 2s — cancel any active dial from the list."
      />

      <div className="grid gap-4 lg:grid-cols-2">
        <Card className="reveal">
          <CardHeader>
            <CardTitle>Place a call</CardTitle>
            <CardDescription>POST /api/call · requires phone + company_profile_id</CardDescription>
          </CardHeader>
          <CardContent>
            <form className="space-y-4" onSubmit={onSubmit}>
              {isDemo ? <DemoUnavailable /> : null}
              <div className="space-y-1.5">
                <Label htmlFor="phone">Phone</Label>
                <Input
                  id="phone"
                  name="phone"
                  placeholder="+15551234567"
                  autoComplete="tel"
                  required
                  disabled={isDemo}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="company_profile_id">Company profile</Label>
                {profiles.isPending ? (
                  <Skeleton className="h-10 w-full" aria-hidden />
                ) : (
                  <select
                    id="company_profile_id"
                    name="company_profile_id"
                    className={selectClass}
                    defaultValue=""
                    required
                    disabled={isDemo}
                  >
                    <option value="" disabled>
                      Select profile
                    </option>
                    {(profiles.data || []).map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                )}
                {profiles.isError ? (
                  <p className="text-sm text-danger">{errMessage(profiles.error)}</p>
                ) : null}
                {!profiles.isPending && !(profiles.data || []).length ? (
                  <p className="text-sm text-ink/50">Create a knowledge profile first.</p>
                ) : null}
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor="lead_name">Lead name</Label>
                  <Input id="lead_name" name="lead_name" placeholder="optional" disabled={isDemo} />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="company_name">Company name</Label>
                  <Input id="company_name" name="company_name" placeholder="optional" disabled={isDemo} />
                </div>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="messaging_angle">Messaging angle</Label>
                <Input id="messaging_angle" name="messaging_angle" placeholder="optional" disabled={isDemo} />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="call_opener">Call opener</Label>
                <Input id="call_opener" name="call_opener" placeholder="optional" disabled={isDemo} />
              </div>
              {formError ? <p className="text-sm text-danger">{formError}</p> : null}
              <Button type="submit" variant="accent" disabled={isDemo || dial.isPending}>
                {dial.isPending ? "Dispatching…" : "Call now"}
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card className="reveal reveal-delay-1">
          <CardHeader>
            <CardTitle>Live status</CardTitle>
            <CardDescription>
              {focused
                ? `Room ${focused.room}`
                : rooms.length
                  ? "Select a running call"
                  : "No active dials"}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {focused ? (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="accent">{st?.phase || "dialing"}</Badge>
                  {st?.retrying ? <Badge variant="warn">retrying</Badge> : null}
                  {focused.operator_drop ? <Badge variant="danger">dropping</Badge> : null}
                  <span className="font-mono text-sm text-ink/70">{focused.phone || "—"}</span>
                </div>
                <p className="font-display text-lg font-semibold text-ink">
                  {st?.label || focused.reason || "Dialing"}
                </p>
                <p className="text-sm text-ink/55">
                  {st?.detail || "Waiting for agent to join."}
                </p>
                {focused.lead_name ? (
                  <p className="text-sm text-ink/55">Lead: {focused.lead_name}</p>
                ) : null}
                <div className="font-mono text-xs text-ink/40">
                  attempt {st?.attempt ?? focused.attempt}/{st?.max_attempts ?? 3} · participants{" "}
                  {st?.participants ?? focused.participants}
                </div>
                {isDemo ? (
                  <DemoUnavailable />
                ) : (
                  <Button
                    type="button"
                    variant="outline"
                    disabled={drop.isPending || focused.operator_drop}
                    onClick={() => setPendingDropRoom(focused.room)}
                  >
                    {drop.isPending && drop.variables === focused.room ? "Cancelling…" : "Cancel call"}
                  </Button>
                )}
              </>
            ) : (
              <p className="text-sm text-ink/50">
                Submit the form to dispatch. Running calls appear below and in Call log.
              </p>
            )}
          </CardContent>
        </Card>
      </div>

      <Card className="reveal reveal-delay-2">
        <CardHeader>
          <CardTitle>Running calls</CardTitle>
          <CardDescription>
            GET /api/calls/live · {liveRooms.data?.active_calls ?? rooms.length} active
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-2">
          {liveRooms.isError ? (
            <p className="text-sm text-danger">{errMessage(liveRooms.error)}</p>
          ) : null}
          {liveRooms.isPending ? (
            <ListSkeleton rows={4} />
          ) : (
            <>
          {!rooms.length ? (
            <p className="text-sm text-ink/50">No LiveKit call rooms right now.</p>
          ) : null}
          <ul className="divide-y divide-line border border-line">
            {rooms.map((row) => {
              const selected = focused?.room === row.room;
              return (
                <li
                  key={row.room}
                  className={`flex flex-wrap items-center gap-3 px-3 py-2.5 ${selected ? "bg-accent/15" : "bg-panel"}`}
                >
                  <button
                    type="button"
                    className="min-w-0 flex-1 text-left"
                    onClick={() => setFocusRoom(row.room)}
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge variant={row.operator_drop ? "danger" : "accent"}>
                        {row.operator_drop ? "dropping" : "live"}
                      </Badge>
                      <span className="font-mono text-sm">{row.phone || "—"}</span>
                      {row.lead_name ? (
                        <span className="text-sm text-ink/55">{row.lead_name}</span>
                      ) : null}
                    </div>
                    <p className="mt-0.5 font-mono text-xs text-ink/40">
                      {row.room} · {row.participants} participant
                      {row.participants === 1 ? "" : "s"}
                    </p>
                  </button>
                  {isDemo ? null : (
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={drop.isPending || row.operator_drop}
                      onClick={() => setPendingDropRoom(row.room)}
                    >
                      {drop.isPending && drop.variables === row.room ? "…" : "Cancel"}
                    </Button>
                  )}
                </li>
              );
            })}
          </ul>
            </>
          )}
        </CardContent>
      </Card>

      <ConfirmDialog
        open={pendingDropRoom != null}
        onOpenChange={(open) => {
          if (!open && !drop.isPending) setPendingDropRoom(null);
        }}
        title="Drop this call?"
        description={
          pendingDrop
            ? `Hang up ${pendingDrop.phone || pendingDrop.room}. The agent will leave the room and the dial attempt will end.`
            : "Hang up this call. The agent will leave the room and the dial attempt will end."
        }
        confirmLabel="Drop call"
        confirmVariant="destructive"
        loading={drop.isPending}
        onConfirm={() => {
          if (pendingDropRoom) drop.mutate(pendingDropRoom);
        }}
      />
    </div>
  );
}
