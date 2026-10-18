import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { PageHeader } from "@/features/voice/PageHeader";
import { errMessage } from "@/features/voice/err";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ListSkeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { CallLog } from "@/lib/types";

function outcomeVariant(outcome: string): "ok" | "danger" | "warn" | "outline" | "accent" {
  if (outcome === "booked") return "ok";
  if (outcome === "no_answer" || outcome === "failed" || outcome === "operator_dropped")
    return "danger";
  if (outcome === "voicemail" || outcome === "callback_requested") return "warn";
  if (outcome) return "accent";
  return "accent";
}

function outcomeLabel(outcome: string, reason: string): string {
  if (outcome) return outcome;
  if (reason === "dialing") return "in_progress";
  return "in_progress";
}

function formatDuration(seconds: number): string {
  if (!seconds) return "—";
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return m > 0 ? `${m}m ${s}s` : `${s}s`;
}

export function CallsPage() {
  const [filter, setFilter] = useState("");
  const calls = useQuery({
    queryKey: ["calls"],
    queryFn: () => api<CallLog[]>("/api/calls?limit=50"),
    refetchInterval: 5_000,
  });

  const rows = useMemo(() => {
    const list = calls.data || [];
    const q = filter.trim().toLowerCase();
    if (!q) return list;
    return list.filter((c) =>
      `${c.outcome} ${c.reason} ${c.phone_number} ${c.lead_name} ${c.room}`
        .toLowerCase()
        .includes(q),
    );
  }, [calls.data, filter]);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Voice"
        title="Call log"
        description="GET /api/calls — recent outbound outcomes and transcripts."
      />

      <div className="max-w-sm">
        <Input
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="Filter outcome, phone, name…"
        />
      </div>

      {calls.isError ? <p className="text-sm text-danger">{errMessage(calls.error)}</p> : null}

      {calls.isPending ? (
        <ListSkeleton rows={8} />
      ) : (
      <div className="border border-line bg-panel/95">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>When</TableHead>
              <TableHead>Phone</TableHead>
              <TableHead>Lead</TableHead>
              <TableHead>Outcome</TableHead>
              <TableHead>Duration</TableHead>
              <TableHead>Room</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((call) => (
              <TableRow key={call.id}>
                <TableCell className="font-mono text-xs whitespace-nowrap">
                  {call.timestamp ? new Date(call.timestamp).toLocaleString() : "—"}
                </TableCell>
                <TableCell className="font-mono text-xs">{call.phone_number}</TableCell>
                <TableCell>{call.lead_name || "—"}</TableCell>
                <TableCell>
                  <div className="space-y-1">
                    <Badge variant={outcomeVariant(call.outcome || "")}>
                      {outcomeLabel(call.outcome || "", call.reason || "")}
                    </Badge>
                    {call.reason && call.reason !== "dialing" ? (
                      <p className="text-xs text-ink/45 line-clamp-2">{call.reason}</p>
                    ) : null}
                  </div>
                </TableCell>
                <TableCell className="font-mono text-xs">
                  {formatDuration(call.duration_seconds || 0)}
                </TableCell>
                <TableCell className="font-mono text-xs text-ink/50">{call.room || "—"}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {!rows.length ? (
          <p className="p-4 text-sm text-ink/50">No calls yet.</p>
        ) : null}
      </div>
      )}
    </div>
  );
}
