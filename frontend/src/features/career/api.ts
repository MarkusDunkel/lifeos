import { queryOptions } from "@tanstack/react-query";
import { api } from "../../lib/api";

export type Bucket = "now" | "soon" | "later" | "covered";

export type CareerProfile = {
  slug: string;
  title: string;
  status: "active" | "paused" | "draft" | "dropped";
  weight: number;
  share: number;
  skills: number;
  problems: string[];
};

export type CurriculumItem = {
  key: string;
  name: string;
  importance: number;
  level: number | null;
  priority: number;
  bucket: Bucket;
  sources: { slug: string; title: string; share: "core" | "secondary" | "edge" }[];
};

export type CareerOverview = {
  profilesDir: string;
  overviewFile: string;
  overviewExists: boolean;
  profiles: CareerProfile[];
  items: CurriculumItem[];
  warnings: string[];
};

export const careerQuery = queryOptions({
  queryKey: ["career", "overview"],
  queryFn: () => api<CareerOverview>("/api/career/overview"),
});

export const refreshCurriculum = () =>
  api<{ written: boolean }>("/api/career/curriculum/refresh", { method: "POST" });

export type TierName = "yes" | "ai" | "market";
export type FindingStatus = "open" | "accepted" | "sent" | "dismissed";
export type SkillVerdict = "missing" | "underrated" | "overrated" | "unused" | "confirmed" | "quiet" | "none";

/** One skill of a profile set against what the postings ask for. */
export type RealitySkill = {
  key: string;
  name: string;
  share: "core" | "secondary" | "edge" | null;
  tiers: Record<TierName, { count: number; must: number; demand: number }>;
  verdict: SkillVerdict;
  proposed: "core" | "secondary" | "edge" | null;
  finding: string | null;
  status: FindingStatus;
  postings: string[];
};

export type RealityProfile = {
  slug: string;
  title: string;
  path: string;
  evidence: Record<TierName, number>;
  basis: "yes" | "ai";
  hint: boolean;
  coverage: number | null;
  coverageHistory: { day: string; value: number }[];
  skills: RealitySkill[];
  open: number;
  accepted: number;
};

export type Reality = {
  minPostings: number;
  profiles: RealityProfile[];
  weights: {
    slug: string;
    title: string;
    weight: number;
    yes: number;
    yesShare: number | null;
    ai: number;
    aiShare: number | null;
  }[];
  outside: { key: string; title: string | null; profile: string | null; fit: number }[];
  waiting: number;
  titles: Record<string, string>;
  skillNamesFile: string;
};

export const realityQuery = queryOptions({
  queryKey: ["career", "reality"],
  queryFn: () => api<Reality>("/api/career/reality"),
});

export const setFinding = (id: string, status: "open" | "accepted" | "dismissed") =>
  api<{ id: string; status: string }>("/api/career/findings", { method: "POST", json: { id, status } });

export const sendFindings = (slug: string) =>
  api<{ sent: number; ticket: string | null; url: string | null }>(`/api/career/profiles/${slug}/send`, { method: "POST" });
