import { Evidence } from "@/features/leads/brief/Evidence";
import { sentenceCase } from "@/features/leads/brief/format";
import type { BriefClaim, BriefFact } from "@/features/leads/brief/types";

export function BusinessClaim({
  claim,
  facts,
  empty,
}: {
  claim: BriefClaim | undefined;
  facts: Record<string, BriefFact>;
  empty: string;
}) {
  const text = (claim?.text || "").trim();
  return (
    <div>
      <p className="text-sm text-foreground wrap-anywhere break-words">{text ? sentenceCase(text) : empty}</p>
      {text ? <Evidence ids={claim?.evidence} facts={facts} /> : null}
    </div>
  );
}

export function BusinessClaimList({
  items,
  facts,
  empty,
}: {
  items: BriefClaim[] | undefined;
  facts: Record<string, BriefFact>;
  empty: string;
}) {
  const rows = items ?? [];
  if (!rows.length) {
    return <p className="text-sm text-muted-foreground">{empty}</p>;
  }
  return (
    <ul className="space-y-3">
      {rows.map((claim, i) => (
        <li key={i}>
          <p className="text-sm text-foreground wrap-anywhere break-words">{sentenceCase(claim.text)}</p>
          <Evidence ids={claim.evidence} facts={facts} />
        </li>
      ))}
    </ul>
  );
}

export function BusinessUnknownList({
  items,
  empty,
}: {
  items: string[] | undefined;
  empty: string;
}) {
  const rows = items ?? [];
  if (!rows.length) {
    return <p className="text-sm text-muted-foreground">{empty}</p>;
  }
  return (
    <ul className="list-disc space-y-1 pl-5">
      {rows.map((item, i) => (
        <li key={i} className="text-sm text-foreground wrap-anywhere break-words">
          {sentenceCase(item)}
        </li>
      ))}
    </ul>
  );
}
