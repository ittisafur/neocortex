import { useQuery } from "@tanstack/react-query";
import { PageHeader } from "@/features/voice/PageHeader";
import { errMessage } from "@/features/voice/err";
import { Badge } from "@/components/ui/badge";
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
import type { Appointment } from "@/lib/types";

type AppointmentWithCall = Appointment & { call_id?: string | null };

export function BookingsPage() {
  const bookings = useQuery({
    queryKey: ["appointments"],
    queryFn: () => api<AppointmentWithCall[]>("/api/appointments?limit=50"),
  });

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Voice"
        title="Bookings"
        description="GET /api/appointments — saved slots only. A later dropped call on the same number is not a booking."
      />

      {bookings.isError ? (
        <p className="text-sm text-danger">{errMessage(bookings.error)}</p>
      ) : null}

      {bookings.isPending ? (
        <ListSkeleton rows={8} />
      ) : (
      <div className="border border-line bg-panel/95">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Name</TableHead>
              <TableHead>Phone</TableHead>
              <TableHead>Date</TableHead>
              <TableHead>Time</TableHead>
              <TableHead>Service</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Call</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {(bookings.data || []).map((row) => (
              <TableRow key={row.id}>
                <TableCell className="font-medium">{row.name}</TableCell>
                <TableCell className="font-mono text-xs">{row.phone}</TableCell>
                <TableCell className="font-mono text-xs">{row.date}</TableCell>
                <TableCell className="font-mono text-xs">
                  {row.time}
                  {row.timezone ? (
                    <span className="ml-1 text-ink/40">{row.timezone}</span>
                  ) : null}
                </TableCell>
                <TableCell>{row.service || "—"}</TableCell>
                <TableCell>
                  <Badge variant={row.status === "booked" ? "ok" : "outline"}>
                    {row.status || "—"}
                  </Badge>
                </TableCell>
                <TableCell className="font-mono text-xs text-ink/45">
                  {row.call_id ? row.call_id.slice(0, 8) : "—"}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {!(bookings.data || []).length ? (
          <p className="p-4 text-sm text-ink/50">No bookings yet.</p>
        ) : null}
      </div>
      )}
    </div>
  );
}
