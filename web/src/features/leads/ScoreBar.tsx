import { useId, useState } from "react";
import { formatScore, scoreBarPercent } from "@/features/leads/brief/format";

export function ScoreBar({
  score,
  explanation,
}: {
  score: number | string | null | undefined;
  explanation: Array<{ label: string; delta: number }> | undefined;
}) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const hasScore = score !== null && score !== undefined && score !== "" && Number.isFinite(Number(score));
  const pct = hasScore ? scoreBarPercent(score) : 0;
  const reasons = explanation ?? [];

  if (!hasScore) return <span className="text-ink/40">—</span>;

  return (
    <div className="min-w-28">
      <button
        type="button"
        className="flex w-full items-center gap-2 text-left outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="relative h-2 flex-1 bg-ink/10" aria-hidden>
          <span className="absolute inset-y-0 left-0 bg-accent" style={{ width: `${pct}%` }} />
        </span>
        <span className="font-mono text-xs tabular-nums">{formatScore(score)}</span>
        <span className="sr-only">
          Score {formatScore(score)}. {open ? "Hide" : "Show"} reasons.
        </span>
      </button>
      {open ? (
        <ul id={panelId} className="mt-1 space-y-0.5 text-xs text-ink/60">
          {reasons.length ? (
            reasons.map((item, i) => (
              <li key={i}>
                {item.label}: {item.delta > 0 ? "+" : ""}
                {item.delta}
              </li>
            ))
          ) : (
            <li>No score reasons recorded.</li>
          )}
        </ul>
      ) : (
        <span id={panelId} className="sr-only">
          Score reasons hidden
        </span>
      )}
    </div>
  );
}
