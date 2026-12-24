import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { tapLink, wrapText } from "@/features/phone/wrap";

export function PageHeader({
  backTo,
  backLabel,
  title,
  subtitle,
  actions,
}: {
  backTo?: string;
  backLabel?: string;
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="reveal flex flex-wrap items-start justify-between gap-4">
      <div className="min-w-0 max-w-full">
        {backTo ? (
          <Link
            to={backTo}
            className={`${tapLink} text-xs font-medium uppercase tracking-[0.1em] text-muted-foreground transition hover:text-accent`}
          >
            ← {backLabel ?? "Back"}
          </Link>
        ) : null}
        <h1
          className={`font-display text-3xl font-bold tracking-tight ${wrapText} ${backTo ? "mt-2" : ""}`}
        >
          {title}
        </h1>
        {subtitle ? <div className={`mt-1 text-sm text-muted-foreground ${wrapText}`}>{subtitle}</div> : null}
      </div>
      {actions ? <div className="flex w-full flex-wrap gap-2 sm:w-auto">{actions}</div> : null}
    </div>
  );
}
