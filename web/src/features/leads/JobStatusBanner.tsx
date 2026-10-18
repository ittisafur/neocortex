import { Badge } from "@/components/ui/badge";
import type { Job } from "@/lib/types";

export function JobStatusBanner({ job, title }: { job: Job; title?: string }) {
  const status = (job.status || "").toLowerCase();
  const variant =
    status === "completed"
      ? "ok"
      : status === "failed"
        ? "danger"
        : status === "running"
          ? "signal"
          : "outline";

  return (
    <div className="flex flex-wrap items-center gap-3 border border-line bg-panel px-4 py-3">
      <div className="min-w-0 flex-1">
        <p className="text-[0.65rem] font-semibold uppercase tracking-[0.12em] text-ink/45">
          {title ?? "Job"}
        </p>
        <p className="mt-0.5 font-mono text-xs text-ink/70 truncate">{job.id}</p>
        {job.error ? <p className="mt-1 text-sm text-danger">{job.error}</p> : null}
      </div>
      <Badge variant={variant}>{job.status}</Badge>
      {job.type ? <span className="font-mono text-xs text-ink/40">{job.type}</span> : null}
    </div>
  );
}
