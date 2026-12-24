import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { PageHeader } from "@/features/voice/PageHeader";
import { errMessage } from "@/features/voice/err";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { DemoUnavailable } from "@/components/DemoUnavailable";
import { useIsDemo } from "@/lib/useCurrentUser";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ListSkeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { CallTask } from "@/lib/types";
import { wrapText } from "@/features/phone/wrap";

function statusVariant(status: string): "accent" | "ok" | "warn" | "danger" | "outline" {
  if (status === "queued") return "accent";
  if (status === "dialing") return "warn";
  if (status === "completed" || status === "booked") return "ok";
  if (status === "failed") return "danger";
  if (status === "cancelled") return "outline";
  return "outline";
}

function statusLabel(status: string): string {
  if (status === "queued") return "Waiting";
  if (status === "dialing") return "Calling";
  if (status === "completed") return "Finished";
  if (status === "booked") return "Booked";
  if (status === "failed") return "Failed";
  if (status === "cancelled") return "Cancelled";
  return status || "—";
}

function outcomeLabel(outcome: string): string {
  if (outcome === "booked") return "Booked";
  if (outcome === "no_answer") return "No answer";
  if (outcome === "failed") return "Failed";
  if (outcome === "voicemail") return "Voicemail";
  if (outcome === "callback_requested") return "Callback requested";
  if (outcome === "operator_dropped") return "Cancelled";
  if (outcome === "not_interested") return "Not interested";
  if (outcome === "wrong_number") return "Wrong number";
  return outcome.replaceAll("_", " ");
}

type EditDraft = {
  phone: string;
  lead_name: string;
  company_name: string;
  call_opener: string;
  messaging_angle: string;
};

function TaskCard({
  task,
  onDial,
  dialPending,
  dialError,
  dialTaskId,
  isDemo,
}: {
  task: CallTask;
  onDial: (id: string) => void;
  dialPending: boolean;
  dialError: unknown;
  dialTaskId: string | undefined;
  isDemo: boolean;
}) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [draft, setDraft] = useState<EditDraft>(() => ({
    phone: task.phone,
    lead_name: task.lead_name || "",
    company_name: task.company_name || "",
    call_opener: task.call_opener || "",
    messaging_angle: task.messaging_angle || "",
  }));
  const [saveError, setSaveError] = useState<string | null>(null);

  const patch = useMutation({
    mutationFn: (body: EditDraft) =>
      api<{ task: CallTask }>(`/api/call-tasks/${task.id}`, {
        method: "PATCH",
        body,
      }),
    onSuccess: () => {
      setSaveError(null);
      setEditing(false);
      qc.invalidateQueries({ queryKey: ["call-tasks"] });
    },
    onError: (err) => setSaveError(errMessage(err)),
  });

  const cancelTask = useMutation({
    mutationFn: () =>
      api<{ task: CallTask }>(`/api/call-tasks/${task.id}/cancel`, { method: "POST" }),
    onSuccess: () => {
      setCancelOpen(false);
      qc.invalidateQueries({ queryKey: ["call-tasks"] });
    },
  });

  const editable = task.status === "queued" || task.status === "failed";
  const muted = task.status === "cancelled";

  const startEdit = () => {
    setDraft({
      phone: task.phone,
      lead_name: task.lead_name || "",
      company_name: task.company_name || "",
      call_opener: task.call_opener || "",
      messaging_angle: task.messaging_angle || "",
    });
    setSaveError(null);
    setEditing(true);
  };

  return (
    <>
      <Card
        key={task.id}
        className={`reveal ${muted ? "opacity-60 border-border" : ""}`}
      >
        <CardHeader className="pb-2">
          <div className="flex items-start justify-between gap-2">
            <CardTitle className={`text-base ${wrapText}`}>
              {task.lead_name || task.company_name || "Lead"}
            </CardTitle>
            <Badge variant={statusVariant(task.status)}>{statusLabel(task.status)}</Badge>
          </div>
          {!editing ? (
            <CardDescription className={`font-mono ${wrapText}`}>{task.phone}</CardDescription>
          ) : null}
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          {editing ? (
            <form
              className="space-y-3"
              onSubmit={(e) => {
                e.preventDefault();
                patch.mutate(draft);
              }}
            >
              <div className="space-y-1">
                <Label htmlFor={`phone-${task.id}`}>Phone</Label>
                <Input
                  id={`phone-${task.id}`}
                  value={draft.phone}
                  onChange={(ev) => setDraft((d) => ({ ...d, phone: ev.target.value }))}
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor={`lead-${task.id}`}>Lead name</Label>
                <Input
                  id={`lead-${task.id}`}
                  value={draft.lead_name}
                  onChange={(ev) => setDraft((d) => ({ ...d, lead_name: ev.target.value }))}
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor={`company-${task.id}`}>Company</Label>
                <Input
                  id={`company-${task.id}`}
                  value={draft.company_name}
                  onChange={(ev) => setDraft((d) => ({ ...d, company_name: ev.target.value }))}
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor={`angle-${task.id}`}>Messaging angle</Label>
                <Input
                  id={`angle-${task.id}`}
                  value={draft.messaging_angle}
                  onChange={(ev) =>
                    setDraft((d) => ({ ...d, messaging_angle: ev.target.value }))
                  }
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor={`opener-${task.id}`}>Call opener</Label>
                <Input
                  id={`opener-${task.id}`}
                  value={draft.call_opener}
                  onChange={(ev) => setDraft((d) => ({ ...d, call_opener: ev.target.value }))}
                />
              </div>
              {saveError ? <p className="text-xs text-destructive">{saveError}</p> : null}
              <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
                <Button type="submit" size="sm" variant="accent" className="w-full sm:w-auto" disabled={patch.isPending}>
                  Save
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="w-full sm:w-auto"
                  disabled={patch.isPending}
                  onClick={() => setEditing(false)}
                >
                  Cancel edit
                </Button>
              </div>
            </form>
          ) : (
            <>
              {task.company_name ? <p className={wrapText}>{task.company_name}</p> : null}
              {task.messaging_angle ? (
                <p className={`text-muted-foreground ${wrapText}`}>Angle: {task.messaging_angle}</p>
              ) : null}
              {task.call_opener ? (
                <p className={`font-mono text-xs text-muted-foreground ${wrapText}`}>{task.call_opener}</p>
              ) : null}
              {task.room ? (
                <p className={`font-mono text-xs text-muted-foreground ${wrapText}`}>{task.room}</p>
              ) : null}
              {task.outcome ? <p>Outcome: {outcomeLabel(task.outcome)}</p> : null}
              {task.error ? <p className="text-destructive">{task.error}</p> : null}
              {editable && isDemo ? <DemoUnavailable className="pt-1 text-xs text-muted-foreground" /> : null}
              {editable && !isDemo ? (
                <div className="flex flex-col gap-2 pt-1 sm:flex-row sm:flex-wrap">
                  <Button
                    type="button"
                    size="sm"
                    variant="accent"
                    disabled={dialPending}
                    onClick={() => onDial(task.id)}
                  >
                    Dial now
                  </Button>
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button type="button" size="sm" variant="outline">
                        More actions
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      <DropdownMenuItem onSelect={startEdit}>Edit</DropdownMenuItem>
                      <DropdownMenuItem
                        variant="destructive"
                        onSelect={() => setCancelOpen(true)}
                      >
                        Cancel task
                      </DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
                </div>
              ) : null}
              {dialError && dialTaskId === task.id ? (
                <p className="text-xs text-destructive">{errMessage(dialError)}</p>
              ) : null}
            </>
          )}
        </CardContent>
      </Card>

      <ConfirmDialog
        open={cancelOpen}
        onOpenChange={setCancelOpen}
        title="Cancel queued call?"
        description={`Remove ${task.lead_name || task.phone} from the queue. The task stays in history as cancelled.`}
        confirmLabel="Cancel task"
        loading={cancelTask.isPending}
        onConfirm={() => cancelTask.mutate()}
      />
    </>
  );
}

export function QueuePage() {
  const qc = useQueryClient();
  const isDemo = useIsDemo();
  const tasks = useQuery({
    queryKey: ["call-tasks"],
    queryFn: async () => {
      const res = await api<{ tasks: CallTask[] }>("/api/call-tasks");
      return res.tasks || [];
    },
    refetchInterval: 5000,
  });

  const dial = useMutation({
    mutationFn: (id: string) =>
      api<{ task: CallTask; dispatch: { room: string; phone: string } }>(
        `/api/call-tasks/${id}/dial`,
        { method: "POST" },
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["call-tasks"] }),
  });

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Voice"
        title="Call queue"
        description="People waiting for a call. Dial one now, edit the details, or take them off the list."
      />

      {tasks.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errMessage(tasks.error)}
        </p>
      ) : null}

      {tasks.isPending ? (
        <ListSkeleton rows={6} />
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {(tasks.data || []).map((task) => (
              <TaskCard
                key={task.id}
                task={task}
                onDial={(id) => dial.mutate(id)}
                dialPending={dial.isPending}
                dialError={dial.isError ? dial.error : null}
                dialTaskId={dial.variables}
                isDemo={isDemo}
              />
            ))}
          </div>

          {!(tasks.data || []).length ? (
            <p className="text-sm text-muted-foreground">
              No calls waiting yet. When a lead is handed off for a call, it shows up here.
            </p>
          ) : null}
        </>
      )}
    </div>
  );
}
