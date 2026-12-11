import type { Salary } from "./api";

const UNIT: Record<string, string> = { YEAR: "year", MONTH: "month", HOUR: "hour" };

/** "from €54,000 / year" — devjobs.at publishes minimum salaries. */
export function formatSalary(salary: Salary | null): string {
  if (!salary) return "";
  const amount = new Intl.NumberFormat("en-GB", {
    style: "currency",
    currency: salary.currency || "EUR",
    maximumFractionDigits: 0,
  }).format(salary.amount);
  return `from ${amount} / ${UNIT[salary.unit] ?? salary.unit.toLowerCase()}`;
}

/** "today", "yesterday", "3 days ago", otherwise the date. */
export function ago(iso: string | null, now: Date = new Date()): string {
  if (!iso) return "";
  const then = new Date(iso);
  const day = (d: Date) => Date.UTC(d.getFullYear(), d.getMonth(), d.getDate());
  const days = Math.round((day(now) - day(then)) / 86_400_000);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  if (days < 7) return `${days} days ago`;
  return then.toLocaleDateString();
}

const EMPLOYMENT: Record<string, string> = {
  FULL_TIME: "full-time",
  PART_TIME: "part-time",
  CONTRACTOR: "freelance",
  INTERN: "internship",
  TEMPORARY: "temporary",
};

export function formatEmployment(types: string[]): string {
  return types.map((t) => EMPLOYMENT[t] ?? t.toLowerCase().replace(/_/g, " ")).join(", ");
}

export type Deadline = { text: string; tone: "neutral" | "warn" | "error" };

/** How long until a day (YYYY-MM-DD) by which something is due: "3 days left", "due today", "2 days overdue". */
export function deadline(day: string, now: Date = new Date()): Deadline | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(day);
  if (!match) return null;
  const due = Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  const days = Math.round((due - today) / 86_400_000);
  if (days < 0) return { text: `${-days} day${days === -1 ? "" : "s"} overdue`, tone: "error" };
  if (days === 0) return { text: "due today", tone: "error" };
  return { text: `${days} day${days === 1 ? "" : "s"} left`, tone: days <= 2 ? "warn" : "neutral" };
}
