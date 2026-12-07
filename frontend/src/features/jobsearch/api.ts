import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { client, type Schemas, unwrap } from "../../api/client";
import { api, qs } from "../../lib/api";

export type Salary = { amount: number; unit: string; currency: string };

export type ImportRun = Schemas["ImportRunOut"];
export type JobsearchStatus = Schemas["JobsearchStatusOut"];
/** A job board: how its postings are collected and how far along they are. */
export type SourceStatus = Schemas["SourceStatusOut"];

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
export type ScenarioInfo = Omit<Schemas["ScenarioReachOut"], "reach" | "passed">;
/** Profiles, homes, sources and the scenarios with the online postings each holds. */
export type FitOptions = Schemas["FitOptionsOut"];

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
export type Decision = Schemas["DecisionOut"];

/** At which stage of the pipeline a posting got stuck. */
export type Diagnosis = Schemas["DiagnosisOut"];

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

export type MatcherStatus = Schemas["MatcherStatusOut"];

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

/** ``source:id`` as the path parameters of a posting. */
const postingPath = (key: string) => {
  const [source = "", posting_id = ""] = key.split(":");
  return { source, posting_id };
};

export const jobsearchStatusQuery = queryOptions({
  queryKey: ["jobsearch", "status"],
  queryFn: () => unwrap(client.GET("/api/jobsearch/status")),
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
  queryFn: () => unwrap(client.GET("/api/jobsearch/fit/options")),
});

export const matcherQuery = queryOptions({
  queryKey: ["jobsearch", "matcher"],
  queryFn: () => unwrap(client.GET("/api/jobsearch/matcher")),
});

export const requestAssessment = (key: string) => {
  return unwrap(client.POST("/api/jobsearch/postings/{source}/{posting_id}/assess", { params: { path: postingPath(key) } }));
};

export const recommendationsQuery = queryOptions({
  queryKey: ["jobsearch", "recommendations"],
  queryFn: () => api<Recommendations>("/api/jobsearch/recommendations"),
});

export const decide = (key: string, decision: "yes" | "no" | null, reason = "") => {
  return unwrap(
    client.POST("/api/jobsearch/postings/{source}/{posting_id}/decision", {
      params: { path: postingPath(key) },
      body: { decision, reason },
    }),
  );
};

export const answerFinding = (id: string, status: "accepted" | "dismissed") =>
  unwrap(client.POST("/api/jobsearch/findings/{finding_id}", { params: { path: { finding_id: id } }, body: { status } }));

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

/** A reachable posting for the map; ``lat``/``lon`` are null for remote ones. */
export type MapPosting = Schemas["MapPostingOut"];
/** How far a posting is in the process (``lifeos.modules.jobsearch.decisions.stage_of``). */
export type MapStage = MapPosting["stage"];

export const mapQuery = (below: boolean) =>
  queryOptions({
    queryKey: ["jobsearch", "map", below],
    queryFn: () => unwrap(client.GET("/api/jobsearch/map", { params: { query: { below } } })),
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
