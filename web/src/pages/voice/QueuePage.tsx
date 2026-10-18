import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PageHeader } from "@/features/voice/PageHeader";
import { errMessage } from "@/features/voice/err";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ListSkeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { CallTask } from "@/lib/types";

function statusVariant(status: string): "accent" | "ok" | "warn" | "danger" | "outline" {
  if (status === "queued") return "accent";
  if (status === "dialing") return "warn";
  if (status === "completed" || status === "booked") return "ok";
  if (status === "failed") return "danger";
  return "outline";
}

export function QueuePage() {
  const qc = useQueryClient();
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
        description="Scout handoffs and queued outbound tasks. Dial uses session auth (POST /api/call-tasks/:id/dial)."
      />

      {tasks.isError ? (
        <p className="text-sm text-danger">{errMessage(tasks.error)}</p>
      ) : null}

      {tasks.isPending ? (
        <ListSkeleton rows={6} />
      ) : (
      <>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {(tasks.data || []).map((task) => (
          <Card key={task.id} className="reveal">
            <CardHeader className="pb-2">
              <div className="flex items-start justify-between gap-2">
                <CardTitle className="text-base">
                  {task.lead_name || task.company_name || "Lead"}
                </CardTitle>
                <Badge variant={statusVariant(task.status)}>{task.status}</Badge>
              </div>
              <CardDescription className="font-mono">{task.phone}</CardDescription>
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              {task.company_name ? <p>{task.company_name}</p> : null}
              {task.messaging_angle ? (
                <p className="text-ink/55">Angle: {task.messaging_angle}</p>
              ) : null}
              {task.call_opener ? (
                <p className="font-mono text-xs text-ink/60 line-clamp-3">{task.call_opener}</p>
              ) : null}
              {task.room ? (
                <p className="font-mono text-xs text-ink/40">room {task.room}</p>
              ) : null}
              {task.outcome ? <p>Outcome: {task.outcome}</p> : null}
              {task.error ? <p className="text-danger">{task.error}</p> : null}
              {(task.status === "queued" || task.status === "failed") && (
                <Button
                  type="button"
                  size="sm"
                  variant="accent"
                  disabled={dial.isPending}
                  onClick={() => dial.mutate(task.id)}
                >
                  Dial now
                </Button>
              )}
              {dial.isError && dial.variables === task.id ? (
                <p className="text-xs text-danger">{errMessage(dial.error)}</p>
              ) : null}
            </CardContent>
          </Card>
        ))}
      </div>

      {!(tasks.data || []).length ? (
        <p className="text-sm text-ink/50">
          No call tasks yet. Scout voice handoffs land here via machine Bearer POST /api/call-tasks.
        </p>
      ) : null}
      </>
      )}
    </div>
  );
}
