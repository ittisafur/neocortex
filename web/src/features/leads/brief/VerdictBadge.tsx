import { Badge } from "@/components/ui/badge";
import { ratingLabel, verdictLabel } from "@/features/leads/brief/format";

function verdictVariant(verdict?: string | null): "ok" | "warn" | "danger" | "outline" {
  const v = (verdict || "").toLowerCase();
  if (v === "strong") return "ok";
  if (v === "possible") return "warn";
  if (v === "skip") return "danger";
  return "outline";
}

function ratingVariant(rating?: string | null): "ok" | "warn" | "danger" | "outline" {
  const r = (rating || "").toLowerCase();
  if (r === "good") return "ok";
  if (r === "mixed") return "warn";
  if (r === "poor") return "danger";
  return "outline";
}

export function VerdictBadge({
  verdict,
  score,
}: {
  verdict?: string | null;
  score?: number | null;
}) {
  const label = verdictLabel(verdict);
  const scoreText =
    score === null || score === undefined || !Number.isFinite(Number(score))
      ? null
      : Math.round(Number(score)).toLocaleString();

  return (
    <Badge variant={verdictVariant(verdict)}>
      {label}
      {scoreText !== null && (verdict || "").trim() ? ` · ${scoreText}` : ""}
    </Badge>
  );
}

export function RatingBadge({ rating }: { rating?: string | null }) {
  return <Badge variant={ratingVariant(rating)}>{ratingLabel(rating)}</Badge>;
}
