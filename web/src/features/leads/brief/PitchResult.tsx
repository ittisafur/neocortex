import type { ReactNode } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { CopyButton } from "@/features/leads/brief/CopyButton";
import { sentenceCase } from "@/features/leads/brief/format";
import type { BriefPitch } from "@/features/leads/brief/types";

function PitchBlock({
  title,
  text,
  copyLabel,
}: {
  title: string;
  text: string;
  copyLabel: string;
}) {
  const body = text.trim();
  return (
    <div className="border-t border-border pt-3 first:border-0 first:pt-0">
      <div className="flex items-center justify-between gap-2">
        <h4 className="text-sm font-semibold">{title}</h4>
        {body ? <CopyButton text={body} label={copyLabel} iconOnly /> : null}
      </div>
      <p className="max-h-64 overflow-y-auto whitespace-pre-wrap break-words text-sm text-foreground/85">
        {body || "Nothing written yet."}
      </p>
    </div>
  );
}

export function PitchResult({
  pitch,
  angleTitle,
  rewrite,
}: {
  pitch: BriefPitch;
  angleTitle?: string;
  rewrite?: ReactNode;
}) {
  const email = [pitch.email_subject, pitch.email_body].filter(Boolean).join("\n\n");
  const objections = pitch.objections ?? [];
  const objectionsText = objections
    .map((item) => `${item.objection}\n${item.answer}`)
    .join("\n\n");
  const subject = (pitch.email_subject || "").trim();
  const body = (pitch.email_body || "").trim();

  return (
    <Card>
      <CardHeader className="gap-2">
        <CardTitle id="pitch-heading">Pitch</CardTitle>
        <div className="flex flex-wrap items-center justify-between gap-2">
          {angleTitle ? (
            <p className="min-w-0 text-sm text-muted-foreground wrap-anywhere break-words">
              Written for: {sentenceCase(angleTitle)}
            </p>
          ) : (
            <p className="text-sm text-muted-foreground">Written for this lead</p>
          )}
          {rewrite}
        </div>
      </CardHeader>
      <CardContent className="space-y-3 pt-3">
        <PitchBlock title="Opener" text={pitch.call_opener || ""} copyLabel="opener" />
        <div className="border-t border-border pt-3">
          <div className="flex items-center justify-between gap-2">
            <h4 className="text-sm font-semibold">Email</h4>
            {email ? <CopyButton text={email} label="email" iconOnly /> : null}
          </div>
          <p className="text-xs font-medium text-muted-foreground">Subject</p>
          <p className="text-sm font-medium break-words">{subject || "No subject yet."}</p>
          <p className="mt-2 text-xs font-medium text-muted-foreground">Body</p>
          <p className="max-h-64 overflow-y-auto whitespace-pre-wrap break-words text-sm text-foreground/85">
            {body || "No body yet."}
          </p>
        </div>
        <PitchBlock title="Follow-up" text={pitch.follow_up || ""} copyLabel="follow-up" />
        <div className="border-t border-border pt-3">
          <div className="flex items-center justify-between gap-2">
            <h4 className="text-sm font-semibold">Objections</h4>
            {objectionsText ? (
              <CopyButton text={objectionsText} label="objections" iconOnly />
            ) : null}
          </div>
          {objections.length ? (
            <ul className="space-y-2">
              {objections.map((item, i) => (
                <li key={i} className="text-sm">
                  <p className="font-medium break-words">{item.objection}</p>
                  <p className="break-words text-muted-foreground">{item.answer}</p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">No objections listed.</p>
          )}
        </div>
        <PitchBlock title="Next step" text={pitch.next_step || ""} copyLabel="next step" />
      </CardContent>
    </Card>
  );
}
