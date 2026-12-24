import type { ReactNode } from "react";
import { Card, CardContent } from "@/components/ui/card";
import { wrapText } from "@/features/phone/wrap";
import { cn } from "@/lib/utils";

export function PhoneOnly({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return <div className={cn("space-y-3 sm:hidden", className)}>{children}</div>;
}

export function DesktopOnly({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return <div className={cn("hidden sm:block", className)}>{children}</div>;
}

export function RecordCard({
  title,
  fields,
  actions,
}: {
  title: ReactNode;
  fields: { label: string; value: ReactNode }[];
  actions?: ReactNode;
}) {
  return (
    <Card>
      <CardContent className="space-y-3 p-4">
        <div className={cn("font-medium text-foreground", wrapText)}>{title}</div>
        {fields.length ? (
          <dl className="space-y-2">
            {fields.map((field) => (
              <div key={field.label} className="min-w-0">
                <dt className="text-xs font-semibold uppercase tracking-[0.08em] text-muted-foreground">
                  {field.label}
                </dt>
                <dd className={cn("mt-0.5 text-sm text-foreground", wrapText)}>{field.value}</dd>
              </div>
            ))}
          </dl>
        ) : null}
        {actions ? (
          <div className="flex flex-col gap-2 [&_a]:w-full [&_button]:w-full">{actions}</div>
        ) : null}
      </CardContent>
    </Card>
  );
}

export function EmptyRecord({ children }: { children: ReactNode }) {
  return (
    <Card>
      <CardContent className="px-4 py-6 text-center text-sm text-muted-foreground">
        {children}
      </CardContent>
    </Card>
  );
}
