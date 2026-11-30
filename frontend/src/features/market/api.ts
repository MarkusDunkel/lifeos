import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { api, qs } from "../../lib/api";

export type SourceCounts = {
  active: number;
  fetched: number;
  pending: number;
  failed: number;
  gone: number;
  promoted: number;
  rejected: number;
  total: number;
};

export type MarketRun = { source: string; kind: string; at: string } & Record<string, unknown>;

export type MarketStatus = {
  sources: { name: string; label: string; installed: boolean; counts: Partial<SourceCounts> }[];
  promoteFit: number;
  runs: MarketRun[];
};

export type Decision = "auto" | "manual" | "rejected" | null;

export type MarketRow = {
  key: string;
  source: string;
  sourceLabel: string;
  id: string;
  title: string;
  company: string;
  cities: string[];
  region: string | null;
  datePosted: string | null;
  firstSeen: string | null;
  salaryYear: number | null;
  jobLevel: string | null;
  homeOffice: boolean | null;
  agency: boolean | null;
  skills: string[];
  fit: number | null;
  profile: string | null;
  reach: boolean | null;
  decision: Decision;
  inJobs: boolean;
  duplicateOf: string | null;
};

export type MarketDetail = MarketRow & {
  posting: { url: string; description: string };
  facts: Record<string, unknown>;
};

type Count = [string, number];
type Share = { yes: number; known: number; share: number | null };

export type MarketStats = {
  postings: number;
  regions: Count[];
  levels: Count[];
  employment: Count[];
  homeOffice: Share;
  agency: Share;
  salary: {
    known: number;
    median: number | null;
    byLevel: { level: string; postings: number; median: number | null }[];
  };
  skills: Count[];
  companies: Count[];
  titles: Count[];
  fit: { promoteFit: number; relevant: number; byProfile: Count[]; unscored: number };
  jobs: { promoted: number; own: number; duplicates: number };
};

export type MarketFilter = {
  q: string;
  decision: "" | "none" | "promoted" | "rejected";
  relevant: boolean;
  sort: "new" | "fit";
};

export const MARKET_PAGE = 50;

export const marketStatusQuery = queryOptions({
  queryKey: ["market", "status"],
  queryFn: () => api<MarketStatus>("/api/market/status"),
});

export const marketStatsQuery = queryOptions({
  queryKey: ["market", "stats"],
  queryFn: () => api<MarketStats>("/api/market/stats"),
  staleTime: 60_000,
});

export const marketPostingsQuery = (filter: MarketFilter, promoteFit: number, offset: number) =>
  queryOptions({
    queryKey: ["market", "postings", filter, promoteFit, offset],
    queryFn: () => {
      const params: Record<string, string> = { offset: String(offset), limit: String(MARKET_PAGE) };
      if (filter.q.trim()) params.q = filter.q.trim();
      if (filter.decision) params.decision = filter.decision;
      if (filter.relevant) {
        params.minFit = String(promoteFit);
        params.reach = "true";
      }
      if (filter.sort !== "new") params.sort = filter.sort;
      return api<{ total: number; rows: MarketRow[] }>(`/api/market/postings?${qs(params)}`);
    },
    placeholderData: keepPreviousData,
  });

export const marketPostingQuery = (source: string, id: string) =>
  queryOptions({
    queryKey: ["market", "posting", source, id],
    queryFn: () => api<MarketDetail>(`/api/market/postings/${source}/${id}`),
  });

export const decide = (source: string, id: string, decision: "manual" | "rejected" | null) =>
  api<{ decision: Decision; added: number; gone: number }>(`/api/market/postings/${source}/${id}/decision`, {
    method: "POST",
    json: { decision },
  });
