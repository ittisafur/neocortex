import { ChevronRight } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import type { DossierDto } from "@/features/leads/types";

export function PitchQuickNote({ note }: { note: DossierDto | null }) {
  if (!note) return null;

  const stale = (note.status || "").toLowerCase() === "stale";
  const talk = Array.isArray(note.talk_track) ? note.talk_track.filter(Boolean) : [];
  const problems = Array.isArray(note.pain_summary) ? note.pain_summary.filter(Boolean) : [];

  return (
    <Collapsible className="border border-border bg-card">
      <CollapsibleTrigger className="group flex w-full items-center gap-2 px-4 py-3 text-left text-sm font-medium hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40">
        <ChevronRight className="size-3 shrink-0 transition-transform group-data-[state=open]:rotate-90" />
        <span>Older quick note</span>
        {stale ? (
          <Badge variant="warn" className="normal-case tracking-normal">
            Out of date
          </Badge>
        ) : null}
      </CollapsibleTrigger>
      <CollapsibleContent>
        <div className="space-y-3 border-t border-border px-4 py-3 text-sm">
          {stale ? (
            <p className="text-warn">This older note is out of date. Prefer the pitch above.</p>
          ) : null}
          {note.angle ? (
            <div>
              <p className="text-muted-foreground">Angle</p>
              <p className="mt-0.5 break-words">{note.angle}</p>
            </div>
          ) : null}
          {note.call_opener ? (
            <div>
              <p className="text-muted-foreground">Opener</p>
              <p className="mt-0.5 whitespace-pre-wrap break-words">{note.call_opener}</p>
            </div>
          ) : null}
          {note.email_snippet ? (
            <div>
              <p className="text-muted-foreground">Email</p>
              <p className="mt-0.5 max-h-40 overflow-y-auto whitespace-pre-wrap break-words">
                {note.email_snippet}
              </p>
            </div>
          ) : null}
          {talk.length ? (
            <div>
              <p className="text-muted-foreground">Talk track</p>
              <ul className="mt-1 list-disc space-y-1 pl-5">
                {talk.map((line, i) => (
                  <li key={i} className="break-words">
                    {line}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          {problems.length ? (
            <div>
              <p className="text-muted-foreground">Problems</p>
              <ul className="mt-1 list-disc space-y-1 pl-5">
                {problems.map((line, i) => (
                  <li key={i} className="break-words">
                    {line}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      </CollapsibleContent>
    </Collapsible>
  );
}
