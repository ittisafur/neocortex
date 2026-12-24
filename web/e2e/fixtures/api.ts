import type { Page, Route } from "@playwright/test";
import type {
  Appointment,
  CallLog,
  CallTask,
  Campaign,
  Job,
  KnowledgeDocument,
  Profile,
  User,
} from "../../src/lib/types";
import type { LeadBrief } from "../../src/features/leads/brief/types";
import type { CampaignStatsDto } from "../../src/features/leads/types";
import {
  ADMIN_EMAIL,
  ADMIN_PASSWORD,
  DEMO_EMAIL,
  DEMO_PASSWORD,
  INVALID_CREDENTIALS,
  OPERATOR_EMAIL,
  OPERATOR_PASSWORD,
  RATE_LIMIT_MESSAGE,
  adminUser,
  demoUser,
  operatorUser,
} from "./users";
import { profiles as seedProfiles } from "./profiles";
import { leadRecord, scenarioByBusinessId, type LeadRecord } from "./leads";
import { writtenPitch } from "./briefs";
import type { LeadScenarioId } from "./businesses";
import { catalogBusinesses, type CatalogBusiness } from "./catalog";
import { campaigns as seedCampaigns, portlandBakeries } from "./campaigns";
import {
  defaultVoiceSettings,
  finishedCall,
  laterBooking,
  queuedCall,
  secondQueuedCall,
  settingsPayload,
  todayBooking,
  type LiveRoom,
  type VoiceSettings,
} from "./voice";
import { icps as seedIcps, studioDocument, SEARCH_FILENAME, SEARCH_SNIPPET, type IcpRow } from "./knowledge";
import { digestInsight, funnelInsight, segmentsInsight } from "./insights";

export type LoginMode = "ok" | "invalid" | "rate_limited";

type HeldJob = {
  job: Job;
  outcome: "completed" | "failed";
  error: string | null;
  released: boolean;
  onComplete?: () => void;
};

export type HandoffCall = {
  company_profile_id: string;
  body: Record<string, unknown>;
};

export type RecordedRequest = {
  method: string;
  path: string;
  search: string;
  body: unknown;
};

function json(route: Route, status: number, body: unknown) {
  return route.fulfill({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
}

function nowIso() {
  return "2026-12-20T12:00:00Z";
}

function makeJob(
  id: string,
  type: string,
  entityId: string,
  status: string,
  error: string | null,
  entityType = "business",
): Job {
  return {
    id,
    type,
    status,
    entity_type: entityType,
    entity_id: entityId,
    workflow_instance_id: `wf_${id}`,
    payload_json: {},
    error,
    created_at: nowIso(),
    updated_at: nowIso(),
  };
}

function clone<T>(value: T): T {
  return structuredClone(value);
}

function normalizeIndustries(payload: Record<string, unknown>): string[] {
  const raw = Array.isArray(payload.industries)
    ? payload.industries
    : payload.industry
      ? [payload.industry]
      : [];
  const names: string[] = [];
  const seen = new Set<string>();
  for (const item of raw) {
    const name = String(item ?? "")
      .trim()
      .replace(/\s+/g, " ");
    if (!name || name.length > 120) continue;
    const key = name.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    names.push(name);
  }
  return names.slice(0, 5);
}

function truthyFlag(value: string | null): boolean | null {
  if (value === "true") return true;
  if (value === "false") return false;
  return null;
}

export class ApiMock {
  readonly unanswered: string[] = [];
  readonly handoffs: HandoffCall[] = [];
  readonly recorded: RecordedRequest[] = [];
  readonly dials: Record<string, unknown>[] = [];
  readonly settingsSaves: Record<string, unknown>[] = [];
  readonly campaignCreates: Record<string, unknown>[] = [];
  user: User | null = null;
  loginMode: LoginMode = "ok";
  leads = new Map<string, LeadRecord>();
  jobs = new Map<string, HeldJob>();
  jobSeq = 0;
  pitchShouldFail = false;
  updateShouldFail = false;
  holdJobs = true;

  catalog: CatalogBusiness[] = clone(catalogBusinesses);
  campaigns: Campaign[] = clone(seedCampaigns);
  profiles: Profile[] = clone(seedProfiles);
  icps: IcpRow[] = clone(seedIcps);
  documents = new Map<string, KnowledgeDocument[]>([[seedProfiles[0].id, [clone(studioDocument)]]]);
  callTasks: CallTask[] = [clone(queuedCall), clone(secondQueuedCall)];
  calls: CallLog[] = [clone(finishedCall)];
  appointments: Array<Appointment & { call_id?: string | null }> = [todayBooking(), clone(laterBooking)];
  liveRooms: LiveRoom[] = [];
  users: User[] = [clone(operatorUser), clone(adminUser), clone(demoUser)];
  settings: VoiceSettings = clone(defaultVoiceSettings);
  slotValueUsd: number | null = 120;
  campaignSeq = 0;
  profileSeq = 0;
  icpSeq = 0;
  documentSeq = 0;
  userSeq = 0;

  constructor(private readonly page: Page) {}

  async install() {
    await this.page.route("**/api/**", (route) => this.handle(route));
  }

  signIn(user: User = operatorUser) {
    this.user = user;
  }

  signOut() {
    this.user = null;
  }

  loadLead(scenario: LeadScenarioId) {
    const record = leadRecord(scenario);
    this.leads.set(record.business.id, record);
    return record;
  }

  releaseJobs(outcome: "completed" | "failed" = "completed", error: string | null = null) {
    this.holdJobs = false;
    for (const held of this.jobs.values()) {
      held.released = true;
      held.outcome = outcome;
      held.error = error;
    }
  }

  assertAnswered() {
    if (this.unanswered.length) {
      throw new Error(`Unanswered API calls:\n${this.unanswered.join("\n")}`);
    }
  }

  lastRequest(method: string, path: string): RecordedRequest | undefined {
    for (let i = this.recorded.length - 1; i >= 0; i--) {
      const row = this.recorded[i];
      if (row.method === method && row.path === path) return row;
    }
    return undefined;
  }

  requestsTo(method: string, path: string): RecordedRequest[] {
    return this.recorded.filter((row) => row.method === method && row.path === path);
  }

  lastBusinessesQuery(): URLSearchParams {
    const last = this.lastRequest("GET", "/api/businesses");
    return new URLSearchParams(last?.search ?? "");
  }

  clearHome() {
    this.campaigns = [];
    this.catalog = [];
    this.callTasks = [];
    this.appointments = [];
  }

  private currentLead(id: string): LeadRecord | undefined {
    return this.leads.get(id);
  }

  private startJob(
    type: string,
    entityId: string,
    onComplete?: () => void,
    entityType = "business",
  ): Job {
    this.jobSeq += 1;
    const id = `job_${this.jobSeq}`;
    const job = makeJob(id, type, entityId, "running", null, entityType);
    this.jobs.set(id, {
      job,
      outcome: "completed",
      error: null,
      released: !this.holdJobs,
      onComplete,
    });
    return job;
  }

  private jobView(held: HeldJob): Job {
    if (!held.released) {
      return { ...held.job, status: "running", error: null };
    }
    if (held.outcome === "failed") {
      return { ...held.job, status: "failed", error: held.error };
    }
    return { ...held.job, status: "completed", error: null };
  }

  private applyPitch(lead: LeadRecord) {
    if (!lead.brief) return;
    const pitch = writtenPitch();
    const next: LeadBrief = {
      ...lead.brief,
      pitch,
      models: { ...lead.brief.models, pitch: "writer-a" },
      updated_at: nowIso(),
    };
    lead.brief = next;
  }

  private campaignBusinesses(campaignId: string): CatalogBusiness[] {
    return this.catalog.filter((row) => row.campaign_id === campaignId);
  }

  private campaignStats(campaignId: string): CampaignStatsDto {
    const rows = this.campaignBusinesses(campaignId);
    const pending = [...this.jobs.values()].filter(
      (held) => held.job.entity_id === campaignId && !held.released,
    ).length;
    return {
      businesses_discovered: rows.length,
      websites_found: rows.filter((row) => row.website_url).length,
      researched: rows.filter((row) => (row.research_status || "") === "completed").length,
      analyzed: rows.filter((row) => row.verdict).length,
      qualified_leads: rows.filter((row) => row.verdict === "strong" || row.verdict === "possible").length,
      contacts_found: rows.filter((row) => row.phone).length,
      jobs_pending: pending,
      jobs_failed: [...this.jobs.values()].filter(
        (held) => held.job.entity_id === campaignId && held.released && held.outcome === "failed",
      ).length,
      needs_review: rows.filter((row) => (row.research_status || "") === "failed").length,
    };
  }

  private filterCatalog(params: URLSearchParams): CatalogBusiness[] {
    const q = (params.get("q") || "").trim().toLowerCase();
    const campaignId = params.get("campaign_id") || "";
    const industry = params.get("industry") || "";
    const country = params.get("country") || "";
    const state = params.get("state") || "";
    const verdict = params.get("verdict") || "";
    const service = params.get("service") || "";
    const hasWebsite = truthyFlag(params.get("has_website"));
    const hasPhone = truthyFlag(params.get("has_phone"));
    const claimed = truthyFlag(params.get("claimed"));
    const ratingMin = params.get("rating_min");
    const ratingMax = params.get("rating_max");

    return this.catalog.filter((row) => {
      if (campaignId && row.campaign_id !== campaignId) return false;
      if (industry && row.industry !== industry) return false;
      if (country && row.country !== country) return false;
      if (state && row.state !== state) return false;
      if (verdict && row.verdict !== verdict) return false;
      if (service && !(row.services ?? []).some((svc) => svc.key === service && svc.offered)) {
        return false;
      }
      if (q) {
        const hay = `${row.name} ${row.domain} ${row.city}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (hasWebsite !== null && Boolean(row.website_url) !== hasWebsite) return false;
      if (hasPhone !== null && Boolean(row.phone) !== hasPhone) return false;
      if (claimed !== null && (row.gbp_claim_status === "claimed") !== claimed) return false;
      if (ratingMin && row.rating < Number(ratingMin)) return false;
      if (ratingMax && row.rating > Number(ratingMax)) return false;
      return true;
    });
  }

  private facets() {
    const countries = new Map<string, number>();
    const states: Record<string, { state: string; count: number }[]> = {};
    for (const row of this.catalog) {
      if (!row.country) continue;
      countries.set(row.country, (countries.get(row.country) ?? 0) + 1);
      if (!row.state) continue;
      const bucket = states[row.country] ?? [];
      const existing = bucket.find((item) => item.state === row.state);
      if (existing) existing.count += 1;
      else bucket.push({ state: row.state, count: 1 });
      states[row.country] = bucket;
    }
    return {
      countries: [...countries.entries()].map(([country, count]) => ({ country, count })),
      states,
    };
  }

  private readBody(request: { postDataJSON: () => unknown; postData: () => string | null }): unknown {
    try {
      return request.postDataJSON();
    } catch {
      return request.postData();
    }
  }

  private async handle(route: Route) {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method().toUpperCase();
    const label = `${method} ${path}`;
    const body = method === "GET" || method === "HEAD" ? null : this.readBody(request);
    this.recorded.push({ method, path, search: url.search, body });

    try {
      if (path === "/api/auth/me" && method === "GET") {
        if (!this.user) {
          await json(route, 401, { ok: false, error: "not authenticated" });
          return;
        }
        await json(route, 200, { ok: true, user: this.user });
        return;
      }

      if (path === "/api/auth/login" && method === "POST") {
        if (this.loginMode === "rate_limited") {
          await json(route, 429, { ok: false, error: RATE_LIMIT_MESSAGE });
          return;
        }
        const creds = (body ?? {}) as { email?: string; password?: string };
        const email = (creds.email || "").trim();
        const password = creds.password || "";
        if (this.loginMode === "invalid") {
          await json(route, 401, { ok: false, error: INVALID_CREDENTIALS });
          return;
        }
        if (email === OPERATOR_EMAIL && password === OPERATOR_PASSWORD) {
          this.user = operatorUser;
          await json(route, 200, { ok: true, user: operatorUser });
          return;
        }
        if (email === ADMIN_EMAIL && password === ADMIN_PASSWORD) {
          this.user = adminUser;
          await json(route, 200, { ok: true, user: adminUser });
          return;
        }
        if (email === DEMO_EMAIL && password === DEMO_PASSWORD) {
          this.user = demoUser;
          await json(route, 200, { ok: true, user: demoUser });
          return;
        }
        await json(route, 401, { ok: false, error: INVALID_CREDENTIALS });
        return;
      }

      if (path === "/api/auth/logout" && method === "POST") {
        this.user = null;
        await json(route, 200, { ok: true });
        return;
      }

      if (path === "/api/auth/users" && method === "GET") {
        await json(route, 200, { ok: true, users: this.users });
        return;
      }

      if (path === "/api/auth/users" && method === "POST") {
        const payload = (body ?? {}) as { email?: string; name?: string; role?: string };
        this.userSeq += 1;
        const created: User = {
          id: `user_created_${this.userSeq}`,
          email: String(payload.email || ""),
          name: String(payload.name || ""),
          role: String(payload.role || "operator"),
          created_at: nowIso(),
          expires_at: payload.role === "demo" ? "2027-03-20T00:00:00Z" : undefined,
        };
        this.users = [...this.users, created];
        await json(route, 201, { ok: true, user: created });
        return;
      }

      const userMatch = path.match(/^\/api\/auth\/users\/([^/]+)$/);
      if (userMatch && method === "DELETE") {
        this.users = this.users.filter((row) => row.id !== userMatch[1]);
        await json(route, 200, { ok: true });
        return;
      }

      if (path === "/api/profiles" && method === "GET") {
        await json(route, 200, { ok: true, profiles: this.profiles });
        return;
      }

      if (path === "/api/profiles" && method === "POST") {
        const payload = (body ?? {}) as Partial<Profile>;
        this.profileSeq += 1;
        const created: Profile = {
          ...clone(seedProfiles[0]),
          id: `profile_created_${this.profileSeq}`,
          name: String(payload.name || "New profile"),
          kind: payload.kind === "agency" ? "agency" : "freelancer",
          description: String(payload.description || ""),
          website_url: String(payload.website_url || ""),
          created_at: nowIso(),
          updated_at: nowIso(),
        };
        this.profiles = [...this.profiles, created];
        await json(route, 201, { ok: true, profile: created });
        return;
      }

      const docsMatch = path.match(/^\/api\/profiles\/([^/]+)\/documents$/);
      if (docsMatch && method === "GET") {
        await json(route, 200, { ok: true, documents: this.documents.get(docsMatch[1]) ?? [] });
        return;
      }
      if (docsMatch && method === "POST") {
        const payload = (body ?? {}) as { filename?: string; content_type?: string; content_base64?: string };
        this.documentSeq += 1;
        const profileId = docsMatch[1];
        const doc: KnowledgeDocument = {
          id: `doc_created_${this.documentSeq}`,
          profile_id: profileId,
          filename: String(payload.filename || "upload.txt"),
          r2_key: `profiles/${profileId}/${payload.filename || "upload.txt"}`,
          content_type: String(payload.content_type || "text/plain"),
          byte_size: Math.floor(((payload.content_base64 || "").length * 3) / 4),
          status: "processing",
          version: 1,
          active: 1,
          error: "",
          uploaded_at: nowIso(),
          processed_at: "",
        };
        const list = this.documents.get(profileId) ?? [];
        this.documents.set(profileId, [...list, doc]);
        const job = this.startJob(
          "knowledge_index",
          doc.id,
          () => {
            doc.status = "indexed";
            doc.processed_at = nowIso();
          },
          "document",
        );
        await json(route, 201, { ok: true, document: doc, job_id: job.id });
        return;
      }

      if (path === "/api/icps" && method === "GET") {
        const profileId = url.searchParams.get("profile_id") || "";
        const rows = profileId ? this.icps.filter((row) => row.profile_id === profileId) : this.icps;
        await json(route, 200, { ok: true, icps: rows });
        return;
      }

      if (path === "/api/icps/generate" && method === "POST") {
        const payload = (body ?? {}) as { profile_id?: string; prompt?: string; title?: string };
        this.icpSeq += 1;
        const created: IcpRow = {
          id: `icp_created_${this.icpSeq}`,
          profile_id: String(payload.profile_id || ""),
          version: 1,
          status: "draft",
          title: String(payload.title || "Untitled target customer"),
          prompt: String(payload.prompt || ""),
          icp_json: {},
          approved_at: "",
          created_at: nowIso(),
          updated_at: nowIso(),
          icp: { target_industries: ["Bakery"], geographies: [{ city: "Portland", state: "Oregon", country: "US" }] },
        };
        this.icps = [created, ...this.icps];
        await json(route, 201, { ok: true, icp: created });
        return;
      }

      const icpStatus = path.match(/^\/api\/icps\/([^/]+)\/status$/);
      if (icpStatus && method === "POST") {
        const row = this.icps.find((item) => item.id === icpStatus[1]);
        if (!row) {
          await json(route, 404, { ok: false, error: "not found" });
          return;
        }
        row.status = "approved";
        row.approved_at = nowIso();
        await json(route, 200, { ok: true, icp: row });
        return;
      }

      if (path === "/api/knowledge/search" && method === "POST") {
        await json(route, 200, {
          ok: true,
          snippets: SEARCH_SNIPPET,
          hits: [{ document_id: studioDocument.id, chunk_id: "chunk_1", score: 0.91, text: SEARCH_SNIPPET, filename: SEARCH_FILENAME }],
        });
        return;
      }

      if (path === "/api/campaigns" && method === "GET") {
        await json(route, 200, { ok: true, campaigns: this.campaigns });
        return;
      }

      if (path === "/api/campaigns" && method === "POST") {
        const payload = (body ?? {}) as Record<string, unknown>;
        this.campaignCreates.push(payload);
        this.campaignSeq += 1;
        const industries = normalizeIndustries(payload);
        const created: Campaign = {
          ...clone(portlandBakeries),
          id: `camp_created_${this.campaignSeq}`,
          name: String(payload.name || "New campaign"),
          description: String(payload.description || ""),
          industries,
          industry: industries.join(", "),
          geography: (payload.geography as Campaign["geography"]) || { country: "US" },
          filters: (payload.filters as Campaign["filters"]) || {},
          status: "draft",
          created_at: nowIso(),
          updated_at: nowIso(),
        };
        this.campaigns = [created, ...this.campaigns];
        await json(route, 201, { ok: true, campaign: created });
        return;
      }

      if (path === "/api/campaigns/from-icp" && method === "POST") {
        const payload = (body ?? {}) as Record<string, unknown>;
        this.campaignSeq += 1;
        const industries = normalizeIndustries(payload);
        const names = industries.length ? industries : ["Bakery"];
        const created: Campaign = {
          ...clone(portlandBakeries),
          id: `camp_from_icp_${this.campaignSeq}`,
          name: "From target customer",
          industries: names,
          industry: names.join(", "),
          atlas_icp_id: String(payload.icp_id || ""),
          status: "draft",
        };
        this.campaigns = [created, ...this.campaigns];
        await json(route, 201, { ok: true, campaign: created });
        return;
      }

      const campaignMatch = path.match(/^\/api\/campaigns\/([^/]+)(?:\/([^/]+))?$/);
      if (campaignMatch) {
        const id = decodeURIComponent(campaignMatch[1]);
        const leaf = campaignMatch[2];
        const campaign = this.campaigns.find((row) => row.id === id);
        if (!campaign) {
          await json(route, 404, { ok: false, error: "not found" });
          return;
        }
        if (!leaf && method === "GET") {
          await json(route, 200, { ok: true, campaign, stats: this.campaignStats(id) });
          return;
        }
        if (leaf === "discover" && method === "POST") {
          campaign.status = "active";
          const job = this.startJob(
            "discover_campaign",
            id,
            () => {
              campaign.status = "active";
            },
            "campaign",
          );
          await json(route, 202, { ok: true, job });
          return;
        }
        if (leaf === "research" && method === "POST") {
          await json(route, 202, { ok: true });
          return;
        }
      }

      if (path === "/api/businesses" && method === "GET") {
        const filtered = this.filterCatalog(url.searchParams);
        const limit = Math.max(1, Number(url.searchParams.get("limit") || 50) || 50);
        const offset = Math.max(0, Number(url.searchParams.get("offset") || 0) || 0);
        await json(route, 200, {
          ok: true,
          items: filtered.slice(offset, offset + limit),
          total: filtered.length,
        });
        return;
      }

      if (path === "/api/businesses/facets" && method === "GET") {
        await json(route, 200, { ok: true, ...this.facets() });
        return;
      }

      const jobMatch = path.match(/^\/api\/jobs\/([^/]+)$/);
      if (jobMatch && method === "GET") {
        const held = this.jobs.get(jobMatch[1]);
        if (!held) {
          await json(route, 404, { ok: false, error: "not found" });
          return;
        }
        const view = this.jobView(held);
        if (held.released && held.outcome === "completed" && held.onComplete) {
          const done = held.onComplete;
          held.onComplete = undefined;
          done();
        }
        await json(route, 200, { ok: true, job: view });
        return;
      }

      if (path === "/api/call-tasks" && method === "GET") {
        await json(route, 200, { tasks: this.callTasks });
        return;
      }

      const taskMatch = path.match(/^\/api\/call-tasks\/([^/]+)(?:\/([^/]+))?$/);
      if (taskMatch) {
        const id = decodeURIComponent(taskMatch[1]);
        const leaf = taskMatch[2];
        const task = this.callTasks.find((row) => row.id === id);
        if (!task) {
          await json(route, 404, { ok: false, error: "not found" });
          return;
        }
        if (!leaf && method === "PATCH") {
          const payload = (body ?? {}) as Partial<CallTask>;
          Object.assign(task, payload, { updated_at: nowIso() });
          await json(route, 200, { task });
          return;
        }
        if (leaf === "dial" && method === "POST") {
          task.status = "dialing";
          task.room = `call-${task.phone.replace("+", "")}-1001`;
          await json(route, 200, { task, dispatch: { room: task.room, phone: task.phone } });
          return;
        }
        if (leaf === "cancel" && method === "POST") {
          task.status = "cancelled";
          await json(route, 200, { task });
          return;
        }
      }

      if (path === "/api/call" && method === "POST") {
        const payload = (body ?? {}) as Record<string, unknown>;
        this.dials.push(payload);
        const phone = String(payload.phone || "");
        const room = `call-${phone.replace("+", "")}-2002`;
        this.liveRooms = [
          {
            room,
            phone,
            lead_name: String(payload.lead_name || ""),
            participants: 1,
            attempt: 1,
          },
        ];
        await json(route, 200, { status: "dialing", room, phone, attempt: 1 });
        return;
      }

      if (path === "/api/calls/live" && method === "GET") {
        await json(route, 200, { active_calls: this.liveRooms.length, rooms: this.liveRooms });
        return;
      }

      if (path === "/api/call-progress" && method === "GET") {
        await json(route, 200, {
          phone: url.searchParams.get("phone") || "",
          attempt: 1,
          max_attempts: 3,
          phase: "dialing",
          label: "Dialing",
          detail: "Waiting for agent to join.",
          room: url.searchParams.get("room") || "",
          exists: true,
          participants: 1,
          publishers: 1,
          retrying: false,
          latest_call: null,
        });
        return;
      }

      if (path === "/api/call/drop" && method === "POST") {
        this.liveRooms = [];
        await json(route, 200, { ok: true, dropped: [] });
        return;
      }

      if (path === "/api/calls" && method === "GET") {
        await json(route, 200, this.calls);
        return;
      }

      if (path === "/api/appointments" && method === "GET") {
        await json(route, 200, this.appointments);
        return;
      }

      if (path === "/api/settings" && method === "GET") {
        await json(route, 200, settingsPayload(this.settings, this.slotValueUsd));
        return;
      }

      if (path === "/api/settings" && method === "POST") {
        const payload = (body ?? {}) as Record<string, unknown>;
        this.settingsSaves.push(payload);
        this.settings = {
          ...this.settings,
          persona_name: String(payload.persona_name ?? this.settings.persona_name),
          voice: String(payload.voice ?? this.settings.voice),
          language: String(payload.language ?? this.settings.language),
          market: String(payload.market ?? this.settings.market),
          timezone: String(payload.timezone ?? this.settings.timezone),
          time_format: String(payload.time_format ?? this.settings.time_format),
          vad_silence_ms: Number(payload.vad_silence_ms ?? this.settings.vad_silence_ms),
          vad_end_sensitivity: String(payload.vad_end_sensitivity ?? this.settings.vad_end_sensitivity),
          vad_prefix_padding_ms: Number(payload.vad_prefix_padding_ms ?? this.settings.vad_prefix_padding_ms),
          voice_engine: payload.voice_engine === "pipeline" ? "pipeline" : "realtime",
          voice_model: String(payload.voice_model ?? this.settings.voice_model),
        };
        if ("slot_value_usd" in payload) {
          this.slotValueUsd =
            payload.slot_value_usd == null || payload.slot_value_usd === ""
              ? null
              : Number(payload.slot_value_usd);
        }
        await json(route, 200, settingsPayload(this.settings, this.slotValueUsd));
        return;
      }

      if (path === "/api/insights/funnel" && method === "GET") {
        await json(route, 200, funnelInsight);
        return;
      }
      if (path === "/api/insights/segments" && method === "GET") {
        await json(route, 200, segmentsInsight);
        return;
      }
      if (path === "/api/insights/digest" && method === "GET") {
        await json(route, 200, digestInsight);
        return;
      }

      const bizMatch = path.match(/^\/api\/businesses\/([^/]+)(?:\/([^/]+))?$/);
      if (bizMatch) {
        const id = decodeURIComponent(bizMatch[1]);
        const leaf = bizMatch[2];
        const lead = this.currentLead(id) ?? (scenarioByBusinessId[id] ? this.loadLead(scenarioByBusinessId[id]) : undefined);
        if (!lead) {
          await json(route, 404, { ok: false, error: "not found" });
          return;
        }

        if (!leaf && method === "GET") {
          await json(route, 200, { ok: true, business: lead.business, sources: lead.sources });
          return;
        }
        if (leaf === "research" && method === "GET") {
          await json(route, 200, { ok: true, research: lead.research });
          return;
        }
        if (leaf === "score" && method === "GET") {
          await json(route, 200, { ok: true, score: lead.score });
          return;
        }
        if (leaf === "contacts" && method === "GET") {
          await json(route, 200, {
            ok: true,
            enrichment: lead.enrichment,
            contacts: lead.contacts,
          });
          return;
        }
        if (leaf === "dossier" && method === "GET") {
          await json(route, 200, { ok: true, dossier: lead.dossier });
          return;
        }
        if (leaf === "brief" && method === "GET") {
          await json(route, 200, { ok: true, brief: lead.brief });
          return;
        }
        if (leaf === "research" && method === "POST") {
          const job = this.startJob("research_business", id);
          if (this.updateShouldFail) {
            const held = this.jobs.get(job.id);
            if (held) {
              held.outcome = "failed";
              held.error = "The website timed out.";
            }
          }
          await json(route, 202, { ok: true, job });
          return;
        }
        if (leaf === "brief" && method === "POST") {
          const job = this.startJob("lead_brief", id);
          await json(route, 202, { ok: true, job });
          return;
        }
        if (leaf === "pitch" && method === "POST") {
          const job = this.startJob("lead_pitch", id, () => this.applyPitch(lead));
          if (this.pitchShouldFail) {
            const held = this.jobs.get(job.id);
            if (held) {
              held.outcome = "failed";
              held.error = "The pitch writer stopped.";
              held.onComplete = undefined;
            }
          }
          await json(route, 202, { ok: true, job });
          return;
        }
        if (leaf === "handoff" && method === "POST") {
          const payload = (body ?? {}) as Record<string, unknown>;
          this.handoffs.push({
            company_profile_id: String(payload.company_profile_id ?? ""),
            body: payload,
          });
          await json(route, 201, { ok: true });
          return;
        }
        if (leaf === "analyze" && method === "POST") {
          const job = this.startJob("analyze_business", id);
          await json(route, 202, { ok: true, job });
          return;
        }
        if (leaf === "enrich" && method === "POST") {
          const job = this.startJob("enrich_business", id);
          await json(route, 202, { ok: true, job });
          return;
        }
        if (leaf === "dossier" && method === "POST") {
          const job = this.startJob("generate_dossier", id);
          await json(route, 202, { ok: true, job });
          return;
        }
      }

      this.unanswered.push(label);
      await json(route, 599, { ok: false, error: `unanswered ${label}` });
    } catch (err) {
      this.unanswered.push(`${label} (${err instanceof Error ? err.message : "handler error"})`);
      await json(route, 599, { ok: false, error: "mock handler error" });
    }
  }
}
