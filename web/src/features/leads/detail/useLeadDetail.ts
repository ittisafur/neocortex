import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useOutletContext, useParams, useSearchParams } from "react-router-dom";
import type { AuthOutletContext } from "@/components/layout/AppShell";
import { api } from "@/lib/api";
import type { Business, Job, Profile } from "@/lib/types";
import type { LeadBrief } from "@/features/leads/brief/types";
import type {
  ContactDto,
  DossierDto,
  EnrichmentDto,
  LeadScoreDto,
  ResearchDto,
  SourceDto,
} from "@/features/leads/types";

const SUCCESS_BANNER_MS = 8000;

function isTerminal(status?: string) {
  const s = (status || "").toLowerCase();
  return s === "completed" || s === "failed";
}

export type BusinessDetailData = {
  business: Business;
  sources: SourceDto[];
  research: ResearchDto | null;
  score: LeadScoreDto | null;
  contacts: ContactDto[];
  enrichment: EnrichmentDto | null;
  dossier: DossierDto | null;
};

type ActionResponse = {
  ok: boolean;
  job?: Job;
  skipped?: boolean;
  reason?: string;
};

function errMessage(err: unknown): string {
  return err instanceof Error ? err.message : "Request failed";
}

/** Everything the lead page shows and can do. Tabs get it as `lead`. */
export function useLeadDetail() {
  const { id } = useParams<{ id: string }>();
  const [searchParams] = useSearchParams();
  const campaignId = searchParams.get("campaign_id") ?? "";
  const qc = useQueryClient();
  const { user } = useOutletContext<AuthOutletContext>();
  const canSpend = user.role !== "demo";

  const [actionError, setActionError] = useState<string | null>(null);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [jobSeed, setJobSeed] = useState<Job | null>(null);
  const [finishedJob, setFinishedJob] = useState<Job | null>(null);
  const [jobLabel, setJobLabel] = useState("Job");
  const [profileId, setProfileId] = useState("");
  const [writingAngleId, setWritingAngleId] = useState<string | null>(null);
  const actionLock = useRef(false);
  /** One queued call per visit: a late second click must not ring them twice. */
  const jakeQueued = useRef(false);
  const successTimer = useRef<number | null>(null);

  function clearSuccessTimer() {
    if (successTimer.current !== null) {
      window.clearTimeout(successTimer.current);
      successTimer.current = null;
    }
  }

  function clearFinishedJob() {
    clearSuccessTimer();
    setFinishedJob(null);
  }

  function dismissJob() {
    clearFinishedJob();
  }

  /** One in-flight action at a time. A second call before the first request settles does nothing. */
  function beginAction(): boolean {
    if (actionLock.current) return false;
    if (activeJobId) return false;
    actionLock.current = true;
    clearFinishedJob();
    setActionError(null);
    return true;
  }

  function endAction() {
    actionLock.current = false;
  }

  const profiles = useQuery({
    queryKey: ["profiles"],
    queryFn: async () => {
      const res = await api.get<{ ok: boolean; profiles: Profile[] }>("/api/profiles");
      return res.profiles ?? [];
    },
  });

  useEffect(() => {
    if (profileId) return;
    const first = profiles.data?.[0]?.id;
    if (first) setProfileId(first);
  }, [profiles.data, profileId]);

  const detail = useQuery({
    queryKey: ["business-detail", id],
    enabled: Boolean(id),
    queryFn: async (): Promise<BusinessDetailData> => {
      const detailRes = await api.get<{
        ok: boolean;
        business: Business;
        sources: SourceDto[];
      }>(`/api/businesses/${id}`);

      const [res, sc, contactRes, dossierRes] = await Promise.all([
        api.get<{ ok: boolean; research: ResearchDto | null }>(
          `/api/businesses/${id}/research`,
        ),
        api.get<{ ok: boolean; score: LeadScoreDto | null }>(
          `/api/businesses/${id}/score`,
        ),
        api.get<{
          ok: boolean;
          enrichment: EnrichmentDto | null;
          contacts: ContactDto[];
        }>(`/api/businesses/${id}/contacts`),
        api.get<{ ok: boolean; dossier: DossierDto | null }>(
          `/api/businesses/${id}/dossier`,
        ),
      ]);

      return {
        business: detailRes.business,
        sources: detailRes.sources ?? [],
        research: res.research,
        score: sc.score,
        contacts: contactRes.contacts ?? [],
        enrichment: contactRes.enrichment,
        dossier: dossierRes.dossier,
      };
    },
  });

  const briefQuery = useQuery({
    queryKey: ["business-brief", id],
    enabled: Boolean(id),
    queryFn: async () => {
      const res = await api.get<{ ok: boolean; brief: LeadBrief | null }>(
        `/api/businesses/${id}/brief`,
      );
      return res.brief ?? null;
    },
  });

  const jobQuery = useQuery({
    queryKey: ["job", activeJobId],
    enabled: Boolean(activeJobId),
    queryFn: () =>
      api.get<{ ok: boolean; job: Job }>(`/api/jobs/${activeJobId}`),
    refetchInterval: (query) => {
      const status = (query.state.data?.job?.status || "").toLowerCase();
      return isTerminal(status) ? false : 1500;
    },
  });

  const liveJob = activeJobId ? (jobQuery.data?.job ?? jobSeed) : null;
  const shownJob = liveJob ?? finishedJob;
  const jobFailed = (finishedJob?.status || "").toLowerCase() === "failed";

  useEffect(() => {
    const job = jobQuery.data?.job;
    if (!job || !activeJobId) return;
    const status = (job.status || "").toLowerCase();
    if (!isTerminal(status)) return;

    setFinishedJob(job);
    if (status === "completed") {
      clearSuccessTimer();
      successTimer.current = window.setTimeout(() => {
        setFinishedJob(null);
        successTimer.current = null;
      }, SUCCESS_BANNER_MS);
    }
    void qc.invalidateQueries({ queryKey: ["business-detail", id] });
    void qc.invalidateQueries({ queryKey: ["business-brief", id] });
    setActiveJobId(null);
    setJobSeed(null);
    setWritingAngleId(null);
  }, [jobQuery.data?.job, activeJobId, id, qc]);

  useEffect(() => () => clearSuccessTimer(), []);

  function onJobStarted(job: Job, label: string) {
    setActionError(null);
    setJobLabel(label);
    setJobSeed(job);
    setActiveJobId(job.id);
    setFinishedJob(null);
  }

  async function handleActionResult(res: ActionResponse, label: string) {
    if (res.skipped) {
      await qc.invalidateQueries({ queryKey: ["business-detail", id] });
      await qc.invalidateQueries({ queryKey: ["business-brief", id] });
      setWritingAngleId(null);
      return;
    }
    if (res.job) {
      onJobStarted(res.job, label);
      return;
    }
    await qc.invalidateQueries({ queryKey: ["business-detail", id] });
    await qc.invalidateQueries({ queryKey: ["business-brief", id] });
    setWritingAngleId(null);
  }

  const researchMutation = useMutation({
    mutationFn: () =>
      api.post<ActionResponse>(`/api/businesses/${id}/research`, { force: true }),
    onSuccess: (res) => void handleActionResult(res, "Website research"),
    onError: (err) => setActionError(errMessage(err)),
    onSettled: endAction,
  });

  const analyzeMutation = useMutation({
    mutationFn: () =>
      api.post<ActionResponse>(`/api/businesses/${id}/analyze`, { force: true }),
    onSuccess: (res) => void handleActionResult(res, "AI analysis"),
    onError: (err) => setActionError(errMessage(err)),
    onSettled: endAction,
  });

  const enrichMutation = useMutation({
    mutationFn: () =>
      api.post<ActionResponse>(`/api/businesses/${id}/enrich`, { force: true }),
    onSuccess: (res) => void handleActionResult(res, "Contact enrichment"),
    onError: (err) => setActionError(errMessage(err)),
    onSettled: endAction,
  });

  const dossierMutation = useMutation({
    mutationFn: () =>
      api.post<ActionResponse>(`/api/businesses/${id}/dossier`, {
        force: true,
        campaign_id: campaignId,
      }),
    onSuccess: (res) => void handleActionResult(res, "Dossier"),
    onError: (err) => setActionError(errMessage(err)),
    onSettled: endAction,
  });

  const briefMutation = useMutation({
    mutationFn: () =>
      api.post<ActionResponse>(`/api/businesses/${id}/brief`, { force: true }),
    onSuccess: (res) => void handleActionResult(res, "AI analysis"),
    onError: (err) => setActionError(errMessage(err)),
    onSettled: endAction,
  });

  const pitchMutation = useMutation({
    mutationFn: (angleId: string) =>
      api.post<ActionResponse>(`/api/businesses/${id}/pitch`, { angle_id: angleId }),
    onSuccess: (res) => void handleActionResult(res, "Pitch"),
    onError: (err) => {
      setWritingAngleId(null);
      setActionError(errMessage(err));
    },
    onSettled: endAction,
  });

  const handoffMutation = useMutation({
    mutationFn: (payload: Record<string, unknown>) =>
      api.post(`/api/businesses/${id}/handoff`, payload),
    onSuccess: () => {
      setActionError(null);
      void qc.invalidateQueries({ queryKey: ["business-detail", id] });
    },
    onError: (err) => {
      jakeQueued.current = false;
      setActionError(errMessage(err));
    },
    onSettled: endAction,
  });

  const actionPending =
    researchMutation.isPending ||
    analyzeMutation.isPending ||
    enrichMutation.isPending ||
    dossierMutation.isPending ||
    handoffMutation.isPending ||
    briefMutation.isPending ||
    pitchMutation.isPending ||
    Boolean(activeJobId);

  function run(mutate: () => void) {
    if (!beginAction()) return;
    mutate();
  }

  function callWithJake() {
    const business = detail.data?.business;
    const dossier = detail.data?.dossier;
    if (!business) return;
    if (!profileId) {
      setActionError("Pick a profile for the call first.");
      return;
    }
    if (jakeQueued.current || !beginAction()) return;
    jakeQueued.current = true;
    handoffMutation.mutate({
      campaign_id: campaignId,
      company_profile_id: profileId,
      phone: business.phone || "",
      lead_name: business.name,
      company_name: business.name,
      call_opener: dossier?.call_opener || "",
      messaging_angle: dossier?.angle || "",
      dossier_id: dossier?.id || "",
      pain_points: dossier?.pain_summary ?? [],
    });
  }

  return {
    id: id ?? "",
    detail,
    brief: briefQuery.data ?? null,
    briefLoading: briefQuery.isPending,
    briefError: briefQuery.isError ? errMessage(briefQuery.error) : null,
    profiles: profiles.data ?? [],
    profileId,
    setProfileId,
    canSpend,
    busy: actionPending,
    actionError,
    activeJob: shownJob,
    jobLabel,
    jobFailed,
    dismissJob,
    writingAngleId,
    queuedForVoice: handoffMutation.isSuccess,
    /** Re-reads the website, then contacts and analysis. */
    updateLead: () =>
      run(() =>
        (detail.data?.business.website_url ? researchMutation : briefMutation).mutate(),
      ),
    redoAnalysis: () => run(() => briefMutation.mutate()),
    findContacts: () => run(() => enrichMutation.mutate()),
    rescore: () => run(() => analyzeMutation.mutate()),
    rewriteNote: () => run(() => dossierMutation.mutate()),
    writePitch: (angleId: string) => {
      if (!beginAction()) return;
      setWritingAngleId(angleId);
      pitchMutation.mutate(angleId);
    },
    callWithJake,
  };
}

export type LeadDetail = ReturnType<typeof useLeadDetail>;

/** What every tab receives. `data` and `brief` are loaded; `brief` may be null. */
export type LeadTabProps = {
  lead: LeadDetail;
  data: BusinessDetailData;
  brief: LeadBrief | null;
};
