import { queryOptions } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { BlockKind, ContractDef, CriterionState, DocRef } from "./definitions";

/** How a contract stands. ``running``: handed over, its deadline has not passed yet. */
export type Status = "grey" | "running" | "green" | "red";
/** Why a contract is red: something broke, a check failed, or nothing came in time. */
export type Fault = "" | "technical" | "quality" | "missing";

export type PipelineNode = {
  id: string;
  label: string;
  kind: BlockKind;
  status: Status;
  /** The block has an inside made of blocks and contracts. */
  inside?: boolean;
  enabled?: boolean;
  /** At an actionable: how many applications (or suggestions) wait for the owner here. */
  waiting?: number | null;
  /** The block belongs to the next row: the chain hands over to it. */
  elsewhere?: boolean;
};

/** One chain of the page: the job search, the applications. */
export type PipelineRow = {
  process: string;
  label: string;
  nodes: PipelineNode[];
  links: { from: string; to: string; contracts: string[] }[];
};

export type PipelineContract = {
  id: string;
  /** The short name shown at the chip (C1). */
  code: string;
  label: string;
  sender: string;
  receiver: string;
  deadlineMinutes: number | null;
  status: Status;
  counts: Partial<Record<Status, number>>;
  /** What one state is about: an application, or a day of the process (the job search). */
  subject: "ticket" | "day";
  /** A contract about days: the newest day checked, and what it found in a few words. */
  day?: string | null;
  note?: string;
};

export type Pipeline = {
  process: string;
  checkedAt: string;
  circleEnabled: boolean;
  applications: number;
  nodes: PipelineNode[];
  links: { from: string; to: string; contracts: string[] }[];
  /** Every chain, in the order of the page. */
  rows: PipelineRow[];
  contracts: PipelineContract[];
  /** The fixed entry points for a repair: action → what it does. */
  repairs: Record<string, string>;
};

export type Subject = {
  ticket: number;
  company: string;
  position: string;
  url: string;
  folder: string;
  boardStatus: string;
  closed: string | null;
  /** Set when the state is about a day of a process, not an application. */
  day?: string | null;
};

export type ListRow = Subject & {
  status: Status;
  reason: string;
  note: string;
  deadline: string | null;
  run: number | null;
};

export type Check = { status: Status; reason: string };

export type ContractState = {
  contract: string;
  ticket: number;
  status: Status;
  reason: string;
  fault: Fault;
  repair: string;
  repairLabel: string;
  written: Check;
  read: Check;
  fields: Record<string, unknown>;
  missing: string[];
  /** Every criterion of the contract with what was found in this version. */
  criteria: CriterionState[];
  /** False for a version from before criteria were stored: they were worked out just now. */
  criteriaStored: boolean;
  /** The definition file that applied when this version was written. */
  definition: DocRef | null;
  deadline: string | null;
  note: string;
  error: string;
  run: number | null;
  step: number | null;
  at: string;
};

export type Repair = {
  id: number;
  at: string;
  action: string;
  label: string;
  run: number | null;
  agent: string;
  by: string;
  state: "pending" | "done" | "failed";
  result: string;
  done: string | null;
};

export type Transition = { at: string; status: Status; reason: string; note: string; run: number | null; step: number | null };

export type ContractView = {
  subject: Subject;
  type: ContractDef;
  state: ContractState;
  history: Transition[];
  repairs: Repair[];
};

/** Look again soon while something is under way, calmly otherwise. */
const pace = (busy: boolean) => (busy ? 5_000 : 30_000);

export const pipelineQuery = queryOptions({
  queryKey: ["room", "pipeline"],
  queryFn: () => api<Pipeline>("/api/room/pipeline"),
  refetchInterval: (query) => pace(Boolean(query.state.data?.contracts.some((c) => c.counts.running))),
});

export const listingQuery = (contract: string) =>
  queryOptions({
    queryKey: ["room", "contracts", contract],
    queryFn: () => api<{ contract: string; items: ListRow[] }>(`/api/room/contracts/${contract}`),
    refetchInterval: 30_000,
  });

export const contractQuery = (contract: string, ticket: number, run?: number, step?: number) =>
  queryOptions({
    queryKey: ["room", "contract", contract, ticket, run ?? null, step ?? null],
    queryFn: () => {
      const params = new URLSearchParams();
      if (run !== undefined) params.set("run", String(run));
      if (step !== undefined) params.set("step", String(step));
      const query = params.toString();
      return api<ContractView>(`/api/room/contracts/${contract}/${ticket}${query ? `?${query}` : ""}`);
    },
    refetchInterval: (query) => pace(query.state.data?.state.status === "running"),
  });

export const requestRepair = (body: { action: string; ticket: number; run?: number; agent?: string }) =>
  api<Repair>("/api/room/repair", { method: "POST", json: body });

// -- the application circle ----------------------------------------------------------------------

/** Agents of the ring: research, writer, editor; strategy, CV and letter were the earlier circle. */
export type AgentId = "research" | "writer" | "editor" | "strategy" | "cv" | "letter";
/** Who sits in the middle: the reader (since 2026-12-08) and the manager. */
export type CenterId = "reader" | "manager";
export type StepAgent = AgentId | CenterId;

export type RunSummary = {
  number: number;
  ticket: number;
  company: string;
  position: string;
  started: string;
  ended: string | null;
  outcome: "running" | "passed" | "red" | "error" | "blocked" | "superseded";
  stopReason: string;
  costEur: number;
  rounds: number | null;
  /** Would the reader invite? (In the earlier circle: the manager's guess.) */
  interview: number | null;
  /** As good as the sent applications? (Of 5; not in the earlier circle.) */
  quality?: number | null;
  scores: Partial<Record<AgentId, number>>;
  sent: boolean;
  comments: number;
};

export type Step = {
  step: number;
  agent: StepAgent;
  round: number | null;
  rework: boolean;
  started: string;
  ended: string | null;
  status: Status;
  problems: string[];
  retries: number;
  decision?: string;
};

export type Round = {
  round: number;
  step: number;
  scores: Partial<Record<AgentId, number>>;
  interview: number | null;
  quality?: number | null;
  defensible: boolean | null;
  summary: string;
  start: AgentId | null;
};

export type RunView = {
  run: RunSummary;
  subject: Subject;
  step: number;
  lastStep: number;
  live: boolean;
  steps: Step[];
  /** The agents of this run clockwise, and who sits in the middle. */
  ring: AgentId[];
  center: CenterId[];
  /** The contracts inside the circle by their id, and the two of the chain around it (C2, C3). */
  contracts: Partial<Record<string, ContractState>>;
  working: Step | null;
  tokens: number;
  decisions: { step: number; at: string; decision: string; start?: AgentId; keep?: AgentId[] }[];
  events: { seq: number; at: string; step: number | null; agent: string; kind: string; detail: Record<string, unknown> }[];
  rounds: Round[];
  repairs: Repair[];
};

export const runsQuery = (ticket?: number) =>
  queryOptions({
    queryKey: ["room", "runs", ticket ?? null],
    queryFn: () => api<{ items: RunSummary[] }>(`/api/room/runs${ticket ? `?ticket=${ticket}` : ""}`),
    refetchInterval: (query) => pace(Boolean(query.state.data?.items.some((r) => r.ended === null))),
  });

/** A run as it is now, or frozen after ``step``. Live runs are asked again every 3 seconds. */
export const runQuery = (number: number, step?: number) =>
  queryOptions({
    queryKey: ["room", "run", number, step ?? null],
    queryFn: () => api<RunView>(`/api/room/runs/${number}${step !== undefined ? `?step=${step}` : ""}`),
    refetchInterval: (query) => (step === undefined && query.state.data?.live ? 3_000 : false),
    retry: false,
  });
