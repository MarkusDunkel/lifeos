// The two candidates of an application: what each pair wrote, the owner's marks and choice.
import { queryOptions } from "@tanstack/react-query";
import { api, qs } from "../../lib/api";

export type Stage = "draft" | "final"; // the writer's draft, the editor's version
export type CandidateDocument = "letter" | "cv";
export type Margin = "clear" | "close";
export type Outcome = "invited" | "rejected" | "no_answer";

export type Candidate = {
  key: string;
  draft: boolean; // the stage can be shown
  final: boolean;
  sheet: string | null; // the project sheet the pair sends along: a slug, "none", or no decision
  rating: { score: number; note: string } | null; // the owner's mark for the writer's draft
  edited: boolean; // the owner worked on it before he switched away
  // told only after the choice: who wrote it and what its editor thought of the draft
  pair?: string | null;
  version?: number | null;
  label?: string | null;
  invite?: number | null;
  kept?: number | null; // the share of the writer's letter that is still in the final one
  summary?: string | null;
};

export type CandidateState = {
  folder: string;
  candidates: Candidate[];
  compare: boolean; // two candidates can be shown side by side
  rated: boolean; // every draft has its mark: the final versions may be opened
  chosen: string | null;
  margin: Margin | null;
  reason: string;
  counts: boolean; // the choice is a vote in the comparison of the pairs
  sent: boolean;
  assigned: boolean;
  outcome: { outcome: Outcome | null; at: string | null; sent: string | null; assumed: boolean };
};

/** An application's folder: ordinary or assigned, in work, sent or archived. */
export const isApplicationFolder = (path: string) =>
  /^ready\/knowledge\/Career\/Applications\/(AMS\/)?(Drafts|Sent|Archive)\/[^/]+$/.test(path);

const url = (path: string, folder: string) => `/api/applications/${path}?${qs({ folder })}`;

export const candidatesQuery = (folder: string) =>
  queryOptions({
    queryKey: ["reviews", "candidates", folder],
    queryFn: () => api<CandidateState>(url("candidates", folder)),
    retry: false,
  });

export const candidateViewUrl = (folder: string, candidate: string, stage: Stage, document: CandidateDocument) =>
  `/api/applications/candidates/view?${qs({ folder, candidate, stage, document })}`;

export const rateDraft = (folder: string, candidate: string, score: number, note: string) =>
  api<CandidateState>(url("candidates/rating", folder), { method: "PUT", json: { candidate, score, note } });

export const chooseCandidate = (folder: string, candidate: string, margin: Margin, reason: string) =>
  api<CandidateState>(url("candidates/choice", folder), { method: "PUT", json: { candidate, margin, reason } });

export const setOutcome = (folder: string, outcome: Outcome | null) =>
  api<CandidateState>(url("outcome", folder), { method: "PUT", json: { outcome } });

/** Where the page opens: side by side until a candidate is chosen, then its text. */
export function startMode(state: CandidateState | undefined): "compare" | "edit" {
  return state?.compare && !state.chosen ? "compare" : "edit";
}

/** Which stage the comparison opens with: the drafts until each has its mark. */
export function startStage(state: CandidateState): Stage {
  return state.rated ? "final" : "draft";
}

export const OUTCOME_LABELS: Record<Outcome, string> = {
  invited: "Invited",
  rejected: "Rejected",
  no_answer: "No answer",
};

/** What the page says about how the application ended. */
export function outcomeText(outcome: CandidateState["outcome"]): string {
  if (!outcome.outcome) return "open";
  const label = OUTCOME_LABELS[outcome.outcome];
  return outcome.assumed ? `${label} (six weeks of silence)` : label;
}
