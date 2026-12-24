import { DEMO_UNAVAILABLE } from "@/lib/demo";

export function DemoUnavailable({ className }: { className?: string }) {
  return (
    <p className={className ?? "text-sm text-muted-foreground"}>{DEMO_UNAVAILABLE}</p>
  );
}
