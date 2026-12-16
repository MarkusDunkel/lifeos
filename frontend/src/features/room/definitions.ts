import { queryOptions } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { Fault, Status } from "./api";

/**
 * What the control room is made of, as the vault defines it: blocks, one contract between
 * two blocks, and the words used for both. The page shows these texts; it has none of its own.
 */

/** Where a definition lies. ``knowledge`` is set when the knowledge page can open it. */
export type DocRef = { path: string; store: "vault" | "code" | string; rev: string; knowledge?: string };

export type BlockKind = "source" | "process" | "dataset" | "actionable";

export type BlockDef = {
  id: string;
  label: string;
  kind: BlockKind;
  process: string;
  /** The process this block lies inside of; empty for a block of the chain. */
  parent: string;
  order: number;
  position: "" | "ring" | "centre";
  layout: "" | "ring";
  summary: string;
  inside: boolean;
  /** The settings of an agent (model, effort, limits). */
  settings: Record<string, unknown>;
  prompts: string[];
  body: string;
  doc: DocRef;
  /** Why the starter version applies instead of the file in the vault. */
  problems: string[];
  /** Where in the vault the agent of this block works; missing or empty when it declares none. */
  access?: AccessEntry[];
};

/** How an agent uses a place of the vault. */
export type AccessMode = "always" | "on_demand" | "write";

export type AccessChild = { name: string; kind: "file" | "folder"; knowledge: string | null };

export type AccessEntry = {
  mode: AccessMode;
  /** The path as the block file states it. */
  label: string;
  /** The path below the vault root. */
  path: string;
  /** A pattern stands for a folder decided per run. */
  kind: "file" | "folder" | "pattern";
  exists: boolean;
  /** The path the knowledge page opens, or null when it cannot be opened. */
  knowledge: string | null;
  /** For a folder: its first level, folders first. */
  children: AccessChild[];
  /** How many children were left out. */
  more: number;
  note: string;
};

export type FieldSpec = { key: string; label: string; required: boolean; reference: boolean };

export type CriterionDef = {
  id: string;
  check: string;
  side: "written" | "read";
  text: string;
  fix: string;
  repair: string;
  params: Record<string, unknown>;
};

export type ContractDef = {
  id: string;
  /** The short name shown at the chip (C1, A2). */
  code: string;
  label: string;
  process?: string;
  /** What one state is about: an application, or a day of the process. */
  subject?: "ticket" | "day";
  parent?: string;
  sender: string;
  receiver: string;
  senderLabel: string;
  receiverLabel: string;
  summary: string;
  trigger: string;
  deadlineMinutes: number | null;
  repair: string;
  repairLabel: string;
  fix: string;
  fields: FieldSpec[];
  criteria: CriterionDef[];
  body: string;
  doc: DocRef;
  problems: string[];
};

type Word = { label?: string; meaning?: string; does?: string };

export type Vocabulary = {
  statuses?: Record<string, Word>;
  faults?: Record<string, Word>;
  repairs?: Record<string, Word>;
  kinds?: Record<string, Word>;
  counters?: string;
  body: string;
  doc: DocRef;
};

export type Definitions = {
  dir: string;
  index: DocRef | null;
  vocabulary: Vocabulary;
  blocks: BlockDef[];
  contracts: ContractDef[];
  problems: string[];
};

/** The vault is read again when a file changed; the page asks once a minute. */
export const definitionsQuery = queryOptions({
  queryKey: ["room", "definitions"],
  queryFn: () => api<Definitions>("/api/room/definitions"),
  staleTime: 20_000,
  refetchInterval: 60_000,
});

export const contractDef = (defs: Definitions | undefined, id: string) => defs?.contracts.find((c) => c.id === id);
export const blockDef = (defs: Definitions | undefined, id: string) => defs?.blocks.find((b) => b.id === id);

/** The contracts a block reads (they arrive at it) and the ones it writes. */
export function contractsAt(defs: Definitions | undefined, block: string): { reads: ContractDef[]; writes: ContractDef[] } {
  const all = defs?.contracts ?? [];
  return { reads: all.filter((c) => c.receiver === block), writes: all.filter((c) => c.sender === block) };
}

/** The blocks inside a process, in their order. */
export function insideOf(defs: Definitions | undefined, parent: string): BlockDef[] {
  return (defs?.blocks ?? []).filter((b) => b.parent === parent).sort((a, b) => a.order - b.order);
}

export type AccessGroup = {
  mode: AccessMode;
  title: string;
  /** The short word on the badge. */
  badge: string;
  tone: "accent" | "neutral" | "warn";
  hint: string;
  entries: AccessEntry[];
};

const ACCESS_MODES: Omit<AccessGroup, "entries">[] = [
  { mode: "always", title: "Always reads", badge: "every run", tone: "accent", hint: "Before every run, given to the agent in full." },
  { mode: "on_demand", title: "Reads on demand", badge: "when it helps", tone: "neutral", hint: "The agent looks there itself when it helps." },
  { mode: "write", title: "Writes", badge: "changes", tone: "warn", hint: "The only places it changes." },
];

/** The vault access of a block in its three groups, in a fixed order; a group without entries is left out. */
export function accessGroups(access: AccessEntry[] | undefined | null): AccessGroup[] {
  const all = access ?? [];
  return ACCESS_MODES.map((group) => ({ ...group, entries: all.filter((e) => e.mode === group.mode) })).filter((g) => g.entries.length > 0);
}

/** What to say beside an entry that cannot be opened as it stands; "" when nothing is to say. */
export function accessHint(entry: Pick<AccessEntry, "kind" | "exists">): string {
  if (entry.kind === "pattern") return "decided per run";
  return entry.exists ? "" : "not there yet";
}

/** "… and 3 more" for the children a folder left out. */
export const accessMore = (more: number | undefined | null): string => (more && more > 0 ? `… and ${more} more` : "");

const KNOWLEDGE = "ready/knowledge/";

/** The path the knowledge page opens for a vault path, or null when it lies elsewhere. */
export function knowledgePath(path: string | undefined | null): string | null {
  if (!path) return null;
  const clean = path.replace(/\\/g, "/").replace(/^\/+/, "");
  return clean.startsWith(KNOWLEDGE) && clean.length > KNOWLEDGE.length ? clean.slice(KNOWLEDGE.length) : null;
}

/** Where a definition can be opened on the knowledge page; null for a starter version. */
export function docLink(doc: DocRef | undefined | null): string | null {
  if (!doc || doc.store !== "vault") return null;
  return doc.knowledge ?? knowledgePath(doc.path);
}

const said = (group: Record<string, Word> | undefined, key: string, what: keyof Word): string => group?.[key]?.[what] ?? "";

/** The vocabulary's word for a colour; the bare key while the vocabulary is not there yet. */
export const statusLabel = (vocabulary: Vocabulary | undefined, status: Status): string =>
  said(vocabulary?.statuses, status, "label") || status;
export const statusMeaning = (vocabulary: Vocabulary | undefined, status: Status): string =>
  said(vocabulary?.statuses, status, "meaning");
export const faultLabel = (vocabulary: Vocabulary | undefined, fault: Fault): string =>
  fault ? said(vocabulary?.faults, fault, "label") || fault : "";
export const faultMeaning = (vocabulary: Vocabulary | undefined, fault: Fault): string =>
  fault ? said(vocabulary?.faults, fault, "meaning") : "";
export const kindLabel = (vocabulary: Vocabulary | undefined, kind: string): string =>
  said(vocabulary?.kinds, kind, "label") || kind;
export const kindMeaning = (vocabulary: Vocabulary | undefined, kind: string): string => said(vocabulary?.kinds, kind, "meaning");
export const repairDoes = (vocabulary: Vocabulary | undefined, action: string): string => said(vocabulary?.repairs, action, "does");

/** "45 min" / "2 h" / "3 days" for a deadline given in minutes. */
export function deadlineSpan(minutes: number | null | undefined): string {
  if (!minutes) return "";
  if (minutes < 120) return `${minutes} min`;
  if (minutes < 48 * 60) return `${Math.round(minutes / 60)} h`;
  return `${Math.round(minutes / 1440)} days`;
}

/** A criterion of one stored version: the definition's text with what was found. */
export type CriterionState = {
  id: string;
  check: string;
  side: "written" | "read";
  text: string;
  status: "passed" | "failed" | "pending";
  value?: string | number | null;
  detail?: string;
  fault?: Fault;
  fix?: string;
  repair?: string;
};

/** The criteria in two groups: what the sender owes, and what the receiver confirms. */
export function bySide<T extends { side: "written" | "read" }>(criteria: T[]): { written: T[]; read: T[] } {
  return { written: criteria.filter((c) => c.side !== "read"), read: criteria.filter((c) => c.side === "read") };
}
