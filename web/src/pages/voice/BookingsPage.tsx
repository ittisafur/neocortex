import { useQuery } from "@tanstack/react-query";
import { PageHeader } from "@/features/voice/PageHeader";
import { errMessage } from "@/features/voice/err";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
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
import { DesktopOnly, EmptyRecord, PhoneOnly, RecordCard } from "@/features/phone/RecordCards";
import { wrapText } from "@/features/phone/wrap";

type AppointmentWithCall = Appointment & { call_id?: string | null };

function bookingStatusLabel(status: string): string {
  const s = (status || "").toLowerCase();
  if (s === "booked") return "Booked";
  if (s === "cancelled") return "Cancelled";
  if (s === "completed") return "Completed";
  return status || "—";
}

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
        description="Saved appointments from calls. A later dropped call on the same number is not a booking."
      />

      {bookings.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errMessage(bookings.error)}
        </p>
      ) : null}

      {bookings.isPending ? (
        <ListSkeleton rows={8} />
      ) : (
        <>
          <PhoneOnly>
            {(bookings.data || []).length ? (
              (bookings.data || []).map((row) => (
                <RecordCard
                  key={row.id}
                  title={row.name}
                  fields={[
                    { label: "Phone", value: row.phone },
                    { label: "Date", value: row.date },
                    {
                      label: "Time",
                      value: `${row.time}${row.timezone ? ` ${row.timezone}` : ""}`,
                    },
                    { label: "Service", value: row.service || "—" },
                    {
                      label: "Status",
                      value: (
                        <Badge variant={row.status === "booked" ? "ok" : "outline"}>
                          {bookingStatusLabel(row.status || "")}
                        </Badge>
                      ),
                    },
                    { label: "From a call", value: row.call_id ? "Yes" : "—" },
                  ]}
                />
              ))
            ) : (
              <EmptyRecord>No bookings yet. When a call books a time, it shows up here.</EmptyRecord>
            )}
          </PhoneOnly>
          <DesktopOnly>
            <Card>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Name</TableHead>
                    <TableHead>Phone</TableHead>
                    <TableHead>Date</TableHead>
                    <TableHead>Time</TableHead>
                    <TableHead>Service</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>From a call</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {(bookings.data || []).map((row) => (
                    <TableRow key={row.id}>
                      <TableCell className={`font-medium ${wrapText}`}>{row.name}</TableCell>
                      <TableCell className={`font-mono text-xs ${wrapText}`}>{row.phone}</TableCell>
                      <TableCell className="font-mono text-xs">{row.date}</TableCell>
                      <TableCell className="font-mono text-xs">
                        {row.time}
                        {row.timezone ? (
                          <span className="ml-1 text-muted-foreground">{row.timezone}</span>
                        ) : null}
                      </TableCell>
                      <TableCell className={wrapText}>{row.service || "—"}</TableCell>
                      <TableCell>
                        <Badge variant={row.status === "booked" ? "ok" : "outline"}>
                          {bookingStatusLabel(row.status || "")}
                        </Badge>
                      </TableCell>
                      <TableCell className="text-sm text-muted-foreground">
                        {row.call_id ? "Yes" : "—"}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              {!(bookings.data || []).length ? (
                <p className="p-4 text-sm text-muted-foreground">
                  No bookings yet. When a call books a time, it shows up here.
                </p>
              ) : null}
            </Card>
          </DesktopOnly>
        </>
      )}
    </div>
  );
}
