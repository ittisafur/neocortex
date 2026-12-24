/** Dates and numbers, matching the rest of the app. */

import { SERVICE_OPTIONS } from "@/features/leads/brief/types";

export function formatWhen(iso?: string | null): string {
  const raw = (iso || "").trim();
  if (!raw) return "—";
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return raw;
  return d.toLocaleString();
}

export function formatScore(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  return n.toFixed(2);
}

export function formatInt(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  return n.toLocaleString();
}

export function formatConfidence(value: number | null | undefined): string {
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  return `${Math.round(n * 100).toLocaleString()}%`;
}

/** `overall_score` is stored 0–100; tolerate a 0–1 fraction if one arrives. */
export function scoreBarPercent(value: number | string | null | undefined): number {
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) return 0;
  if (n <= 1) return Math.min(100, n * 100);
  return Math.min(100, n);
}

export function verdictLabel(verdict?: string | null): string {
  const v = (verdict || "").toLowerCase();
  if (v === "strong") return "Strong";
  if (v === "possible") return "Possible";
  if (v === "skip") return "Skip";
  return "No verdict";
}

export function ratingLabel(rating?: string | null): string {
  const r = (rating || "").toLowerCase();
  if (r === "good") return "Good";
  if (r === "mixed") return "Mixed";
  if (r === "poor") return "Poor";
  return "Unknown";
}

export function serviceLabel(key: string, fallback?: string): string {
  const known = SERVICE_OPTIONS.find((svc) => svc.key === key);
  return fallback || known?.label || key || "—";
}
