import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { client, type Schemas, unwrap } from "../../api/client";
import { api } from "../../lib/api";

export type Salary = Schemas["SalaryOut"];

export type ImportRun = Schemas["ImportRunOut"];
export type JobsearchStatus = Schemas["JobsearchStatusOut"];
/** A job board: how its postings are collected and how far along they are. */
export type SourceStatus = Schemas["SourceStatusOut"];

/** A home in reach of a posting; ``minutes`` by car, one way (null = not fetched yet). */
export type Near = Schemas["NearOut"];
export type ProfileFit = Schemas["ProfileFitOut"];
/** The prefilter's result: best profile, the living scenario that counts and its rank. */
export type Fit = Schemas["FitOut"];
export type Commute = Schemas["CommuteOut"];

/** A living scenario: where it holds, what to negotiate, and how the owner ranks it. */
export type ScenarioInfo = Omit<Schemas["ScenarioReachOut"], "reach" | "passed">;
/** Profiles, homes, sources and the scenarios with the online postings each holds. */
export type FitOptions = Schemas["FitOptionsOut"];

export type Recommendation = "apply" | "maybe" | "no";

export type AssessmentSummary = Schemas["AssessmentSummaryOut"];

export type Requirement = Schemas["RequirementOut"];

/** The owner's answer to a posting. */
export type Decision = Schemas["DecisionOut"];

/** At which stage of the pipeline a posting got stuck. */
export type Diagnosis = Schemas["DiagnosisOut"];

export type TraceEntry = Schemas["TraceOut"];

export type AssessmentDetail = Schemas["AssessmentDetailOut"];

export type MatcherStatus = Schemas["MatcherStatusOut"];

/** A posting as every list shows it. */
export type PostingRef = Schemas["PostingRefOut"];
/** A row of the catalogue. */
export type PostingRow = Schemas["PostingRowOut"];
export type PostingDetail = Schemas["PostingDetailOut"];
/** A posting as the recommendations show it: with what the AI said about it. */
export type Card = Schemas["CardOut"];
export type WishFinding = Schemas["WishFindingOut"];
export type Recommendations = Schemas["RecommendationsOut"];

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
    queryFn: () =>
      unwrap(
        client.GET("/api/jobsearch/postings", {
          params: {
            query: {
              offset,
              limit: PAGE_SIZE,
              q: filter.q.trim() || undefined,
              source: filter.source || undefined,
              verdict: filter.verdict || undefined,
              duplicates: filter.duplicates || undefined,
              gone: filter.gone || undefined,
              applied: filter.applied || undefined,
              days: filter.days || undefined,
              sort: filter.sort === "new" ? undefined : filter.sort,
              profile: filter.profile || undefined,
              scenario: filter.scenario || undefined,
              reach: filter.reach || undefined,
              passed: filter.passed || undefined,
              recommended: filter.recommended || undefined,
            },
          },
        }),
      ),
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
  queryFn: () => unwrap(client.GET("/api/jobsearch/recommendations")),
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

export const startApplication = (posting: string) =>
  unwrap(client.POST("/api/applications", { body: { posting } }));

export const postingQuery = (key: string) =>
  queryOptions({
    queryKey: ["jobsearch", "posting", key],
    queryFn: () =>
      unwrap(client.GET("/api/jobsearch/postings/{source}/{posting_id}", { params: { path: postingPath(key) } })),
  });
