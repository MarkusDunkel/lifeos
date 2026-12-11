/** Referral letters of the employment service (AMS): postings the owner has to apply to. */
import { queryOptions } from "@tanstack/react-query";
import { api, ApiError } from "../../lib/api";
import type { Fit, Salary } from "./api";

export type ReferralState = "reading" | "assessing" | "ready" | "failed";

export type ReferralAssessment = {
  fit: number | null;
  bestProfile: string | null;
  summary: string;
  strengths: string[];
  gaps: string[];
  redFlags: string[];
  questions: string[];
  homeOffice: string;
  at: string | null;
};

export type Referral = {
  id: string;
  state: ReferralState;
  error: string;
  uploaded: string;
  order: string;
  received: string; // the day of the letter
  reportBy: string; // the day the office wants to hear back by
  office: string;
  advisor: string;
  reported: string; // the day the owner reported back, or ""
  pdfUrl: string | null;
  posting: { title: string; company: string; place: string; salary: Salary | null; employment: string[]; url: string } | null;
  description: string; // the posting, Markdown
  apply: { url?: string; how?: string };
  fit: Fit | null;
  assessment: ReferralAssessment | null;
  application: { issue: number; url: string; folder: string; status: "draft" | "sent" } | null;
};

export type Referrals = {
  items: Referral[];
  open: number; // referrals without an application
  configured: boolean; // the applications board is set up
  missing: string[];
  reader: boolean; // the agent file of the reader exists
};

const URL = "/api/ams/referrals";

export const referralsQuery = queryOptions({
  queryKey: ["ams", "referrals"],
  queryFn: () => api<Referrals>(URL),
  // while the worker reads or assesses, look again every few seconds
  refetchInterval: (query) =>
    query.state.data?.items.some((i) => i.state === "reading" || i.state === "assessing") ? 5000 : false,
});

/** Upload a referral letter: the body is the PDF itself. */
export async function uploadReferral(file: File): Promise<Referral> {
  const res = await fetch(URL, {
    method: "PUT",
    body: file,
    headers: { "Content-Type": "application/pdf" },
    credentials: "same-origin",
  });
  const data: unknown = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, data);
  return data as Referral;
}

export type ReferralStarted = { issue: number; url: string; folder: string; active: boolean };

export const applyToReferral = (id: string) => api<ReferralStarted>(`${URL}/${id}/apply`, { method: "POST" });

export const setReported = (id: string, reported: boolean) =>
  api<Referral>(`${URL}/${id}/reported`, { method: "PUT", json: { reported } });

export const retryReferral = (id: string) => api<Referral>(`${URL}/${id}/retry`, { method: "POST" });

export const deleteReferral = (id: string) => api<unknown>(`${URL}/${id}`, { method: "DELETE" });
