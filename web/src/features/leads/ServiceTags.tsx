import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import type { ListService } from "@/features/leads/brief/types";
import { useIsPhone } from "@/lib/useIsPhone";

function ServiceTag({
  svc,
  phone,
  open,
  onToggle,
}: {
  svc: ListService;
  phone: boolean;
  open: boolean;
  onToggle: () => void;
}) {
  const offered = svc.offered !== false;
  const reason = svc.reason || "No reason given.";
  const extra = offered ? "" : " Not in your services.";

  const tag = (
    <button
      type="button"
      className="inline-flex max-w-full outline-none focus-visible:ring-2 focus-visible:ring-accent/40 max-sm:active:opacity-70"
      aria-label={`${svc.label}: ${reason}${extra}`}
      aria-expanded={phone ? open : undefined}
      onClick={phone ? onToggle : undefined}
    >
      <Badge variant={offered ? "outline" : "warn"}>
        {svc.label}
        {!offered ? <span className="sr-only">, not in your services</span> : null}
      </Badge>
    </button>
  );

  if (phone) return tag;

  return (
    <Tooltip>
      <TooltipTrigger asChild>{tag}</TooltipTrigger>
      <TooltipContent className="w-56 p-2 text-xs font-normal normal-case tracking-normal">
        <p>{reason}</p>
        {!offered ? <p className="mt-1 text-warn">Not in your services.</p> : null}
      </TooltipContent>
    </Tooltip>
  );
}

export function ServiceTags({ services }: { services: ListService[] | undefined }) {
  const rows = services ?? [];
  const phone = useIsPhone();
  const [openKey, setOpenKey] = useState<string | null>(null);
  if (!rows.length) return <span className="text-muted-foreground">—</span>;

  const open = rows.find((svc) => svc.key === openKey);
  const reason = open ? open.reason || "No reason given." : "";
  const extra = open && open.offered === false ? " Not in your services." : "";

  const list = (
    <ul className="flex flex-row flex-wrap items-center gap-1.5 lg:flex-nowrap">
      {rows.map((svc) => (
        <li key={svc.key}>
          <ServiceTag
            svc={svc}
            phone={phone}
            open={openKey === svc.key}
            onToggle={() => setOpenKey((current) => (current === svc.key ? null : svc.key))}
          />
        </li>
      ))}
    </ul>
  );

  if (phone) {
    return (
      <div>
        {list}
        {open ? (
          <p className="mt-2 text-sm text-ink/80">
            {reason}
            {extra}
          </p>
        ) : null}
      </div>
    );
  }

  return <TooltipProvider>{list}</TooltipProvider>;
}
