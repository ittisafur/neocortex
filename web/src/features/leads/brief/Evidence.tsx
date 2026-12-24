import type { BriefFact } from "@/features/leads/brief/types";

export function Evidence({
  ids,
  facts,
  label = "Evidence",
}: {
  ids: string[] | undefined;
  facts: Record<string, BriefFact> | undefined;
  label?: string;
}) {
  const factIds = (ids ?? []).filter(Boolean);
  if (!factIds.length) return null;

  return (
    <details className="mt-1">
      <summary className="cursor-pointer text-xs font-semibold text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40">
        {label}
        <span className="ml-1 font-normal text-ink/45">
          ({factIds.length} {factIds.length === 1 ? "fact" : "facts"})
        </span>
      </summary>
      <ul className="mt-2 max-h-64 space-y-2 overflow-y-auto border border-line/70 bg-surface/40 px-3 py-2">
        {factIds.map((id) => {
          const fact = facts?.[id];
          return (
            <li key={id} className="text-sm">
              <p className="font-medium text-ink">{fact?.label || id}</p>
              <p className="text-ink/80">{fact?.value || "Fact not in this brief."}</p>
              <p className="mt-0.5 font-mono text-xs text-ink/50">
                Source: {fact?.source || "unknown"}
              </p>
            </li>
          );
        })}
      </ul>
    </details>
  );
}
