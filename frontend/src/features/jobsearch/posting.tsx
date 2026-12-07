/** What every view of a posting shares: its badges, its details and the owner's decision. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, Check, Copy, Globe, MapPin, Send, Target, ThumbsUp, Undo2, X } from "lucide-react";
import { useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Badge, Button, Drawer, Input, QueryState } from "../../components/ui";
import {
  type AssessmentDetail,
  type AssessmentSummary,
  type Decision,
  decide,
  type Diagnosis,
  type Fit,
  type PostingRow,
  postingQuery,
  type Recommendation,
  requestAssessment,
  startApplication,
} from "./api";
import { ago } from "./format";

const pill = "rounded px-1.5 py-0.5 text-xs";

export const VERDICT = {
  apply: { label: "apply", style: "bg-emerald-600 text-white dark:bg-emerald-700" },
  maybe: { label: "maybe", style: "bg-amber-400 text-amber-950 dark:bg-amber-600 dark:text-white" },
  no: { label: "no", style: "bg-slate-300 text-slate-700 dark:bg-slate-700 dark:text-slate-200" },
} as const;

/** Where the pipeline lost a posting the owner picked by hand, in plain words. */
export const STAGE: Record<string, string> = {
  collect: "never fetched",
  duplicate: "a duplicate",
  reach: "out of reach",
  prefilter: "prefilter fit too low",
  quota: "not among the best of its source",
  prescreen: "low in the prescreen",
  assessment: "the AI did not recommend it",
  none: "the AI recommended it",
  unknown: "unknown",
};

/** The job board a posting came from: the label stays on it everywhere. */
export function SourceBadge({ row }: { row: { source?: string | null; sourceLabel?: string } }) {
  return <Badge title="The job board this posting came from">{row.sourceLabel ?? row.source ?? "?"}</Badge>;
}

export function VerdictBadge({ a }: { a: AssessmentSummary }) {
  if (!a.recommendation) return <span className={`${pill} bg-red-100 text-red-700`}>AI failed</span>;
  const v = VERDICT[a.recommendation];
  return (
    <span className={`${pill} inline-flex items-center gap-1 font-medium ${v.style}`} title={a.summary}>
      <Bot className="size-3" /> {v.label}
      {a.fit !== null && ` · ${a.fit}`}
      {a.kind === "sample" && " · sample"}
      {a.stale && " · outdated"}
    </span>
  );
}

function fitStyle(fit: number): string {
  if (fit >= 70) return "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300";
  if (fit >= 50) return "bg-teal-50 text-teal-700 dark:bg-teal-950/60 dark:text-teal-300";
  if (fit >= 35) return "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300";
  return "bg-slate-50 text-slate-400 dark:bg-slate-900 dark:text-slate-500";
}

function minutes(m: number | null | undefined): string | null {
  if (m === null || m === undefined) return null;
  return m >= 60 ? `${Math.floor(m / 60)} h ${Math.round(m % 60)} min` : `${Math.round(m)} min`;
}

/** The minutes by car from the homes in reach, e.g. "Home A 48 min". */
function driveText(fit: Fit): string {
  return fit.homes
    .filter((n) => n.minutes !== null && n.minutes < 9000)
    .map((n) => `${n.label} ${n.estimated ? "~" : ""}${minutes(n.minutes)}`)
    .join(" · ");
}

export function FitBadges({ fit }: { fit: Fit; commute?: unknown }) {
  const drive = driveText(fit);
  const estimated = fit.homes.some((n) => n.minutes === fit.minutes && n.estimated);
  const negotiate =
    fit.homeoffice_days > 0 ? `to negotiate: ≥ ${fit.homeoffice_days} home office day${fit.homeoffice_days === 1 ? "" : "s"} a week` : "";
  return (
    <>
      {fit.profile_title && (
        <span className={`${pill} inline-flex items-center gap-1 ${fitStyle(fit.fit)}`} title={`Prefilter fit to ${fit.profile_title}`}>
          <Target className="size-3" /> {fit.fit} · {fit.profile_title}
        </span>
      )}
      {fit.scenario && (
        <span
          className={`${pill} inline-flex items-center gap-1 ${
            fit.penalty >= 1
              ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
              : "bg-amber-50 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300"
          }`}
          title={[`Living scenario, ranked ${fit.penalty}`, negotiate, drive && `by car: ${drive}`].filter(Boolean).join(" · ")}
        >
          <MapPin className="size-3" /> {fit.scenario_label}
          {fit.minutes !== null && fit.minutes !== undefined && ` · ${estimated ? "~" : ""}${minutes(fit.minutes)}`}
        </span>
      )}
      {!fit.scenario && fit.pending && (
        <span className={`${pill} text-slate-400`} title="The driving times are being fetched; the scenario follows">
          driving time pending
        </span>
      )}
      {fit.remote && (
        <span className={`${pill} inline-flex items-center gap-1 bg-accent-50 text-accent-700 dark:bg-accent-950/60 dark:text-accent-300`}>
          <Globe className="size-3" /> remote
        </span>
      )}
      {!fit.scenario && !fit.pending && !fit.reach && (
        <span className={`${pill} text-slate-400`} title="None of your living scenarios holds here">
          out of reach{drive ? ` · ${drive}` : fit.nearest ? ` · ${Math.round(fit.nearest.km)} km from ${fit.nearest.label}` : ""}
        </span>
      )}
    </>
  );
}

export function DecisionBadge({ d }: { d: Decision }) {
  if (d.decision === "yes") {
    return (
      <Badge tone="ok" icon={Check} title={d.reason || undefined}>
        {d.origin === "missed" ? "picked by you" : "your yes"}
      </Badge>
    );
  }
  return (
    <Badge icon={X} title={d.reason || undefined}>
      your no
    </Badge>
  );
}

export function Badges({ row }: { row: PostingRow }) {
  return (
    <>
      <SourceBadge row={row} />
      {row.assessment && <VerdictBadge a={row.assessment} />}
      {row.decision && <DecisionBadge d={row.decision} />}
      {row.fit && <FitBadges fit={row.fit} commute={row.commute} />}
      {row.goneAt && <span className={`${pill} bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300`}>offline</span>}
      {row.duplicateOf && (
        <span className={`${pill} inline-flex items-center gap-1 bg-violet-100 text-violet-700 dark:bg-violet-950 dark:text-violet-300`}>
          <Copy className="size-3" /> duplicate
        </span>
      )}
      {!row.duplicateOf && (row.duplicateCount ?? 0) > 0 && (
        <span className={`${pill} bg-violet-100 text-violet-700 dark:bg-violet-950 dark:text-violet-300`}>
          +{row.duplicateCount} duplicate{row.duplicateCount === 1 ? "" : "s"}
        </span>
      )}
      {row.repostOf && <span className={`${pill} bg-accent-100 text-accent-700 dark:bg-accent-950 dark:text-accent-300`}>republished</span>}
      {row.application && (
        <a
          href={row.application}
          target="_blank"
          rel="noopener noreferrer"
          className={`${pill} bg-emerald-100 text-emerald-700 hover:underline dark:bg-emerald-950 dark:text-emerald-300`}
        >
          in application
        </a>
      )}
    </>
  );
}

function refresh(queryClient: ReturnType<typeof useQueryClient>) {
  return Promise.all([
    queryClient.invalidateQueries({ queryKey: ["jobsearch"] }),
    queryClient.invalidateQueries({ queryKey: ["career", "reality"] }),
  ]);
}

/**
 * The owner's answer. On a recommendation: yes (it stays on the watch list) or no, with a
 * reason. On any other posting: "this would have fitted", which also asks the AI.
 */
export function DecisionBar({
  postingKey,
  recommendation,
  decision,
  diagnosis,
}: {
  postingKey: string;
  recommendation?: Recommendation | null;
  decision?: Decision | null;
  diagnosis?: Diagnosis | null;
}) {
  const queryClient = useQueryClient();
  const [pending, setPending] = useState<"yes" | "no" | null>(null);
  const [reason, setReason] = useState("");
  const save = useMutation({
    mutationFn: (v: { answer: "yes" | "no" | null; reason: string }) => decide(postingKey, v.answer, v.reason),
    onSuccess: () => {
      setPending(null);
      setReason("");
    },
    onSettled: () => refresh(queryClient),
  });
  const recommended = recommendation === "apply" || decision?.origin === "recommended";
  if (decision?.decision && !pending) {
    const lost = decision.diagnosis ?? diagnosis;
    return (
      <div className="space-y-1 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <DecisionBadge d={decision} />
          <span className="text-slate-600 dark:text-slate-300">
            {decision.reason || <span className="text-slate-400">no reason given</span>}
          </span>
          <span className="text-xs text-slate-400">{ago(decision.at)}</span>
          <Button size="sm" variant="ghost" icon={Undo2} loading={save.isPending} onClick={() => save.mutate({ answer: null, reason: "" })}>
            Withdraw
          </Button>
        </div>
        {decision.origin === "missed" && lost && lost.stage !== "none" && (
          <p className="text-xs text-slate-500">
            Why it was not recommended: <span className="font-medium">{STAGE[lost.stage] ?? lost.stage}</span> – {lost.detail}
          </p>
        )}
      </div>
    );
  }
  if (pending) {
    const submit = () => save.mutate({ answer: pending, reason });
    return (
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <Input
          autoFocus
          className="min-w-64 flex-1"
          placeholder={pending === "yes" ? "Because … (what speaks for it)" : "Because … (what speaks against it)"}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
        <Button type="submit" variant="primary" size="sm" loading={save.isPending}>
          {pending === "yes" ? (recommended ? "Yes, I want to apply" : "Would have fitted") : "No"}
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setPending(null)}>
          Cancel
        </Button>
        {save.error && <span className="text-xs text-red-600">{save.error.message}</span>}
      </form>
    );
  }
  if (recommended) {
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" size="sm" icon={Check} onClick={() => setPending("yes")}>
          Yes
        </Button>
        <Button size="sm" icon={X} onClick={() => setPending("no")}>
          No
        </Button>
        <span className="text-xs text-slate-500">Yes keeps it on your watch list; say why either way – the AI learns from it.</span>
      </div>
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" icon={ThumbsUp} onClick={() => setPending("yes")}>
        Would have fitted
      </Button>
      {diagnosis && diagnosis.stage !== "none" && (
        <span className="text-xs text-slate-500">
          Not recommended: {STAGE[diagnosis.stage] ?? diagnosis.stage} – {diagnosis.detail}
        </span>
      )}
    </div>
  );
}

function AssessmentPanel({ postingKey, a, queued }: { postingKey: string; a?: AssessmentDetail | null; queued?: boolean }) {
  const queryClient = useQueryClient();
  const ask = useMutation({
    mutationFn: () => requestAssessment(postingKey),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["jobsearch"] }),
  });
  const waiting = queued || ask.isSuccess;
  const button = (
    <Button size="sm" icon={Bot} disabled={ask.isPending || waiting} onClick={() => ask.mutate()}>
      {waiting ? "Queued – the AI assesses it within minutes" : a ? "Assess again" : "Assess with AI"}
    </Button>
  );
  const d = a?.detail;
  if (!a || !d) {
    return (
      <div className="flex flex-wrap items-center gap-3">
        {button}
        {a?.error && <span className="text-xs text-red-600">Last attempt failed: {a.error}</span>}
        {ask.error && <span className="text-xs text-red-600">{ask.error.message}</span>}
      </div>
    );
  }
  const list = (title: string, items: string[]) =>
    items.length > 0 && (
      <div>
        <div className="font-medium">{title}</div>
        <ul className="list-disc pl-5">
          {items.map((i) => (
            <li key={i}>{i}</li>
          ))}
        </ul>
      </div>
    );
  const asked = d.requirements ?? [];
  return (
    <div className="space-y-2 rounded-lg border border-slate-200 p-3 text-xs dark:border-slate-800">
      <div className="flex flex-wrap items-center gap-2">
        <VerdictBadge a={a} />
        <span className="text-slate-500">
          assessed {a.at ? new Date(a.at).toLocaleString() : ""}
          {a.stale && " – the profiles changed since"}
        </span>
      </div>
      <p className="text-sm">{d.summary}</p>
      <div className="flex flex-wrap gap-x-4">
        {d.profiles.map((p) => (
          <span key={p.slug} title={p.reason}>
            {p.slug}: <span className="tabular-nums">{p.fit}</span>
          </span>
        ))}
      </div>
      {d.home_office && <p className="text-slate-600 dark:text-slate-300">Home office: {d.home_office}</p>}
      <div className="grid gap-2 sm:grid-cols-2">
        {list("Strengths", d.strengths)}
        {list("Gaps", d.gaps)}
        {list("Red flags", d.red_flags)}
        {list("To clarify", d.questions)}
      </div>
      {asked.length > 0 && (
        <div>
          <div className="font-medium">What the role asks for</div>
          <div className="mt-1 flex flex-wrap gap-1">
            {asked.map((r) => (
              <Badge key={r.skill} tone={r.importance === "must" ? "accent" : "neutral"} title={`${r.importance} · ${r.group}`}>
                {r.skill}
                {r.importance === "nice" && " (nice)"}
              </Badge>
            ))}
          </div>
        </div>
      )}
      {d.company && <p className="text-slate-600 dark:text-slate-300">{d.company}</p>}
      <details>
        <summary className="cursor-pointer text-slate-500">Research</summary>
        <div className="prose prose-xs prose-slate mt-1 max-w-none dark:prose-invert">
          <Markdown remarkPlugins={[remarkGfm]}>{a.research}</Markdown>
        </div>
      </details>
      {button}
    </div>
  );
}

function FitDetails({ fit }: { fit: Fit }) {
  if (fit.profiles.length === 0) return null;
  return (
    <div className="space-y-1 rounded-lg bg-slate-50 p-3 text-xs dark:bg-slate-900">
      <div className="font-medium text-slate-600 dark:text-slate-300">
        Prefilter {fit.passed ? "passed" : "not passed"} · {fit.reach ? "reachable" : "not reachable"} · fit = 60 % skills + 40 % title
        {fit.scenario && ` · ${fit.scenario_label}`}
        {fit.penalty < 1 && ` · ranked at ${Math.round(fit.penalty * 100)} %`}
        {driveText(fit) && ` · by car: ${driveText(fit)}`}
      </div>
      {fit.profiles.map((p) => (
        <div key={p.slug} className="flex flex-wrap gap-x-2">
          <span className="w-56 shrink-0 truncate">{p.title}</span>
          <span className="tabular-nums">
            {p.fit} (skills {p.skills}, title {p.title_match})
          </span>
          {p.matched.length > 0 && <span className="text-slate-500">{p.matched.join(", ")}</span>}
        </div>
      ))}
    </div>
  );
}

export function PostingDetails({ postingKey }: { postingKey: string }) {
  const detail = useQuery(postingQuery(postingKey));
  const queryClient = useQueryClient();
  const apply = useMutation({
    mutationFn: () => startApplication(postingKey),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["jobsearch"] }),
  });
  const d = detail.data;
  if (!d) return <QueryState query={detail} />;
  const dates = [
    d.date_posted && `posted ${new Date(d.date_posted).toLocaleDateString()}`,
    d.valid_through && `open until ${new Date(d.valid_through).toLocaleDateString()}`,
    d.firstSeen && `first seen ${new Date(d.firstSeen).toLocaleDateString()}`,
    d.goneAt && `offline since ${new Date(d.goneAt).toLocaleDateString()}`,
  ].filter(Boolean);
  return (
    <div className="space-y-3">
      <DecisionBar postingKey={postingKey} recommendation={d.assessment?.recommendation} decision={d.decision} diagnosis={d.diagnosis} />
      <div className="flex flex-wrap items-center gap-3">
        {d.application ? (
          <a href={d.application} target="_blank" rel="noopener noreferrer" className="text-sm text-emerald-700 hover:underline dark:text-emerald-400">
            In application – open the ticket
          </a>
        ) : (
          <Button
            size="sm"
            icon={Send}
            disabled={apply.isPending || !!d.goneAt}
            onClick={() => {
              if (window.confirm(`Apply to "${d.title}" at ${d.company}? This creates a ticket in the first column.`)) apply.mutate();
            }}
          >
            {apply.isPending ? "Creating ticket…" : "Apply"}
          </Button>
        )}
        {apply.error && <span className="text-sm text-red-600">{apply.error.message}</span>}
        {apply.data && (
          <a href={apply.data.url} target="_blank" rel="noopener noreferrer" className="text-sm text-accent-600 hover:underline">
            Ticket #{apply.data.issue} created
          </a>
        )}
      </div>
      <AssessmentPanel postingKey={postingKey} a={d.assessment} queued={d.queued} />
      {d.screen && (
        <p className="text-xs text-slate-500">
          Prescreen: <span className="tabular-nums">{d.screen.score}</span> – {d.screen.note}
        </p>
      )}
      {d.fit && <FitDetails fit={d.fit} />}
      <p className="text-xs text-slate-500">
        {d.sourceLabel ?? d.source} · {dates.join(" · ")}
        {d.industry && ` · ${d.industry}`}
      </p>
      <div className="prose prose-sm prose-slate max-w-none dark:prose-invert">
        <Markdown remarkPlugins={[remarkGfm]}>{d.description}</Markdown>
      </div>
      {d.benefits.length > 0 && <p className="text-xs text-slate-500">Benefits: {d.benefits.join(", ")}</p>}
      {d.related.length > 0 && (
        <div className="text-xs text-slate-500">
          <div className="font-medium">Same job, other postings:</div>
          <ul className="list-disc pl-5">
            {d.related.map((r) => (
              <li key={r.key}>
                <a href={r.url} target="_blank" rel="noopener noreferrer" className="hover:text-accent-600 hover:underline">
                  {r.title}
                </a>{" "}
                · {r.sourceLabel ?? r.source} · {r.place} · first seen {ago(r.firstSeen)}
                {r.goneAt ? " · offline" : ""}
              </li>
            ))}
          </ul>
        </div>
      )}
      {(d.trace?.length ?? 0) > 0 && (
        <details className="text-xs text-slate-500">
          <summary className="cursor-pointer">What happened to this posting</summary>
          <ul className="mt-1 space-y-0.5">
            {d.trace?.map((t) => (
              <li key={`${t.at}${t.stage}${t.outcome}`}>
                {new Date(t.at).toLocaleString()} · {t.stage}: {t.outcome}
                {t.score !== null && ` (${Math.round(t.score)})`}
                {t.detail && ` – ${t.detail}`}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

/** A posting opened from a chart or a list of evidence. */
export function PostingDrawer({ postingKey, onClose }: { postingKey: string; onClose: () => void }) {
  const detail = useQuery(postingQuery(postingKey));
  const d = detail.data;
  return (
    <Drawer label="Posting" onClose={onClose}>
      <div className="space-y-3">
        {d && (
          <div className="space-y-1">
            <h2 className="text-lg font-semibold">
              <a href={d.url} target="_blank" rel="noopener noreferrer" className="hover:underline">
                {d.title}
              </a>
            </h2>
            <p className="text-sm text-slate-600 dark:text-slate-300">
              {d.company} · {d.place}
            </p>
            <div className="flex flex-wrap gap-1">
              <SourceBadge row={d} />
              {d.fit && <FitBadges fit={d.fit} commute={d.commute} />}
            </div>
          </div>
        )}
        <PostingDetails postingKey={postingKey} />
      </div>
    </Drawer>
  );
}
