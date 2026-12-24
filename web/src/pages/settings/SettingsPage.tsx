import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { PageHeader } from "@/features/voice/PageHeader";
import { errMessage } from "@/features/voice/err";
import { DemoUnavailable } from "@/components/DemoUnavailable";
import { useIsDemo } from "@/lib/useCurrentUser";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Combobox, type ComboOption } from "@/components/ui/combobox";
import { PanelSkeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";

type VoiceSettings = {
  persona_name: string;
  voice: string;
  language: string;
  market: string;
  timezone: string;
  time_format: string;
  vad_silence_ms: number;
  vad_end_sensitivity: string;
  vad_prefix_padding_ms: number;
  voice_engine: VoiceEngine;
  voice_model: string;
};

type VoiceEngine = "realtime" | "pipeline";

type VoiceProvider = "google" | "openai";

type VoiceOption = {
  id: string;
  label: string;
  group?: "realtime" | "bangla";
  provider?: VoiceProvider;
};

type VoiceModelOption = { id: string; label: string; provider?: VoiceProvider };

type SettingsPayload = {
  settings: VoiceSettings;
  voices: VoiceOption[];
  voice_models?: VoiceModelOption[];
  slot_value_usd: number | null;
  gates: {
    bangla_unlocked: boolean;
    gates?: unknown[];
  };
};

const selectClass =
  "flex h-10 w-full border border-line bg-panel px-3 py-2 text-sm text-ink outline-none transition focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent/20";

/** Every IANA zone the browser knows, labelled "Region/City" + UTC offset. */
function timezoneOptions(): ComboOption[] {
  let ids: string[] = [];
  try {
    ids = Intl.supportedValuesOf("timeZone");
  } catch {
    ids = [];
  }
  const now = new Date();
  return ids.map((id) => {
    let offset = "";
    try {
      offset =
        new Intl.DateTimeFormat("en-US", { timeZone: id, timeZoneName: "shortOffset" })
          .formatToParts(now)
          .find((p) => p.type === "timeZoneName")?.value ?? "";
    } catch {
      offset = "";
    }
    return { value: id, label: id.replace(/_/g, " "), hint: offset };
  });
}

const DEFAULT_TIMEZONE = "America/Chicago";
const DEFAULT_MODEL = "google/gemini-4-live";
const DEFAULT_MODELS: VoiceModelOption[] = [
  { id: DEFAULT_MODEL, label: "Gemini 4 Live — smartest, lowest cost (default)", provider: "google" },
  { id: "google/gemini-3.8-live", label: "Gemini 3.8 Live", provider: "google" },
  {
    id: "google/gemini-3.8-live-extended-thinking",
    label: "Gemini 3.8 Live Extended Thinking — thinks before answering, slower replies",
    provider: "google",
  },
  { id: "openai/gpt-realtime-2.1-mini", label: "OpenAI Mini — about 1.4× the cost", provider: "openai" },
  { id: "openai/gpt-realtime-2.1", label: "OpenAI Standard — about 4× the cost", provider: "openai" },
];

function modelProvider(models: VoiceModelOption[], id: string): VoiceProvider {
  const found = models.find((m) => m.id === id);
  return found?.provider ?? (id.startsWith("openai/") ? "openai" : "google");
}

function isBangla(market: string, language: string): boolean {
  return market === "bd" || language.toLowerCase().startsWith("bn");
}

export function SettingsPage() {
  const qc = useQueryClient();
  const isDemo = useIsDemo();
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const settings = useQuery({
    queryKey: ["settings"],
    queryFn: () => api<SettingsPayload>("/api/settings"),
  });

  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      api<SettingsPayload>("/api/settings", { method: "POST", body }),
    onSuccess: (data) => {
      qc.setQueryData(["settings"], data);
      setMessage("Saved for the next call");
      setError("");
    },
    onError: (err) => {
      setError(errMessage(err));
      setMessage("");
    },
  });

  const current = settings.data?.settings;
  const voices = useMemo(() => settings.data?.voices ?? [], [settings.data?.voices]);
  const models = settings.data?.voice_models?.length ? settings.data.voice_models : DEFAULT_MODELS;
  const unlocked = Boolean(settings.data?.gates?.bangla_unlocked);
  const [market, setMarket] = useState("us");
  const [language, setLanguage] = useState("en-US");
  const [engine, setEngine] = useState<VoiceEngine>("realtime");
  const [voice, setVoice] = useState("");
  const [model, setModel] = useState("");
  const [timezone, setTimezone] = useState(DEFAULT_TIMEZONE);
  const allZones = useMemo(timezoneOptions, []);

  const bangla = isBangla(market, language);
  const voiceGroup = bangla ? "bangla" : "realtime";
  const selectedModel = model || current?.voice_model || DEFAULT_MODEL;
  const provider = modelProvider(models, selectedModel);
  // English voices belong to the model's provider: Gemini and OpenAI each have their own.
  const visibleVoices = useMemo(
    () =>
      voices.filter(
        (v) =>
          (v.group ?? "realtime") === voiceGroup &&
          (voiceGroup === "bangla" || (v.provider ?? "openai") === provider),
      ),
    [voices, voiceGroup, provider],
  );

  useEffect(() => {
    if (current?.market) setMarket(unlocked ? current.market : "us");
  }, [current?.market, unlocked]);

  useEffect(() => {
    if (current?.language) setLanguage(unlocked ? current.language : "en-US");
  }, [current?.language, unlocked]);

  useEffect(() => {
    if (current?.voice_engine) setEngine(current.voice_engine);
  }, [current?.voice_engine]);

  useEffect(() => {
    if (current?.voice) setVoice(current.voice);
  }, [current?.voice]);

  useEffect(() => {
    if (current?.voice_model) setModel(current.voice_model);
  }, [current?.voice_model]);

  // Switching market/language/model swaps the catalog; fall back to its first (default) voice.
  useEffect(() => {
    if (!voice) return; // wait for the stored voice before falling back
    if (visibleVoices.length && !visibleVoices.some((v) => v.id === voice)) {
      setVoice(visibleVoices[0].id);
    }
  }, [visibleVoices, voice]);

  useEffect(() => {
    if (current?.timezone) setTimezone(current.timezone);
  }, [current?.timezone]);

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!current || isDemo) return;
    const form = new FormData(event.currentTarget);
    const slotRaw = String(form.get("slot_value_usd") || "").trim();
    let slot_value_usd: number | null = null;
    if (slotRaw) {
      const n = Number(slotRaw);
      slot_value_usd = Number.isFinite(n) && n > 0 ? n : null;
    }
    save.mutate({
      persona_name: String(form.get("persona_name") || "").trim(),
      voice,
      voice_engine: engine,
      voice_model: selectedModel,
      language: String(form.get("language") || "").trim(),
      market: String(form.get("market") || ""),
      timezone: timezone.trim(),
      time_format: String(form.get("time_format") || ""),
      vad_silence_ms: Number(form.get("vad_silence_ms")),
      vad_end_sensitivity: String(form.get("vad_end_sensitivity") || "").toUpperCase(),
      vad_prefix_padding_ms: Number(form.get("vad_prefix_padding_ms")),
      slot_value_usd,
    });
  }

  // Keep a stored zone selectable even if this browser doesn't list it.
  const zones =
    !timezone || allZones.some((z) => z.value === timezone)
      ? allZones
      : [{ value: timezone, label: timezone }, ...allZones];

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Settings"
        title="Voice runtime"
        description="GET/POST /api/settings — persona, voice, market, VAD. Session cookie auth."
      />

      {settings.isError ? (
        <p className="text-sm text-danger">{errMessage(settings.error)}</p>
      ) : null}

      {settings.isPending ? (
        <div className="grid gap-4 lg:grid-cols-[1fr_280px]">
          <PanelSkeleton lines={10} />
          <PanelSkeleton lines={4} />
        </div>
      ) : null}

      {current ? (
        <div className="grid gap-4 lg:grid-cols-[1fr_280px]">
          <Card className="reveal">
            <CardHeader>
              <CardTitle>Persona and voice</CardTitle>
              <CardDescription>Changes apply on the next outbound call.</CardDescription>
            </CardHeader>
            <CardContent>
              <form className="space-y-4" onSubmit={onSubmit} key={JSON.stringify(current)}>
                {isDemo ? <DemoUnavailable /> : null}
                <fieldset disabled={isDemo} className="space-y-4">
                <div className="space-y-1.5">
                  <Label htmlFor="persona_name">Persona name</Label>
                  <Input
                    id="persona_name"
                    name="persona_name"
                    defaultValue={current.persona_name}
                    required
                  />
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <Label htmlFor="voice_engine">Voice engine</Label>
                    <select
                      id="voice_engine"
                      name="voice_engine"
                      className={selectClass}
                      value={engine}
                      onChange={(e) => setEngine(e.target.value as VoiceEngine)}
                    >
                      <option value="realtime">Natural (speech-to-speech)</option>
                      <option value="pipeline">Classic (pipeline)</option>
                    </select>
                    <p className="text-xs text-ink/45">
                      {bangla
                        ? "Bangla calls always use the Classic pipeline."
                        : "Classic is the fallback: switch to it if Natural misbehaves."}
                    </p>
                  </div>
                  {engine === "realtime" && !bangla ? (
                    <div className="space-y-1.5">
                      <Label htmlFor="voice_model">Model</Label>
                      <select
                        id="voice_model"
                        name="voice_model"
                        className={selectClass}
                        value={selectedModel}
                        onChange={(e) => setModel(e.target.value)}
                      >
                        {models.map((m) => (
                          <option key={m.id} value={m.id}>
                            {m.label}
                          </option>
                        ))}
                      </select>
                    </div>
                  ) : null}
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="voice">Voice</Label>
                  <select
                    id="voice"
                    name="voice"
                    className={selectClass}
                    value={voice}
                    onChange={(e) => setVoice(e.target.value)}
                    disabled={!bangla && engine === "pipeline"}
                  >
                    {visibleVoices.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.label}
                      </option>
                    ))}
                  </select>
                  {!bangla && engine === "pipeline" ? (
                    <p className="text-xs text-ink/45">
                      Classic uses its own built-in English voice; this choice applies to Natural.
                    </p>
                  ) : null}
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <Label htmlFor="market">Market</Label>
                    <select
                      id="market"
                      name="market"
                      className={selectClass}
                      defaultValue={unlocked ? current.market : "us"}
                      onChange={(e) => {
                        setMarket(e.target.value);
                        setTimezone(e.target.value === "bd" ? "Asia/Dhaka" : DEFAULT_TIMEZONE);
                      }}
                    >
                      <option value="us">United States</option>
                      <option value="bd" disabled={!unlocked}>
                        {unlocked ? "Bangladesh" : "Bangladesh — locked"}
                      </option>
                    </select>
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="language">Language</Label>
                    <select
                      id="language"
                      name="language"
                      className={selectClass}
                      defaultValue={unlocked ? current.language : "en-US"}
                      onChange={(e) => setLanguage(e.target.value)}
                    >
                      <option value="en-US">English (US)</option>
                      <option value="bn-IN" disabled={!unlocked}>
                        {unlocked ? "Bangla" : "Bangla — locked"}
                      </option>
                    </select>
                  </div>
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <Label htmlFor="timezone">Timezone</Label>
                    <Combobox
                      id="timezone"
                      value={timezone}
                      onChange={(v) => v && setTimezone(v)}
                      options={zones}
                      searchPlaceholder="Search time zones…"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="time_format">Clock</Label>
                    <select
                      id="time_format"
                      name="time_format"
                      className={selectClass}
                      defaultValue={current.time_format}
                    >
                      <option value="12h">12-hour</option>
                      <option value="24h">24-hour</option>
                    </select>
                  </div>
                </div>
                <div className="grid gap-4 sm:grid-cols-3">
                  <div className="space-y-1.5">
                    <Label htmlFor="vad_silence_ms">VAD silence (ms)</Label>
                    <Input
                      id="vad_silence_ms"
                      name="vad_silence_ms"
                      type="number"
                      min={300}
                      max={2000}
                      step={50}
                      defaultValue={current.vad_silence_ms}
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="vad_end_sensitivity">End sensitivity</Label>
                    <select
                      id="vad_end_sensitivity"
                      name="vad_end_sensitivity"
                      className={selectClass}
                      defaultValue={current.vad_end_sensitivity}
                    >
                      <option value="HIGH">HIGH — faster turns</option>
                      <option value="LOW">LOW — waits longer</option>
                    </select>
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="vad_prefix_padding_ms">Prefix padding (ms)</Label>
                    <Input
                      id="vad_prefix_padding_ms"
                      name="vad_prefix_padding_ms"
                      type="number"
                      min={100}
                      max={800}
                      step={50}
                      defaultValue={current.vad_prefix_padding_ms}
                    />
                  </div>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="slot_value_usd">Slot value (USD)</Label>
                  <Input
                    id="slot_value_usd"
                    name="slot_value_usd"
                    type="number"
                    min={0}
                    step={1}
                    defaultValue={settings.data?.slot_value_usd ?? ""}
                    placeholder="—"
                  />
                  <p className="text-xs text-ink/45">
                    Optional ROI input. Leave empty to clear. Agent does not read this.
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <Button type="submit" variant="accent" disabled={isDemo || save.isPending}>
                    {save.isPending ? "Saving…" : "Save for next call"}
                  </Button>
                  {message ? <span className="text-sm text-ok">{message}</span> : null}
                  {error ? <span className="text-sm text-danger">{error}</span> : null}
                </div>
                </fieldset>
                <p className="text-xs text-ink/45">
                  Market now: {market}
                  {unlocked ? "" : " · Bangla locked until English hello and booking pass"}
                </p>
              </form>
            </CardContent>
          </Card>

          <Card className="reveal reveal-delay-1 h-fit">
            <CardHeader>
              <CardTitle className="text-base">Gates</CardTitle>
              <CardDescription>Unlock state for Bangla market/voices.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <Badge variant={unlocked ? "ok" : "outline"}>
                {unlocked ? "Bangla unlocked" : "Bangla locked"}
              </Badge>
              <p className="text-xs text-ink/50">
                Voice catalog size: {voices.length}. Session cookie is enough for this desk —
                machine Bearer is only required to create call tasks (Scout handoff).
              </p>
            </CardContent>
          </Card>
        </div>
      ) : null}
    </div>
  );
}
