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
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { api } from "@/lib/api";
import { wrapTabsList } from "@/features/phone/tabs";
import { phoneFormButton, wrapSelectTrigger } from "@/features/phone/wrap";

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
  { id: DEFAULT_MODEL, label: "Gemini 4 Live", provider: "google" },
  { id: "google/gemini-3.8-live", label: "Gemini 3.8 Live", provider: "google" },
  {
    id: "google/gemini-3.8-live-extended-thinking",
    label: "Gemini 3.8 Live Extended Thinking",
    provider: "google",
  },
  { id: "openai/gpt-realtime-2.1-mini", label: "OpenAI Mini", provider: "openai" },
  { id: "openai/gpt-realtime-2.1", label: "OpenAI Standard", provider: "openai" },
];

function shortChoiceLabel(label: string): string {
  return label.split("—")[0]?.trim() || label;
}

function modelProvider(models: VoiceModelOption[], id: string): VoiceProvider {
  const found = models.find((m) => m.id === id);
  return found?.provider ?? (id.startsWith("openai/") ? "openai" : "google");
}

function isBangla(market: string, language: string): boolean {
  return market === "bd" || language.toLowerCase().startsWith("bn");
}

function marketLabel(market: string): string {
  if (market === "bd") return "Bangladesh";
  if (market === "us") return "United States";
  return market;
}

export function SettingsPage() {
  const qc = useQueryClient();
  const isDemo = useIsDemo();
  const [tab, setTab] = useState("voice");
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
  const [personaName, setPersonaName] = useState("");
  const [market, setMarket] = useState("us");
  const [language, setLanguage] = useState("en-US");
  const [engine, setEngine] = useState<VoiceEngine>("realtime");
  const [voice, setVoice] = useState("");
  const [model, setModel] = useState("");
  const [timezone, setTimezone] = useState(DEFAULT_TIMEZONE);
  const [timeFormat, setTimeFormat] = useState("12h");
  const [vadSilence, setVadSilence] = useState(700);
  const [vadSensitivity, setVadSensitivity] = useState("HIGH");
  const [vadPrefix, setVadPrefix] = useState(300);
  const [slotValue, setSlotValue] = useState("");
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
    if (!current) return;
    setPersonaName(current.persona_name);
    setEngine(current.voice_engine);
    setVoice(current.voice);
    setModel(current.voice_model);
    setTimeFormat(current.time_format || "12h");
    setVadSilence(current.vad_silence_ms);
    setVadSensitivity((current.vad_end_sensitivity || "HIGH").toUpperCase());
    setVadPrefix(current.vad_prefix_padding_ms);
    setTimezone(current.timezone || DEFAULT_TIMEZONE);
  }, [current]);

  useEffect(() => {
    if (settings.data) {
      setSlotValue(
        settings.data.slot_value_usd == null ? "" : String(settings.data.slot_value_usd),
      );
    }
  }, [settings.data]);

  useEffect(() => {
    if (current?.market) setMarket(unlocked ? current.market : "us");
  }, [current?.market, unlocked]);

  useEffect(() => {
    if (current?.language) setLanguage(unlocked ? current.language : "en-US");
  }, [current?.language, unlocked]);

  // Switching market/language/model swaps the catalog; fall back to its first (default) voice.
  useEffect(() => {
    if (!voice) return; // wait for the stored voice before falling back
    if (visibleVoices.length && !visibleVoices.some((v) => v.id === voice)) {
      setVoice(visibleVoices[0].id);
    }
  }, [visibleVoices, voice]);

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!current || isDemo) return;
    const slotRaw = slotValue.trim();
    let slot_value_usd: number | null = null;
    if (slotRaw) {
      const n = Number(slotRaw);
      slot_value_usd = Number.isFinite(n) && n > 0 ? n : null;
    }
    save.mutate({
      persona_name: personaName.trim(),
      voice,
      voice_engine: engine,
      voice_model: selectedModel,
      language: language.trim(),
      market,
      timezone: timezone.trim(),
      time_format: timeFormat,
      vad_silence_ms: Number(vadSilence),
      vad_end_sensitivity: vadSensitivity.toUpperCase(),
      vad_prefix_padding_ms: Number(vadPrefix),
      slot_value_usd,
    });
  }

  // Keep a stored zone selectable even if this browser doesn't list it.
  const zones =
    !timezone || allZones.some((z) => z.value === timezone)
      ? allZones
      : [{ value: timezone, label: timezone }, ...allZones];

  const voiceDisabled = !bangla && engine === "pipeline";

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Settings"
        title="Call settings"
        description="How your assistant sounds, where it calls, and how it knows a turn has ended. Changes apply on the next call."
      />

      {settings.isError ? (
        <p className="text-sm text-destructive">{errMessage(settings.error)}</p>
      ) : null}

      {settings.isPending ? (
        <div className="grid gap-4 lg:grid-cols-[1fr_280px]">
          <PanelSkeleton lines={10} />
          <PanelSkeleton lines={4} />
        </div>
      ) : null}

      {current ? (
        <form className="space-y-4" onSubmit={onSubmit}>
          {isDemo ? <DemoUnavailable /> : null}
          <Tabs value={tab} onValueChange={setTab} className="gap-4">
              <TabsList variant="line" className={wrapTabsList}>
                <TabsTrigger value="voice">Voice</TabsTrigger>
                <TabsTrigger value="place">Language and place</TabsTrigger>
                <TabsTrigger value="timing">Call timing</TabsTrigger>
                <TabsTrigger value="value">Booking value</TabsTrigger>
                <TabsTrigger value="unlock">Bangla unlock</TabsTrigger>
              </TabsList>

              <TabsContent value="voice">
                <Card className="reveal">
                  <CardHeader>
                    <CardTitle>Voice</CardTitle>
                    <CardDescription>Name, engine, and the voice callers hear.</CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-4">
                    <div className="space-y-1.5">
                      <Label htmlFor="persona_name">Persona name</Label>
                      <Input
                        id="persona_name"
                        name="persona_name"
                        value={personaName}
                        onChange={(e) => setPersonaName(e.target.value)}
                        disabled={isDemo}
                        required
                      />
                    </div>
                    <div className="grid min-w-0 gap-4 sm:grid-cols-2">
                      <div className="min-w-0 space-y-1.5">
                        <Label htmlFor="voice_engine">Voice engine</Label>
                        <Select
                          value={engine}
                          onValueChange={(next) => setEngine(next as VoiceEngine)}
                          disabled={isDemo}
                        >
                          <SelectTrigger id="voice_engine" className={wrapSelectTrigger}>
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="realtime">Natural (speech-to-speech)</SelectItem>
                            <SelectItem value="pipeline">Classic (pipeline)</SelectItem>
                          </SelectContent>
                        </Select>
                        <p className="text-xs text-muted-foreground">
                          {bangla
                            ? "Bangla calls always use the Classic pipeline."
                            : "Classic is the fallback: switch to it if Natural misbehaves."}
                        </p>
                      </div>
                      {engine === "realtime" && !bangla ? (
                        <div className="min-w-0 space-y-1.5">
                          <Label htmlFor="voice_model">Model</Label>
                          <Select value={selectedModel} onValueChange={setModel} disabled={isDemo}>
                            <SelectTrigger id="voice_model" className={wrapSelectTrigger}>
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              {models.map((m) => (
                                <SelectItem key={m.id} value={m.id}>
                                  {shortChoiceLabel(m.label)}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        </div>
                      ) : null}
                    </div>
                    <div className="min-w-0 space-y-1.5">
                      <Label htmlFor="voice">Voice</Label>
                      <Select
                        value={voice || undefined}
                        onValueChange={setVoice}
                        disabled={isDemo || voiceDisabled}
                      >
                        <SelectTrigger id="voice" className={wrapSelectTrigger}>
                          <SelectValue placeholder="Choose a voice" />
                        </SelectTrigger>
                        <SelectContent>
                          {visibleVoices.map((v) => (
                            <SelectItem key={v.id} value={v.id}>
                              {shortChoiceLabel(v.label)}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      {voiceDisabled ? (
                        <p className="text-xs text-muted-foreground">
                          Classic uses its own built-in English voice; this choice applies to Natural.
                        </p>
                      ) : null}
                    </div>
                  </CardContent>
                </Card>
              </TabsContent>

              <TabsContent value="place">
                <Card>
                  <CardHeader>
                    <CardTitle>Language and place</CardTitle>
                    <CardDescription>Market, language, time zone, and clock.</CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-4">
                    <div className="grid min-w-0 gap-4 sm:grid-cols-2">
                      <div className="min-w-0 space-y-1.5">
                        <Label htmlFor="market">Market</Label>
                        <Select
                          value={market}
                          disabled={isDemo}
                          onValueChange={(next) => {
                            setMarket(next);
                            setTimezone(next === "bd" ? "Asia/Dhaka" : DEFAULT_TIMEZONE);
                          }}
                        >
                          <SelectTrigger id="market" className={wrapSelectTrigger}>
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="us">United States</SelectItem>
                            <SelectItem value="bd" disabled={!unlocked}>
                              {unlocked ? "Bangladesh" : "Bangladesh — locked"}
                            </SelectItem>
                          </SelectContent>
                        </Select>
                      </div>
                      <div className="min-w-0 space-y-1.5">
                        <Label htmlFor="language">Language</Label>
                        <Select value={language} onValueChange={setLanguage} disabled={isDemo}>
                          <SelectTrigger id="language" className={wrapSelectTrigger}>
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="en-US">English (US)</SelectItem>
                            <SelectItem value="bn-IN" disabled={!unlocked}>
                              {unlocked ? "Bangla" : "Bangla — locked"}
                            </SelectItem>
                          </SelectContent>
                        </Select>
                      </div>
                    </div>
                    <div className="grid min-w-0 gap-4 sm:grid-cols-2">
                      <div className="min-w-0 space-y-1.5">
                        <Label htmlFor="timezone">Timezone</Label>
                        <Combobox
                          id="timezone"
                          value={timezone}
                          onChange={(v) => v && setTimezone(v)}
                          options={zones}
                          searchPlaceholder="Search time zones…"
                          disabled={isDemo}
                        />
                      </div>
                      <div className="min-w-0 space-y-1.5">
                        <Label htmlFor="time_format">Clock</Label>
                        <Select value={timeFormat} onValueChange={setTimeFormat} disabled={isDemo}>
                          <SelectTrigger id="time_format" className={wrapSelectTrigger}>
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="12h">12-hour</SelectItem>
                            <SelectItem value="24h">24-hour</SelectItem>
                          </SelectContent>
                        </Select>
                      </div>
                    </div>
                    <p className="text-xs text-muted-foreground">
                      Market now: {marketLabel(market)}
                      {unlocked ? "" : " · Bangla locked until English hello and booking pass"}
                    </p>
                  </CardContent>
                </Card>
              </TabsContent>

              <TabsContent value="timing">
                <Card>
                  <CardHeader>
                    <CardTitle>Call timing</CardTitle>
                    <CardDescription>
                      How long the assistant waits before it treats a pause as the end of a turn.
                    </CardDescription>
                  </CardHeader>
                  <CardContent>
                    <div className="grid min-w-0 gap-4 sm:grid-cols-3">
                      <div className="space-y-1.5">
                        <Label htmlFor="vad_silence_ms">Silence before a turn ends (ms)</Label>
                        <Input
                          id="vad_silence_ms"
                          name="vad_silence_ms"
                          type="number"
                          min={300}
                          max={2000}
                          step={50}
                          value={vadSilence}
                          disabled={isDemo}
                          onChange={(e) => setVadSilence(Number(e.target.value))}
                        />
                      </div>
                      <div className="min-w-0 space-y-1.5">
                        <Label htmlFor="vad_end_sensitivity">How quickly a turn ends</Label>
                        <Select
                          value={vadSensitivity}
                          onValueChange={setVadSensitivity}
                          disabled={isDemo}
                        >
                          <SelectTrigger id="vad_end_sensitivity" className={wrapSelectTrigger}>
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="HIGH">Faster turns</SelectItem>
                            <SelectItem value="LOW">Waits longer</SelectItem>
                          </SelectContent>
                        </Select>
                      </div>
                      <div className="space-y-1.5">
                        <Label htmlFor="vad_prefix_padding_ms">Audio kept before speech (ms)</Label>
                        <Input
                          id="vad_prefix_padding_ms"
                          name="vad_prefix_padding_ms"
                          type="number"
                          min={100}
                          max={800}
                          step={50}
                          value={vadPrefix}
                          disabled={isDemo}
                          onChange={(e) => setVadPrefix(Number(e.target.value))}
                        />
                      </div>
                    </div>
                  </CardContent>
                </Card>
              </TabsContent>

              <TabsContent value="value">
                <Card>
                  <CardHeader>
                    <CardTitle>Booking value</CardTitle>
                    <CardDescription>
                      Optional amount used to estimate return. The assistant does not read this.
                    </CardDescription>
                  </CardHeader>
                  <CardContent>
                    <div className="space-y-1.5">
                      <Label htmlFor="slot_value_usd">Typical booking value (USD)</Label>
                      <Input
                        id="slot_value_usd"
                        name="slot_value_usd"
                        type="number"
                        min={0}
                        step={1}
                        value={slotValue}
                        disabled={isDemo}
                        onChange={(e) => setSlotValue(e.target.value)}
                        placeholder="—"
                      />
                      <p className="text-xs text-muted-foreground">
                        Leave empty to clear.
                      </p>
                    </div>
                  </CardContent>
                </Card>
              </TabsContent>

              <TabsContent value="unlock">
                <Card className="h-fit">
                  <CardHeader>
                    <CardTitle>Bangla unlock</CardTitle>
                    <CardDescription>
                      Bangla market and voices stay locked until an English hello and booking succeed.
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    <Badge variant={unlocked ? "ok" : "outline"}>
                      {unlocked ? "Bangla unlocked" : "Bangla locked"}
                    </Badge>
                    <p className="text-sm text-muted-foreground">
                      {voices.length} voices are available for this workspace.
                    </p>
                  </CardContent>
                </Card>
              </TabsContent>
            </Tabs>

          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" variant="accent" className={phoneFormButton} disabled={isDemo || save.isPending}>
              {save.isPending ? "Saving…" : "Save for next call"}
            </Button>
            {message ? <span className="text-sm text-ok">{message}</span> : null}
            {error ? <span className="text-sm text-destructive">{error}</span> : null}
          </div>
        </form>
      ) : null}
    </div>
  );
}
