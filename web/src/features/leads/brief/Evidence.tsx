import { ChevronRight } from "lucide-react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import type { BriefFact } from "@/features/leads/brief/types";

/** The facts behind a claim, closed until someone asks. */
export function Evidence({
  ids,
  facts,
  label = "Proof",
}: {
  ids: string[] | undefined;
  facts: Record<string, BriefFact> | undefined;
  label?: string;
}) {
  const factIds = (ids ?? []).filter(Boolean);
  if (!factIds.length) return null;

  return (
    <Collapsible className="mt-1">
      <CollapsibleTrigger className="group flex items-center gap-1 text-xs max-sm:min-h-10 font-medium text-signal hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40">
        <ChevronRight className="size-3 transition-transform group-data-[state=open]:rotate-90" />
        {label} ({factIds.length})
      </CollapsibleTrigger>
      <CollapsibleContent>
        <ul className="mt-2 max-h-64 space-y-2 overflow-y-auto border border-border bg-background/40 px-3 py-2">
          {factIds.map((id) => {
            const fact = facts?.[id];
            return (
              <li key={id} className="text-sm">
                <p className="font-medium wrap-anywhere break-words">{fact?.label || id}</p>
                <p className="text-foreground/80 wrap-anywhere break-words">{fact?.value || "This fact is no longer stored."}</p>
                <p className="mt-0.5 text-xs text-muted-foreground wrap-anywhere break-words">From: {fact?.source || "unknown"}</p>
              </li>
            );
          })}
        </ul>
      </CollapsibleContent>
    </Collapsible>
  );
}
