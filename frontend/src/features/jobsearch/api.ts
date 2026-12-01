import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { api, qs } from "../../lib/api";

export type Salary = { amount: number; unit: string; currency: string };

export type ImportRun = {
  at: string;
  source: string;
  started?: string | null;
  listed: number;
  new: number;
  duplicates?: number;
  reposts?: number;
  failed: number;
  complete: boolean;
  pruned?: number;
  errors: string[];
};

export type JobsearchStatus = {
  lastImport: ImportRun | null;
  doneToday: boolean;
  counts: { active: number; duplicates: number; reposts: number; gone: number };
  runs: ImportRun[];
  sources: SourceStatus[];
};

/** A job board: how its postings are collected and how far along they are. */
export type SourceStatus = {
  name: string;
  label: string;
  collect: "server" | "pc" | null;
  steps: string[];
  installed: boolean;
  counts: Partial<Record<"listed" | "fetched" | "pending" | "failed" | "unscored" | "gone" | "total", number>>;
  lastRun: { at: string } | null;
};

/** A home in reach of a posting; ``minutes`` by car, one way (null = not fetched yet). */
export type Near = { label: string; km: number; minutes: number | null; estimated: boolean };

export type ProfileFit = {
  slug: string;
  title: string;
  fit: number;
  skills: number;
  title_match: number;
  matched: string[];
};

export type Fit = {
  fit: number;
  profile: string | null;
  profile_title: string | null;
  profiles: ProfileFit[];
  homes: Near[];
  nearest: Near | null;
  remote: boolean;
  passed: boolean;
  /** The living scenario that counts, its label and the home office it wants negotiated. */
  scenario: string | null;
  scenario_label: string;
  homeoffice_days: number;
  /** By car from the home of the scenario (null: an area or remote). */
  minutes: number | null;
  reach: boolean;
  /** The rank of the scenario: the factor on the ranking. */
  penalty: number;
  /** Driving minutes that could change the scenario are still missing. */
  pending: boolean;
};

export type Commute = {
  homes: Record<string, { car: number | null; estimated: boolean }>;
  minutes: number | null;
  factor: number;
};

/** A living scenario: where it holds, what to negotiate, and how the owner ranks it. */
export type ScenarioInfo = {
  key: string;
  label: string;
  kind: "drive" | "area" | "remote";
  rank: number;
  area: string;
  condition: string;
  homeofficeDays: number;
  how: string;
};

export type FitOptions = {
  profiles: { slug: string; title: string }[];
  homes: { label: string; lat: number; lon: number }[];
  /** With the online postings each holds and how many of them pass the prefilter. */
  scenarios: (ScenarioInfo & { reach: number; passed: number })[];
  sources: { name: string; label: string }[];
};

export type Recommendation = "apply" | "maybe" | "no";

export type AssessmentSummary = {
  recommendation: Recommendation | null;
  fit: number | null;
  bestProfile: string | null;
  summary: string;
  at: string | null;
  kind?: "auto" | "manual" | "sample" | null;
  stale: boolean;
};

export type Requirement = { skill: string; importance: "must" | "should" | "nice"; group: string };

/** The owner's answer to a posting. */
export type Decision = {
  decision: "yes" | "no" | null;
  reason: string;
  origin: "recommended" | "missed";
  at: string;
  diagnosis?: Diagnosis | null;
  verdict?: Recommendation | null;
};

/** At which stage of the pipeline a posting got stuck. */
export type Diagnosis = { stage: string; detail: string };

export type TraceEntry = { stage: string; outcome: string; score: number | null; detail: string; version: string; at: string };

export type AssessmentDetail = AssessmentSummary & {
  detail: {
    recommendation: Recommendation;
    fit: number;
    best_profile: string;
    summary: string;
    profiles: { slug: string; fit: number; reason: string }[];
    strengths: string[];
    gaps: string[];
    red_flags: string[];
    questions: string[];
    company: string;
    missing_skills: string[];
    requirements?: Requirement[];
    home_office?: string;
  } | null;
  research: string;
  error: string | null;
  usage: { eur: number; tokens: number; searches: number; listEur: number } | null;
};

export type MatcherStatus = {
  configured: boolean;
  dailyLimits?: Record<string, number>;
  autoBySource?: Record<string, number>;
  samplesBySource?: Record<string, number>;
  screenedBySource?: Record<string, number>;
  dailyLimit?: number;
  manualLimit?: number;
  autoToday?: number;
  manualToday?: number;
  queued?: number;
};

export type PostingRow = {
  key: string;
  source: string;
  sourceLabel?: string;
  decision?: Decision;
  id: string;
  url: string;
  title: string;
  company: string;
  place: string;
  salary: Salary | null;
  employment_type: string[];
  skills: string[];
  industry: string;
  date_posted: string | null;
  valid_through: string | null;
  firstSeen: string | null;
  lastSeen: string | null;
  goneAt: string | null;
  duplicateOf: string | null;
  repostOf: string | null;
  application: string | null;
  duplicateCount?: number;
  fit?: Fit;
  commute?: Commute;
  assessment?: AssessmentSummary;
};

export type PostingDetail = Omit<PostingRow, "assessment"> & {
  description: string;
  benefits: string[];
  related: PostingRow[];
  assessment?: AssessmentDetail;
  queued?: boolean;
  facts?: Record<string, unknown>;
  diagnosis?: Diagnosis;
  screen?: { score: number; note: string; at: string | null };
  trace?: TraceEntry[];
};

/** A posting as the recommendations show it: with what the AI said about it. */
export type Card = Omit<PostingRow, "assessment"> & {
  missing?: boolean;
  queued?: boolean;
  assessment?: AssessmentSummary & {
    strengths: string[];
    gaps: string[];
    redFlags: string[];
    homeOffice: string;
    error: string | null;
  };
};

export type WishFinding = { id: string; text: string; because: string; keys: string[]; at: string };

export type Recommendations = {
  open: Card[];
  yes: Card[];
  picked: Card[];
  no: Card[];
  findings: WishFinding[];
  wishesFile: string;
};

export type PostingsPage = { total: number; offset: number; items: PostingRow[] };

export type PostingsFilter = {
  q: string;
  source: string;
  verdict: "" | Recommendation | "none";
  duplicates: boolean;
  gone: boolean;
  applied: boolean;
  days: number | null;
  sort: "new" | "fit" | "match";
  profile: string;
  scenario: string;
  reach: boolean;
  passed: boolean;
  recommended: boolean;
};

export const PAGE_SIZE = 50;

export const jobsearchStatusQuery = queryOptions({
  queryKey: ["jobsearch", "status"],
  queryFn: () => api<JobsearchStatus>("/api/jobsearch/status"),
});

export const postingsQuery = (filter: PostingsFilter, offset: number) =>
  queryOptions({
    queryKey: ["jobsearch", "postings", filter, offset],
    queryFn: () => {
      const params: Record<string, string> = { offset: String(offset), limit: String(PAGE_SIZE) };
      if (filter.q.trim()) params.q = filter.q.trim();
      if (filter.source) params.source = filter.source;
      if (filter.verdict) params.verdict = filter.verdict;
      if (filter.duplicates) params.duplicates = "true";
      if (filter.gone) params.gone = "true";
      if (filter.applied) params.applied = "true";
      if (filter.days) params.days = String(filter.days);
      if (filter.sort !== "new") params.sort = filter.sort;
      if (filter.profile) params.profile = filter.profile;
      if (filter.scenario) params.scenario = filter.scenario;
      if (filter.reach) params.reach = "true";
      if (filter.passed) params.passed = "true";
      if (filter.recommended) params.recommended = "true";
      return api<PostingsPage>(`/api/jobsearch/postings?${qs(params)}`);
    },
    placeholderData: keepPreviousData,
  });

export const fitOptionsQuery = queryOptions({
  queryKey: ["jobsearch", "fit-options"],
  queryFn: () => api<FitOptions>("/api/jobsearch/fit/options"),
});

export const matcherQuery = queryOptions({
  queryKey: ["jobsearch", "matcher"],
  queryFn: () => api<MatcherStatus>("/api/jobsearch/matcher"),
});

export const requestAssessment = (key: string) => {
  const [source, id] = key.split(":");
  return api<{ queued: boolean; position: number }>(`/api/jobsearch/postings/${source}/${id}/assess`, { method: "POST" });
};

export const recommendationsQuery = queryOptions({
  queryKey: ["jobsearch", "recommendations"],
  queryFn: () => api<Recommendations>("/api/jobsearch/recommendations"),
});

export const decide = (key: string, decision: "yes" | "no" | null, reason = "") => {
  const [source, id] = key.split(":");
  return api<{ decision: Decision; queued: boolean }>(`/api/jobsearch/postings/${source}/${id}/decision`, {
    method: "POST",
    json: { decision, reason },
  });
};

export const answerFinding = (id: string, status: "accepted" | "dismissed") =>
  api<{ id: string; status: string }>(`/api/jobsearch/findings/${encodeURIComponent(id)}`, { method: "POST", json: { status } });

export type Verdicts = { apply: number; maybe: number; no: number };

export type Stage = "active" | "reach" | "passed" | "screened" | "assessed" | "apply" | "yes" | "applied";
export type StageCounts = Record<Stage | "maybe" | "no" | "open", number>;

export type QualityPoint = {
  key: string;
  title: string;
  prefilter: number;
  ai: number | null;
  recommendation: Recommendation | null;
  kind?: string | null;
};

export type Quality = {
  assessed: number;
  points: QualityPoint[];
  prefilterMean: number | null;
  aiMean: number | null;
  offset: number | null;
  sameProfile: number | null;
  hitRate: number;
  byProfile: { slug: string; title: string; counts: Verdicts }[];
  stale: number;
  tokensMean: number | null;
  listEurMean: number | null;
  listEurTotal: number;
};

export type LearnCounts = { recommended: number; yes: number; no: number; undecided: number };

export type Dashboard = {
  generatedAt: string;
  goodFit: number;
  sources: { name: string; label: string }[];
  funnel: {
    stages: Stage[];
    bySource: Record<string, StageCounts>;
    total: StageCounts;
    open: number;
    daysLeft: number | null;
    matcher: MatcherStatus;
    ops: {
      source: string;
      collect: "server" | "pc" | null;
      lastRun: string | null;
      pending: number;
      unscored: number;
      quota: number | null;
      used: number;
      screenQuota: number;
      screened: number;
      sampleSlots: number;
      samples: number;
    }[];
  };
  learning: {
    weeks: { week: string; bySource: Record<string, LearnCounts>; picked: Record<string, number> }[];
    bySource: Record<
      string,
      LearnCounts & { picked: number; yesRate: number | null; samples: number; sampleApply: number; sampleYes: number }
    >;
    picked: { stage: string; count: number }[];
    watch: number;
    applied: number;
  };
  demand: {
    slug: string;
    title: string;
    good: number;
    near: number;
    share: number;
    weight: number;
    newWeek: number;
    newWeekBefore: number;
    bySource: Record<string, { good: number; near: number }>;
  }[];
  places: {
    columns: string[];
    /** Every online posting by its scenario, down the funnel. */
    scenarios: (ScenarioInfo & { reach: number; passed: number; assessed: number; apply: number; yes: number })[];
    rows: { slug: string; title: string; counts: Record<string, number>; bySource: Record<string, Record<string, number>> }[];
    commuteMedian: Record<string, number | null>;
  };
  quality: (Quality & { failed: number; bySource: Record<string, Quality> }) | null;
};

export const dashboardQuery = (refresh: boolean) =>
  queryOptions({
    queryKey: ["jobsearch", "dashboard", refresh],
    queryFn: () => api<Dashboard>(`/api/jobsearch/dashboard${refresh ? "?refresh=true" : ""}`),
    staleTime: refresh ? 0 : 60_000,
  });

/** How far a posting is in the process (``lifeos.modules.jobsearch.decisions.stage_of``). */
export type MapStage = "application" | "yes" | "apply" | "maybe" | "prefiltered" | "no";

/** A reachable posting for the map; ``lat``/``lon`` are null for remote ones. */
export type MapPosting = {
  key: string;
  title: string;
  company: string;
  source: string;
  firstSeen: string | null;
  lat: number | null;
  lon: number | null;
  scenario: string | null;
  rank: number;
  minutes: number | null;
  fit: number;
  profile: string | null;
  stage: MapStage;
  passed: boolean;
};

export const mapQuery = (below: boolean) =>
  queryOptions({
    queryKey: ["jobsearch", "map", below],
    queryFn: () => api<{ items: MapPosting[] }>(`/api/jobsearch/map${below ? "?below=true" : ""}`),
    placeholderData: keepPreviousData,
  });

export type ApplicationStarted = { issue: number; url: string; folder: string };

export const startApplication = (posting: string) =>
  api<ApplicationStarted>("/api/applications", { method: "POST", json: { posting } });

export const postingQuery = (key: string) => {
  const [source, id] = key.split(":");
  return queryOptions({
    queryKey: ["jobsearch", "posting", key],
    queryFn: () => api<PostingDetail>(`/api/jobsearch/postings/${source}/${id}`),
  });
};
