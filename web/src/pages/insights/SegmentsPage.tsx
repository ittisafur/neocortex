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
        description="GET /api/insights/segments — industry, geo, GBP claim, and score bands."
      />

      {segments.isError ? (
        <p className="text-sm text-danger">{errMessage(segments.error)}</p>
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
                    <TableCell>{row.industry}</TableCell>
                    <TableCell className="font-mono">{row.leads}</TableCell>
                    <TableCell className="font-mono">{row.engaged}</TableCell>
                    <TableCell className="font-mono">{row.booked}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {data && !data.byIndustry?.length ? (
              <p className="p-4 text-sm text-ink/50">No industry rows.</p>
            ) : null}
          </CardContent>
        </Card>

        <Card className="reveal reveal-delay-1">
          <CardHeader>
            <CardTitle className="text-base">By geography</CardTitle>
          </CardHeader>
          <CardContent className="p-0">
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
                    <TableCell>{row.state}</TableCell>
                    <TableCell>{row.city}</TableCell>
                    <TableCell className="font-mono">{row.leads}</TableCell>
                    <TableCell className="font-mono">{row.booked}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {data && !data.byGeo?.length ? (
              <p className="p-4 text-sm text-ink/50">No geo rows.</p>
            ) : null}
          </CardContent>
        </Card>

        <Card className="reveal reveal-delay-2">
          <CardHeader>
            <CardTitle className="text-base">By GBP claim</CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Status</TableHead>
                  <TableHead>Leads</TableHead>
                  <TableHead>Booked</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {(data?.byGbp || []).map((row) => (
                  <TableRow key={row.gbp_claim_status}>
                    <TableCell className="font-mono text-xs">{row.gbp_claim_status}</TableCell>
                    <TableCell className="font-mono">{row.leads}</TableCell>
                    <TableCell className="font-mono">{row.booked}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>

        <Card className="reveal reveal-delay-3">
          <CardHeader>
            <CardTitle className="text-base">By score band</CardTitle>
          </CardHeader>
          <CardContent className="p-0">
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
                    <TableCell className="font-mono text-xs">{row.score_band}</TableCell>
                    <TableCell className="font-mono">{row.leads}</TableCell>
                    <TableCell className="font-mono">{row.booked}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      </div>
      )}
    </div>
  );
}
