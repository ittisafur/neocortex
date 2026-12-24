import { useQuery } from "@tanstack/react-query";
import { PageHeader } from "@/features/insights/PageHeader";
import { errMessage } from "@/features/voice/err";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { PanelSkeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { SegmentsInsight } from "@/lib/types";
import { DesktopOnly, PhoneOnly, RecordCard } from "@/features/phone/RecordCards";
import { wrapText } from "@/features/phone/wrap";

function listingLabel(status: string): string {
  const s = (status || "").toLowerCase();
  if (s === "claimed") return "Claimed";
  if (s === "unclaimed") return "Unclaimed";
  if (s === "unknown" || !s) return "Unknown";
  return status.replaceAll("_", " ");
}

export function SegmentsPage() {
  const segments = useQuery({
    queryKey: ["insights", "segments"],
    queryFn: () => api<SegmentsInsight>("/api/insights/segments"),
  });

  const data = segments.data;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Insights"
        title="Segments"
        description="Where leads come from, whether the Google listing is claimed, and how scores group."
      />

      {segments.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errMessage(segments.error)}
        </p>
      ) : null}

      {segments.isPending ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <PanelSkeleton lines={6} />
          <PanelSkeleton lines={6} />
          <PanelSkeleton lines={5} />
          <PanelSkeleton lines={5} />
        </div>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card className="reveal">
            <CardHeader>
              <CardTitle className="text-base">By industry</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              <PhoneOnly className="p-4">
                {(data?.byIndustry || []).map((row) => (
                  <RecordCard
                    key={row.industry}
                    title={row.industry}
                    fields={[
                      { label: "Leads", value: row.leads },
                      { label: "Engaged", value: row.engaged },
                      { label: "Booked", value: row.booked },
                    ]}
                  />
                ))}
              </PhoneOnly>
              <DesktopOnly>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Industry</TableHead>
                      <TableHead>Leads</TableHead>
                      <TableHead>Engaged</TableHead>
                      <TableHead>Booked</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {(data?.byIndustry || []).map((row) => (
                      <TableRow key={row.industry}>
                        <TableCell className={wrapText}>{row.industry}</TableCell>
                        <TableCell className="font-mono">{row.leads}</TableCell>
                        <TableCell className="font-mono">{row.engaged}</TableCell>
                        <TableCell className="font-mono">{row.booked}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </DesktopOnly>
              {data && !data.byIndustry?.length ? (
                <p className="p-4 text-sm text-muted-foreground">No industry rows yet.</p>
              ) : null}
            </CardContent>
          </Card>

          <Card className="reveal reveal-delay-1">
            <CardHeader>
              <CardTitle className="text-base">By geography</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              <PhoneOnly className="p-4">
                {(data?.byGeo || []).map((row, i) => (
                  <RecordCard
                    key={`${row.state}-${row.city}-${i}`}
                    title={row.city || row.state}
                    fields={[
                      { label: "State", value: row.state },
                      { label: "City", value: row.city },
                      { label: "Leads", value: row.leads },
                      { label: "Booked", value: row.booked },
                    ]}
                  />
                ))}
              </PhoneOnly>
              <DesktopOnly>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>State</TableHead>
                      <TableHead>City</TableHead>
                      <TableHead>Leads</TableHead>
                      <TableHead>Booked</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {(data?.byGeo || []).map((row, i) => (
                      <TableRow key={`${row.state}-${row.city}-${i}`}>
                        <TableCell className={wrapText}>{row.state}</TableCell>
                        <TableCell className={wrapText}>{row.city}</TableCell>
                        <TableCell className="font-mono">{row.leads}</TableCell>
                        <TableCell className="font-mono">{row.booked}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </DesktopOnly>
              {data && !data.byGeo?.length ? (
                <p className="p-4 text-sm text-muted-foreground">No places recorded yet.</p>
              ) : null}
            </CardContent>
          </Card>

          <Card className="reveal reveal-delay-2">
            <CardHeader>
              <CardTitle className="text-base">By Google listing</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              <PhoneOnly className="p-4">
                {(data?.byGbp || []).map((row) => (
                  <RecordCard
                    key={row.gbp_claim_status}
                    title={listingLabel(row.gbp_claim_status)}
                    fields={[
                      { label: "Leads", value: row.leads },
                      { label: "Booked", value: row.booked },
                    ]}
                  />
                ))}
              </PhoneOnly>
              <DesktopOnly>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Listing</TableHead>
                      <TableHead>Leads</TableHead>
                      <TableHead>Booked</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {(data?.byGbp || []).map((row) => (
                      <TableRow key={row.gbp_claim_status}>
                        <TableCell>{listingLabel(row.gbp_claim_status)}</TableCell>
                        <TableCell className="font-mono">{row.leads}</TableCell>
                        <TableCell className="font-mono">{row.booked}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </DesktopOnly>
              {data && !data.byGbp?.length ? (
                <p className="p-4 text-sm text-muted-foreground">No listing rows yet.</p>
              ) : null}
            </CardContent>
          </Card>

          <Card className="reveal reveal-delay-3">
            <CardHeader>
              <CardTitle className="text-base">By score band</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              <PhoneOnly className="p-4">
                {(data?.byScore || []).map((row) => (
                  <RecordCard
                    key={row.score_band}
                    title={row.score_band}
                    fields={[
                      { label: "Leads", value: row.leads },
                      { label: "Booked", value: row.booked },
                    ]}
                  />
                ))}
              </PhoneOnly>
              <DesktopOnly>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Band</TableHead>
                      <TableHead>Leads</TableHead>
                      <TableHead>Booked</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {(data?.byScore || []).map((row) => (
                      <TableRow key={row.score_band}>
                        <TableCell className={wrapText}>{row.score_band}</TableCell>
                        <TableCell className="font-mono">{row.leads}</TableCell>
                        <TableCell className="font-mono">{row.booked}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </DesktopOnly>
              {data && !data.byScore?.length ? (
                <p className="p-4 text-sm text-muted-foreground">No score bands yet.</p>
              ) : null}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
