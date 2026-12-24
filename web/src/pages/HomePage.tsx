import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ListSkeleton, PanelSkeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { Appointment, Business, CallTask, Campaign } from "@/lib/types";
import { VerdictBadge } from "@/features/leads/brief/VerdictBadge";
import { tapLink, wrapText } from "@/features/phone/wrap";

function todayStamp(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function isToday(dateStr: string): boolean {
  const raw = (dateStr || "").trim();
  if (!raw) return false;
  if (raw.slice(0, 10) === todayStamp()) return true;
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) return false;
  const now = new Date();
  return (
    parsed.getFullYear() === now.getFullYear() &&
    parsed.getMonth() === now.getMonth() &&
    parsed.getDate() === now.getDate()
  );
}

function waitingCalls(tasks: CallTask[]): CallTask[] {
  return tasks.filter((task) => task.status === "queued");
}

export function HomePage() {
  const campaigns = useQuery({
    queryKey: ["campaigns"],
    queryFn: async () => {
      const res = await api.get<{ ok: boolean; campaigns: Campaign[] }>("/api/campaigns");
      return res.campaigns ?? [];
    },
  });

  const businesses = useQuery({
    queryKey: ["businesses", { limit: 1 }],
    queryFn: async () => {
      const res = await api.get<{ ok: boolean; items: Business[]; total: number }>(
        "/api/businesses?limit=1",
      );
      return { items: res.items ?? [], total: res.total ?? 0 };
    },
  });

  const strong = useQuery({
    queryKey: ["businesses", { verdict: "strong", home: true }],
    queryFn: async () => {
      const res = await api.get<{ ok: boolean; items: Business[]; total: number }>(
        "/api/businesses?verdict=strong&limit=6",
      );
      return { items: res.items ?? [], total: res.total ?? 0 };
    },
  });

  const tasks = useQuery({
    queryKey: ["call-tasks"],
    queryFn: async () => {
      const res = await api<{ tasks: CallTask[] }>("/api/call-tasks");
      return res.tasks || [];
    },
  });

  const bookings = useQuery({
    queryKey: ["appointments"],
    queryFn: () => api<Appointment[]>("/api/appointments?limit=50"),
  });

  const pending =
    campaigns.isPending ||
    businesses.isPending ||
    strong.isPending ||
    tasks.isPending ||
    bookings.isPending;

  const campaignRows = campaigns.data ?? [];
  const businessTotal = businesses.data?.total ?? 0;
  const strongRows = strong.data?.items ?? [];
  const strongTotal = strong.data?.total ?? 0;
  const queued = waitingCalls(tasks.data ?? []);
  const todayBookings = (bookings.data ?? []).filter(
    (row) => isToday(row.date) && (row.status || "").toLowerCase() !== "cancelled",
  );

  const loadError =
    campaigns.error || businesses.error || strong.error || tasks.error || bookings.error;
  const error =
    loadError instanceof Error ? loadError.message : loadError ? "Could not load today." : null;

  let nextHref = "/leads/campaigns";
  let nextLabel = "Create a campaign";
  let nextCopy = "Start by naming a search: the place and the kind of business you want.";
  if (campaignRows.length && businessTotal === 0) {
    nextHref = `/leads/campaigns/${campaignRows[0].id}`;
    nextLabel = "Find leads";
    nextCopy = "You have a campaign. Run it to collect businesses you can contact.";
  } else if (strongTotal > 0) {
    nextHref = "/leads/businesses?verdict=strong";
    nextLabel = "Review strong leads";
    nextCopy = "These businesses look worth your time. Open one and decide who to contact.";
  } else if (queued.length > 0) {
    nextHref = "/voice/queue";
    nextLabel = "Open the call queue";
    nextCopy = "Calls are waiting. Dial the next person when you are ready.";
  } else if (todayBookings.length > 0) {
    nextHref = "/voice/bookings";
    nextLabel = "See today's bookings";
    nextCopy = "You have calls booked today. Check the times before you start.";
  } else if (businessTotal > 0) {
    nextHref = "/leads/businesses";
    nextLabel = "Review businesses";
    nextCopy = "Leads are in. Check verdicts and pick who to contact next.";
  } else if (campaignRows.length) {
    nextHref = "/leads/campaigns";
    nextLabel = "Open campaigns";
    nextCopy = "Nothing is waiting yet. Open a campaign and find more leads.";
  }

  return (
    <div className="space-y-6">
      <header className="reveal">
        <p className="text-[0.7rem] font-semibold uppercase tracking-[0.14em] text-primary">
          Today
        </p>
        <h1 className="font-display mt-1 text-3xl font-semibold tracking-tight text-foreground wrap-anywhere break-words">
          Start of the day
        </h1>
        <p className="mt-2 max-w-xl text-sm text-muted-foreground">
          Strong leads to contact, calls waiting, and bookings on the calendar.
        </p>
      </header>

      {error ? (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      ) : null}

      {pending ? (
        <div className="space-y-4">
          <div className="grid grid-cols-3 gap-2 sm:gap-3">
            <PanelSkeleton lines={2} />
            <PanelSkeleton lines={2} />
            <PanelSkeleton lines={2} />
          </div>
          <ListSkeleton rows={4} />
        </div>
      ) : (
        <>
          <div className="grid grid-cols-3 gap-2 sm:gap-3">
            <Link to="/leads/businesses?verdict=strong" className="block">
              <Card className="h-full transition-colors hover:border-primary/50">
                <CardHeader className="pb-2">
                  <CardDescription>Strong leads</CardDescription>
                  <CardTitle className="font-display text-3xl tabular-nums">{strongTotal}</CardTitle>
                </CardHeader>
              </Card>
            </Link>
            <Link to="/voice/queue" className="block">
              <Card className="h-full transition-colors hover:border-primary/50">
                <CardHeader className="pb-2">
                  <CardDescription>Calls waiting</CardDescription>
                  <CardTitle className="font-display text-3xl tabular-nums">{queued.length}</CardTitle>
                </CardHeader>
              </Card>
            </Link>
            <Link to="/voice/bookings" className="block">
              <Card className="h-full transition-colors hover:border-primary/50">
                <CardHeader className="pb-2">
                  <CardDescription>Bookings today</CardDescription>
                  <CardTitle className="font-display text-3xl tabular-nums">
                    {todayBookings.length}
                  </CardTitle>
                </CardHeader>
              </Card>
            </Link>
          </div>

          <Card className="reveal">
            <CardHeader>
              <CardTitle>Next step</CardTitle>
              <CardDescription>{nextCopy}</CardDescription>
            </CardHeader>
            <CardContent>
              <Button asChild>
                <Link to={nextHref}>{nextLabel}</Link>
              </Button>
            </CardContent>
          </Card>

          <div className="grid gap-4 lg:grid-cols-3">
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Strong leads to contact</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                {strongRows.length ? (
                  <ul className="space-y-3">
                    {strongRows.map((biz) => (
                      <li key={biz.id} className="min-w-0">
                        <Link
                          to={`/leads/businesses/${biz.id}`}
                          className={`${tapLink} font-medium text-accent hover:underline`}
                        >
                          {biz.name}
                        </Link>
                        <div className="mt-1">
                          <VerdictBadge verdict={biz.verdict} score={biz.verdict_score} />
                        </div>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-muted-foreground">
                    No strong leads yet. Check the verdicts in a campaign to see who is worth a call.
                  </p>
                )}
                {strongTotal > strongRows.length ? (
                  <Link
                    to="/leads/businesses?verdict=strong"
                    className={`${tapLink} text-sm text-accent hover:underline`}
                  >
                    See all strong leads
                  </Link>
                ) : null}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-base">Calls waiting</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                {queued.length ? (
                  <ul className="space-y-3">
                    {queued.slice(0, 6).map((task) => (
                      <li key={task.id}>
                        <p className={`font-medium ${wrapText}`}>{task.lead_name || task.company_name || "Lead"}</p>
                        <p className={`font-mono text-xs text-muted-foreground ${wrapText}`}>{task.phone}</p>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-muted-foreground">
                    No calls waiting. When a lead is ready for a call, it shows up here.
                  </p>
                )}
                {queued.length ? (
                  <Link to="/voice/queue" className={`${tapLink} text-sm text-accent hover:underline`}>
                    Open the call queue
                  </Link>
                ) : null}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-base">Bookings today</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                {todayBookings.length ? (
                  <ul className="space-y-3">
                    {todayBookings.map((row) => (
                      <li key={row.id}>
                        <p className={`font-medium ${wrapText}`}>{row.name}</p>
                        <p className={`text-xs text-muted-foreground ${wrapText}`}>
                          {row.time}
                          {row.timezone ? ` · ${row.timezone}` : ""}
                          {row.service ? ` · ${row.service}` : ""}
                        </p>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-muted-foreground">
                    No bookings today. When a call books a time, it shows up here.
                  </p>
                )}
                {todayBookings.length ? (
                  <Link to="/voice/bookings" className={`${tapLink} text-sm text-accent hover:underline`}>
                    See all bookings
                  </Link>
                ) : null}
              </CardContent>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
