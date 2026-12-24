import { DEMO_UNAVAILABLE } from "@/lib/demo";

export function DemoUnavailable({ className }: { className?: string }) {
  return (
    <p className={className ?? "text-sm text-ink/55"}>{DEMO_UNAVAILABLE}</p>
  );
}
