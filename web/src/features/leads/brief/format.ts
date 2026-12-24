/** Dates and numbers, matching the rest of the app. */

import { SERVICE_OPTIONS } from "@/features/leads/brief/types";

export function formatWhen(iso?: string | null): string {
  const raw = (iso || "").trim();
  if (!raw) return "—";
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return raw;
  return d.toLocaleString();
}

/** Quiet relative time for the lead header, e.g. "2 hours ago". */
export function formatRelative(iso?: string | null): string {
  const raw = (iso || "").trim();
  if (!raw) return "unknown";
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return raw;
  const diffMs = Date.now() - d.getTime();
  const future = diffMs < 0;
  const abs = Math.abs(diffMs);
  const sec = Math.round(abs / 1000);
  const min = Math.round(sec / 60);
  const hr = Math.round(min / 60);
  const day = Math.round(hr / 24);

  function phrase(n: number, unit: string): string {
    const label = n === 1 ? unit : `${unit}s`;
    return future ? `in ${n} ${label}` : `${n} ${label} ago`;
  }

  if (sec < 45) return future ? "soon" : "just now";
  if (min < 60) return phrase(Math.max(1, min), "minute");
  if (hr < 24) return phrase(Math.max(1, hr), "hour");
  if (day === 1) return future ? "tomorrow" : "yesterday";
  if (day < 14) return phrase(day, "day");
  return d.toLocaleDateString();
}

/** Capitalise the first letter of every sentence in stored text. */
export function sentenceCase(text?: string | null): string {
  const raw = (text || "").trim();
  if (!raw) return "";
  return raw.replace(/(^|[.!?]\s+)([a-z])/g, (_, lead: string, letter: string) => lead + letter.toUpperCase());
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

/** Whole number out of 100, treating a leftover 0–1 score as a percentage. */
export function scoreOutOf100(value: number | string | null | undefined): number {
  return Math.round(scoreBarPercent(value));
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

function readableServiceKey(key: string): string {
  const text = key.replace(/[_-]+/g, " ").trim();
  if (!text) return "—";
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Map stored service keys to words a business owner can read. Never show `gbp`. */
export function serviceLabel(key: string, fallback?: string): string {
  const given = (fallback || "").trim();
  if (given && given.toLowerCase() !== "gbp") return given;
  const raw = (key || "").trim();
  const known = SERVICE_OPTIONS.find((svc) => svc.key === raw);
  if (known) return known.label;
  const lower = raw.toLowerCase();
  if (lower === "gbp" || lower === "google_profile") return "Google profile";
  if (!raw) return "—";
  return readableServiceKey(raw);
}

const MODEL_NAMES: Record<string, string> = {
  "deepseek/deepseek-v4.1-flash": "DeepSeek V4.1 Flash",
  "deepseek-v4.1-flash": "DeepSeek V4.1 Flash",
  "deepseek/deepseek-chat-v3": "DeepSeek V4.1 Flash",
  "deepseek-chat": "DeepSeek V4.1 Flash",
  "anthropic/claude-haiku-5.5": "Claude Haiku 5.5",
  "claude-haiku-5.5": "Claude Haiku 5.5",
  "@cf/zai-org/glm-4.7-flash": "GLM 4.7 Flash",
};

/** Friendly name for a stored model id. */
export function modelLabel(id?: string | null): string {
  const raw = (id || "").trim();
  if (!raw) return "";
  const known = MODEL_NAMES[raw] || MODEL_NAMES[raw.toLowerCase()];
  if (known) return known;
  const lower = raw.toLowerCase();
  if (lower.includes("deepseek") && (lower.includes("v4.1") || lower.includes("flash"))) {
    return "DeepSeek V4.1 Flash";
  }
  if (lower.includes("haiku") && lower.includes("5.5")) return "Claude Haiku 5.5";
  return raw;
}
