import type { Fault, Status } from "./api";

/** One look per status, everywhere in the room. */
export const STATUS_STYLE: Record<Status, { dot: string; box: string; text: string; stroke: string; label: string }> = {
  green: {
    dot: "bg-emerald-500",
    box: "border-emerald-300 bg-emerald-50 dark:border-emerald-800 dark:bg-emerald-950/40",
    text: "text-emerald-700 dark:text-emerald-300",
    stroke: "#10b981",
    label: "Fulfilled",
  },
  running: {
    dot: "bg-sky-500 animate-pulse",
    box: "border-sky-300 bg-sky-50 dark:border-sky-800 dark:bg-sky-950/40",
    text: "text-sky-700 dark:text-sky-300",
    stroke: "#0ea5e9",
    label: "Under way",
  },
  grey: {
    dot: "bg-slate-300 dark:bg-slate-600",
    box: "border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-900/40",
    text: "text-slate-500 dark:text-slate-400",
    stroke: "#94a3b8",
    label: "Not yet",
  },
  red: {
    dot: "bg-red-500",
    box: "border-red-300 bg-red-50 dark:border-red-800 dark:bg-red-950/40",
    text: "text-red-700 dark:text-red-300",
    stroke: "#ef4444",
    label: "Broken",
  },
};

/** Red first: the order of the counters at a contract. */
export const STATUS_ORDER: Status[] = ["red", "running", "green", "grey"];

export const FAULT_LABEL: Record<Exclude<Fault, "">, { title: string; meaning: string }> = {
  technical: { title: "Technical fault", meaning: "Something broke while it was written (an error, a limit, a timeout)." },
  quality: { title: "Check failed", meaning: "It was written, but a check on its content did not pass." },
  missing: { title: "Did not arrive", meaning: "Nothing was handed over before the deadline." },
};

/** The counters of a contract as shown at its chip, red first, empty ones left out. */
export function counters(counts: Partial<Record<Status, number>>): { status: Status; count: number }[] {
  return STATUS_ORDER.map((status) => ({ status, count: counts[status] ?? 0 })).filter((c) => c.count > 0);
}

/** "in 12 min" / "8 min late" for a deadline, seen from ``now``. */
export function deadlineText(deadline: string | null, now = Date.now()): string {
  if (!deadline) return "";
  const minutes = Math.round((Date.parse(deadline) - now) / 60_000);
  if (minutes >= 0) return minutes < 1 ? "due now" : `due in ${span(minutes)}`;
  return `${span(-minutes)} late`;
}

function span(minutes: number): string {
  if (minutes < 90) return `${minutes} min`;
  if (minutes < 36 * 60) return `${Math.round(minutes / 60)} h`;
  return `${Math.round(minutes / 1440)} days`;
}

/** A reference field: a document somewhere, with the state of it that is meant. */
export type Reference = { path: string; store?: string; rev?: string };

export function isReference(value: unknown): value is Reference {
  return typeof value === "object" && value !== null && typeof (value as { path?: unknown }).path === "string";
}
