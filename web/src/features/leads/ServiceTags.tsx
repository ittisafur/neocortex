import { Badge } from "@/components/ui/badge";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import type { ListService } from "@/features/leads/brief/types";

function ServiceTag({ svc }: { svc: ListService }) {
  const offered = svc.offered !== false;
  const reason = svc.reason || "No reason given.";
  const extra = offered ? "" : " Not in your services.";

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          className="inline-flex max-w-full outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
          aria-label={`${svc.label}: ${reason}${extra}`}
        >
          <Badge variant={offered ? "outline" : "warn"}>
            {svc.label}
            {!offered ? <span className="sr-only">, not in your services</span> : null}
          </Badge>
        </button>
      </TooltipTrigger>
      <TooltipContent className="w-56 p-2 text-xs font-normal normal-case tracking-normal">
        <p>{reason}</p>
        {!offered ? <p className="mt-1 text-warn">Not in your services.</p> : null}
      </TooltipContent>
    </Tooltip>
  );
}

export function ServiceTags({ services }: { services: ListService[] | undefined }) {
  const rows = services ?? [];
  if (!rows.length) return <span className="text-muted-foreground">—</span>;

  return (
    <TooltipProvider>
      <ul className="flex flex-row flex-wrap items-center gap-1.5 lg:flex-nowrap">
        {rows.map((svc) => (
          <li key={svc.key}>
            <ServiceTag svc={svc} />
          </li>
        ))}
      </ul>
    </TooltipProvider>
  );
}
