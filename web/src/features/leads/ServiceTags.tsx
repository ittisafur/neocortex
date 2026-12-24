import { useState } from "react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";
import type { ListService } from "@/features/leads/brief/types";

function ServiceTag({ svc }: { svc: ListService }) {
  const [open, setOpen] = useState(false);
  const offered = svc.offered !== false;
  const reason = svc.reason || "No reason given.";
  const extra = offered ? "" : " Not in your services.";

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          className={cn(
            "inline-flex max-w-full items-center border px-2 py-0.5 text-[0.65rem] font-semibold uppercase tracking-wider outline-none focus-visible:ring-2 focus-visible:ring-accent/40",
            offered ? "border-line text-ink/80" : "border-warn/50 text-warn",
          )}
          aria-label={`${svc.label}: ${reason}${extra}`}
          onMouseEnter={() => setOpen(true)}
          onMouseLeave={() => setOpen(false)}
          onFocus={() => setOpen(true)}
          onBlur={() => setOpen(false)}
        >
          {svc.label}
          {!offered ? <span className="sr-only">, not in your services</span> : null}
        </button>
      </PopoverTrigger>
      <PopoverContent
        className="w-56 p-2 text-xs font-normal normal-case tracking-normal"
        onOpenAutoFocus={(e) => e.preventDefault()}
        onCloseAutoFocus={(e) => e.preventDefault()}
      >
        <p>{reason}</p>
        {!offered ? <p className="mt-1 text-warn">Not in your services.</p> : null}
      </PopoverContent>
    </Popover>
  );
}

export function ServiceTags({ services }: { services: ListService[] | undefined }) {
  const rows = services ?? [];
  if (!rows.length) return <span className="text-ink/40">—</span>;

  return (
    <ul className="flex max-w-xs flex-wrap gap-1.5">
      {rows.map((svc) => (
        <li key={svc.key}>
          <ServiceTag svc={svc} />
        </li>
      ))}
    </ul>
  );
}
