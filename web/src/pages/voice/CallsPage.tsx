import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { PageHeader } from "@/features/voice/PageHeader";
import { errMessage } from "@/features/voice/err";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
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
import { DesktopOnly, EmptyRecord, PhoneOnly, RecordCard } from "@/features/phone/RecordCards";
import { wrapText } from "@/features/phone/wrap";

function outcomeVariant(outcome: string): "ok" | "danger" | "warn" | "outline" | "accent" {
  if (outcome === "booked") return "ok";
  if (outcome === "no_answer" || outcome === "failed" || outcome === "operator_dropped")
    return "danger";
  if (outcome === "voicemail" || outcome === "callback_requested") return "warn";
  if (outcome) return "accent";
  return "accent";
}

function outcomeLabel(outcome: string, reason: string): string {
  const value = outcome || (reason === "dialing" ? "in_progress" : "in_progress");
  if (value === "booked") return "Booked";
  if (value === "no_answer") return "No answer";
  if (value === "failed") return "Failed";
  if (value === "abandoned") return "Abandoned";
  if (value === "disconnected") return "Disconnected";
  if (value === "not_interested") return "Not interested";
  if (value === "wrong_number") return "Wrong number";
  if (value === "voicemail") return "Voicemail";
  if (value === "callback_requested") return "Callback requested";
  if (value === "operator_dropped") return "Cancelled";
  if (value === "in_progress") return "In progress";
  return value.replaceAll("_", " ");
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
        description="Recent outbound calls, how they ended, and who you reached."
      />

      <div className="w-full max-w-sm space-y-1.5">
        <Label htmlFor="call-filter">Filter calls</Label>
        <Input
          id="call-filter"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="Outcome, phone, name…"
        />
      </div>

      {calls.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errMessage(calls.error)}
        </p>
      ) : null}

      {calls.isPending ? (
        <ListSkeleton rows={8} />
      ) : (
        <>
          <PhoneOnly>
            {rows.length ? (
              rows.map((call) => (
                <RecordCard
                  key={call.id}
                  title={call.lead_name || call.phone_number || "Call"}
                  fields={[
                    {
                      label: "When",
                      value: call.timestamp ? new Date(call.timestamp).toLocaleString() : "—",
                    },
                    { label: "Phone", value: call.phone_number || "—" },
                    {
                      label: "Outcome",
                      value: (
                        <div className="space-y-1">
                          <Badge variant={outcomeVariant(call.outcome || "")}>
                            {outcomeLabel(call.outcome || "", call.reason || "")}
                          </Badge>
                          {call.reason && call.reason !== "dialing" ? (
                            <p className={`text-xs text-muted-foreground ${wrapText}`}>{call.reason}</p>
                          ) : null}
                        </div>
                      ),
                    },
                    { label: "Duration", value: formatDuration(call.duration_seconds || 0) },
                    { label: "Call", value: call.room || "—" },
                  ]}
                />
              ))
            ) : (
              <EmptyRecord>
                {filter.trim() ? "No calls match that filter." : "No calls yet. Place a call from Dial."}
              </EmptyRecord>
            )}
          </PhoneOnly>
          <DesktopOnly>
            <Card>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>When</TableHead>
                    <TableHead>Phone</TableHead>
                    <TableHead>Lead</TableHead>
                    <TableHead>Outcome</TableHead>
                    <TableHead>Duration</TableHead>
                    <TableHead>Call</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((call) => (
                    <TableRow key={call.id}>
                      <TableCell className="font-mono text-xs whitespace-nowrap">
                        {call.timestamp ? new Date(call.timestamp).toLocaleString() : "—"}
                      </TableCell>
                      <TableCell className={`font-mono text-xs ${wrapText}`}>{call.phone_number}</TableCell>
                      <TableCell className={wrapText}>{call.lead_name || "—"}</TableCell>
                      <TableCell>
                        <div className="space-y-1">
                          <Badge variant={outcomeVariant(call.outcome || "")}>
                            {outcomeLabel(call.outcome || "", call.reason || "")}
                          </Badge>
                          {call.reason && call.reason !== "dialing" ? (
                            <p className={`text-xs text-muted-foreground ${wrapText}`}>{call.reason}</p>
                          ) : null}
                        </div>
                      </TableCell>
                      <TableCell className="font-mono text-xs">
                        {formatDuration(call.duration_seconds || 0)}
                      </TableCell>
                      <TableCell className={`font-mono text-xs text-muted-foreground ${wrapText}`}>
                        {call.room || "—"}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              {!rows.length ? (
                <p className="p-4 text-sm text-muted-foreground">
                  {filter.trim() ? "No calls match that filter." : "No calls yet. Place a call from Dial."}
                </p>
              ) : null}
            </Card>
          </DesktopOnly>
        </>
      )}
    </div>
  );
}
