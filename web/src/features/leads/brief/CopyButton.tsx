import { Check, Copy } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";

export function CopyButton({
  text,
  label,
  iconOnly = false,
}: {
  text: string;
  label: string;
  iconOnly?: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const [failed, setFailed] = useState(false);

  async function copy() {
    setFailed(false);
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setFailed(true);
    }
  }

  return (
    <span className="inline-flex items-center gap-1.5">
      <Button
        type="button"
        variant={iconOnly ? "ghost" : "outline"}
        size={iconOnly ? "icon" : "sm"}
        className={iconOnly ? "size-8" : undefined}
        onClick={() => void copy()}
        aria-label={copied ? `${label} copied` : `Copy ${label}`}
      >
        {iconOnly ? copied ? <Check /> : <Copy /> : copied ? "Copied" : "Copy"}
      </Button>
      {iconOnly && copied ? (
        <span className="text-xs text-muted-foreground">Copied</span>
      ) : null}
      <span className="sr-only" aria-live="polite">
        {copied ? `${label} copied` : failed ? `Could not copy ${label}` : ""}
      </span>
      {failed ? <span className="text-xs text-destructive">Could not copy</span> : null}
    </span>
  );
}
