import { useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { PageHeader } from "@/features/insights/PageHeader";
import { errMessage } from "@/features/voice/err";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ListSkeleton, PanelSkeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { FunnelInsight } from "@/lib/types";

export function FunnelPage() {
  const funnel = useQuery({
    queryKey: ["insights", "funnel"],
    queryFn: () => api<FunnelInsight>("/api/insights/funnel"),
  });

  const chartData = (funnel.data?.lifecycle || []).map((row) => ({
    stage: row.stage || "unknown",
    count: Number(row.count) || 0,
  }));

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Insights"
        title="Funnel"
        description="GET /api/insights/funnel — lifecycle stage counts across businesses."
      />

      {funnel.isError ? <p className="text-sm text-danger">{errMessage(funnel.error)}</p> : null}

      {funnel.isPending ? (
        <div className="space-y-4">
          <PanelSkeleton lines={8} className="min-h-72" />
          <ListSkeleton rows={5} />
        </div>
      ) : (
      <>
      <Card className="reveal">
        <CardHeader>
          <CardTitle>Lifecycle stages</CardTitle>
          <CardDescription>
            {funnel.data?.campaignId
              ? `Campaign ${funnel.data.campaignId}`
              : "All campaigns"}
          </CardDescription>
        </CardHeader>
        <CardContent>
          {chartData.length ? (
            <div className="h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} margin={{ top: 8, right: 8, left: 0, bottom: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--color-line)" />
                  <XAxis
                    dataKey="stage"
                    tick={{ fontSize: 11, fill: "var(--color-ink)" }}
                    interval={0}
                    angle={-20}
                    textAnchor="end"
                    height={60}
                  />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                  <Tooltip
                    contentStyle={{
                      border: "1px solid var(--color-line)",
                      background: "var(--color-panel)",
                      fontSize: 12,
                    }}
                  />
                  <Bar dataKey="count" fill="var(--color-accent)" radius={[2, 2, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <p className="text-sm text-ink/50">No lifecycle data yet.</p>
          )}
        </CardContent>
      </Card>

      <div className="border border-line bg-panel/95">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Stage</TableHead>
              <TableHead>Count</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {chartData.map((row) => (
              <TableRow key={row.stage}>
                <TableCell className="font-mono text-xs">{row.stage}</TableCell>
                <TableCell className="font-mono">{row.count}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      </>
      )}
    </div>
  );
}
