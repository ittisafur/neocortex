import type { Appointment, CallLog, CallTask } from "../../src/lib/types";
import { agencyProfile, studioProfile } from "./profiles";

export function todayStamp(now = new Date()): string {
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export const queuedCall: CallTask = {
  id: "task_harbor_pine",
  phone: "+15035550148",
  lead_name: "Jordan Hale",
  company_name: "Harbor & Pine Bakery",
  company_profile_id: studioProfile.id,
  business_id: "biz_harbor_pine",
  call_opener: "Hi Jordan, weekend cake orders still come in by phone.",
  messaging_angle: "Weekend cake orders",
  pain_points_json: [],
  qualification_questions_json: [],
  scout_handoff_id: "",
  scout_callback_url: "",
  scout_callback_secret: "",
  status: "queued",
  room: "",
  outcome: "",
  error: "",
  created_at: "2026-12-20T12:00:00Z",
  updated_at: "2026-12-20T12:00:00Z",
};

export const secondQueuedCall: CallTask = {
  ...queuedCall,
  id: "task_maple_cycles",
  phone: "+15415550190",
  lead_name: "Riley Chen",
  company_name: "Maple Street Cycles",
  company_profile_id: agencyProfile.id,
  business_id: "biz_maple_cycles",
  call_opener: "Hi Riley, repair slots still get booked by phone.",
  messaging_angle: "Repair booking by phone",
};

export const finishedCall: CallLog = {
  id: "call_harbor_pine",
  phone_number: "+15035550148",
  lead_name: "Jordan Hale",
  outcome: "booked",
  reason: "Asked for a Saturday tasting.",
  duration_seconds: 184,
  timestamp: "2026-12-20T16:12:00Z",
  transcript: "",
  room: "call-15035550148-4411",
};

export function todayBooking(now = new Date()): Appointment & { call_id: string } {
  return {
    id: "appt_harbor_pine",
    name: "Jordan Hale",
    phone: "+15035550148",
    date: todayStamp(now),
    time: "10:30",
    service: "Cake tasting",
    status: "booked",
    created_at: "2026-12-20T16:15:00Z",
    timezone: "America/Los_Angeles",
    call_id: finishedCall.id,
  };
}

export const laterBooking: Appointment & { call_id: string | null } = {
  id: "appt_maple_cycles",
  name: "Riley Chen",
  phone: "+15415550190",
  date: "2026-12-28",
  time: "14:00",
  service: "Repair consult",
  status: "booked",
  created_at: "2026-12-21T11:00:00Z",
  timezone: "America/Los_Angeles",
  call_id: null,
};

export type VoiceSettings = {
  persona_name: string;
  voice: string;
  language: string;
  market: string;
  timezone: string;
  time_format: string;
  vad_silence_ms: number;
  vad_end_sensitivity: string;
  vad_prefix_padding_ms: number;
  voice_engine: "realtime" | "pipeline";
  voice_model: string;
};

export const defaultVoiceSettings: VoiceSettings = {
  persona_name: "Jake",
  voice: "Charon",
  language: "en-US",
  market: "us",
  timezone: "America/Chicago",
  time_format: "12h",
  vad_silence_ms: 700,
  vad_end_sensitivity: "HIGH",
  vad_prefix_padding_ms: 300,
  voice_engine: "realtime",
  voice_model: "google/gemini-4-live",
};

export const settingsVoices = [
  { id: "Charon", label: "Charon — informative male (default)", group: "realtime" as const, provider: "google" as const },
  { id: "Puck", label: "Puck — upbeat male", group: "realtime" as const, provider: "google" as const },
  { id: "cedar", label: "Cedar — warm male (default)", group: "realtime" as const, provider: "openai" as const },
];

export const settingsModels = [
  { id: "google/gemini-4-live", label: "Gemini 4 Live — smartest, lowest cost (default)", provider: "google" as const },
  { id: "openai/gpt-realtime-2.1-mini", label: "OpenAI Mini — about 1.4× the cost", provider: "openai" as const },
];

export function settingsPayload(
  settings: VoiceSettings = defaultVoiceSettings,
  slotValue: number | null = 120,
) {
  return {
    settings,
    voices: settingsVoices,
    voice_models: settingsModels,
    slot_value_usd: slotValue,
    gates: { bangla_unlocked: false, gates: [] },
  };
}

export type LiveRoom = {
  room: string;
  phone: string;
  lead_name: string;
  participants: number;
  attempt: number;
};
