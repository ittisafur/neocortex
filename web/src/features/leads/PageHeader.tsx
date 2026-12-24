import type { ReactNode } from "react";
import { Link } from "react-router-dom";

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
      <div>
        {backTo ? (
          <Link
            to={backTo}
            className="text-xs font-medium uppercase tracking-[0.1em] text-muted-foreground transition hover:text-accent"
          >
            ← {backLabel ?? "Back"}
          </Link>
        ) : null}
        <h1
          className={`font-display text-3xl font-bold tracking-tight ${backTo ? "mt-2" : ""}`}
        >
          {title}
        </h1>
        {subtitle ? <div className="mt-1 text-sm text-muted-foreground">{subtitle}</div> : null}
      </div>
      {actions ? <div className="flex flex-wrap gap-2">{actions}</div> : null}
    </div>
  );
}
