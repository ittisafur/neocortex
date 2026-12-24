import { CopyButton } from "@/features/leads/brief/CopyButton";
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
    <div className="border-t border-line/60 pt-3 first:border-0 first:pt-0">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h4 className="text-sm font-semibold text-ink">{title}</h4>
        {body ? <CopyButton text={body} label={copyLabel} /> : null}
      </div>
      <p className="mt-1 whitespace-pre-wrap text-sm text-ink/80">{body || "—"}</p>
    </div>
  );
}

export function PitchResult({
  pitch,
  angleTitle,
}: {
  pitch: BriefPitch;
  angleTitle?: string;
}) {
  const email = [pitch.email_subject, pitch.email_body].filter(Boolean).join("\n\n");
  const objectionsText = (pitch.objections ?? [])
    .map((item) => `${item.objection}\n${item.answer}`)
    .join("\n\n");

  return (
    <section className="border border-line bg-panel p-4" aria-labelledby="pitch-heading">
      <h3 id="pitch-heading" className="font-display text-lg font-semibold">
        Pitch
      </h3>
      {angleTitle ? (
        <p className="mt-1 text-sm text-ink/55">Written for: {angleTitle}</p>
      ) : pitch.angle_id ? (
        <p className="mt-1 text-sm text-ink/55">Written for angle {pitch.angle_id}</p>
      ) : null}

      <div className="mt-3 space-y-3">
        <PitchBlock title="Opener" text={pitch.call_opener || ""} copyLabel="opener" />
        <div className="border-t border-line/60 pt-3">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <h4 className="text-sm font-semibold text-ink">Email</h4>
            {email ? <CopyButton text={email} label="email" /> : null}
          </div>
          <p className="mt-1 text-sm font-medium text-ink">{pitch.email_subject || "—"}</p>
          <p className="mt-1 whitespace-pre-wrap text-sm text-ink/80">
            {pitch.email_body || "—"}
          </p>
        </div>
        <PitchBlock title="Follow-up" text={pitch.follow_up || ""} copyLabel="follow-up" />
        <div className="border-t border-line/60 pt-3">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <h4 className="text-sm font-semibold text-ink">Objections</h4>
            {objectionsText ? <CopyButton text={objectionsText} label="objections" /> : null}
          </div>
          {(pitch.objections ?? []).length ? (
            <ul className="mt-2 space-y-2">
              {pitch.objections.map((item, i) => (
                <li key={i} className="text-sm">
                  <p className="font-medium text-ink">{item.objection}</p>
                  <p className="text-ink/75">{item.answer}</p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1 text-sm text-ink/50">No objections listed.</p>
          )}
        </div>
        <PitchBlock title="Next step" text={pitch.next_step || ""} copyLabel="next step" />
      </div>
    </section>
  );
}
