import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDownRight, ArrowRight, ArrowUpRight, Bot, RefreshCw } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Button, Card, KEEP_DRAWER, SectionTitle, Segmented, Stat } from "../../components/ui";
import { type Dashboard, dashboardQuery, type LearnCounts, type Quality, type Stage, type Verdicts } from "./api";
import { ago } from "./format";
import { PostingDrawer, STAGE } from "./posting";
import { ScenarioTable } from "./Scenarios";

// Colors by job (dataviz reference palette). Job boards are categories: each keeps its slot
// of the categorical order wherever it appears. The AI verdicts are states (always shown
// with their label). One blue ramp for magnitude in the heatmap.
const SOURCE = [
  "bg-[#257de0] dark:bg-[#338ced]",
  "bg-[#f47230] dark:bg-[#e76624]",
  "bg-[#00b894] dark:bg-[#00a888]",
  "bg-[#f2a600] dark:bg-[#d28e05]",
  "bg-[#ee7fac] dark:bg-[#e24d8b]",
  "bg-[#008a17] dark:bg-[#0aac23]",
  "bg-[#6a4ce2] dark:bg-[#9887ef]",
];
const OTHER = "bg-slate-400";
const VERDICT: Record<keyof Verdicts, { label: string; bar: string; fill: string }> = {
  apply: { label: "apply", bar: "bg-[#0ca30c]", fill: "#0ca30c" },
  maybe: { label: "maybe", bar: "bg-[#fab219]", fill: "#fab219" },
  no: { label: "no", bar: "bg-[#a3a29d] dark:bg-[#6b6a65]", fill: "#a3a29d" },
};
const ANSWER = {
  yes: { label: "your yes", bar: "bg-[#0ca30c]" },
  no: { label: "your no", bar: "bg-[#a3a29d] dark:bg-[#6b6a65]" },
  undecided: { label: "not answered", bar: "bg-slate-200 dark:bg-slate-700" },
} as const;
// sequential blue ramp, light → dark (100 … 700); index 0 = nothing
const RAMP = ["", "#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"];

const STAGES: Record<Stage, [string, string]> = {
  active: ["Online", "online now, without duplicates"],
  reach: ["Reachable", "near a home, remote, or in a region with home office mentioned"],
  passed: ["Pass the prefilter", "reachable and a fit at the pass mark of its scenario"],
  screened: ["Prescreened", "read by the cheap model under the current profiles and wishes"],
  assessed: ["Assessed by the AI", "the best of each scenario, by the scenarios' shares"],
  apply: ["Recommended", "the AI says: apply"],
  yes: ["Your yes", "the yes of the former review (history)"],
  applied: ["In application", "ticket on the applications board"],
};

const muted = "text-xs text-slate-500 dark:text-slate-400";
const pct = (v: number) => `${Math.round(v * 100)} %`;

type Src = { name: string; label: string; color: string };

function useSources(d: Dashboard): Src[] {
  return d.sources.map((s, i) => ({ ...s, color: SOURCE[i] ?? OTHER }));
}

function Section({ title, hint, actions, children }: { title: string; hint?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  return (
    <Card>
      <SectionTitle hint={hint} actions={actions}>
        {title}
      </SectionTitle>
      {children}
    </Card>
  );
}

function Legend({ items }: { items: { label: string; color: string }[] }) {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
      {items.map((i) => (
        <span key={i.label} className="inline-flex items-center gap-1.5">
          <span className={`inline-block size-2.5 rounded-sm ${i.color}`} /> {i.label}
        </span>
      ))}
    </div>
  );
}

/** A horizontal bar whose length is ``value / max``; the number stays in text ink. */
function Bar({ value, max, color, title }: { value: number; max: number; color: string; title?: string }) {
  const w = max > 0 ? Math.max((100 * value) / max, value > 0 ? 2 : 0) : 0;
  return (
    <div className="h-2 flex-1 rounded-r bg-slate-100 dark:bg-slate-800" title={title}>
      <div className={`h-full rounded-r ${color}`} style={{ width: `${w}%` }} />
    </div>
  );
}

/** Segments side by side with a 2px gap; each keeps the color of its entity. */
function Stack({ parts, total, height = "h-2.5" }: { parts: { key: string; value: number; color: string; title: string }[]; total: number; height?: string }) {
  return (
    <div className={`flex ${height} flex-1 gap-0.5 overflow-hidden rounded-r bg-slate-100 dark:bg-slate-800`}>
      {parts.map(
        (p) =>
          p.value > 0 && (
            <div key={p.key} className={`h-full ${p.color}`} style={{ width: `${(100 * p.value) / Math.max(total, 1)}%` }} title={p.title} />
          ),
      )}
    </div>
  );
}

function Funnel({ d, sources }: { d: Dashboard; sources: Src[] }) {
  const f = d.funnel;
  return (
    <Section
      title="Funnel"
      hint="From everything online to what is worth your time – per job board. The bars compare a board with itself only: boards publish differently and are not ranked against each other."
    >
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-slate-500">
              <th className="py-1 pr-3 font-normal" />
              {sources.map((s) => (
                <th key={s.name} className="min-w-36 px-2 py-1 font-medium">
                  <span className="inline-flex items-center gap-1.5 text-slate-700 dark:text-slate-200">
                    <span className={`inline-block size-2.5 rounded-sm ${s.color}`} /> {s.label}
                  </span>
                </th>
              ))}
              <th className="px-2 py-1 text-right font-medium">All</th>
            </tr>
          </thead>
          <tbody>
            {f.stages.map((stage) => (
              <tr key={stage} title={STAGES[stage][1]} className="border-t border-slate-100 dark:border-slate-800">
                <td className="py-1.5 pr-3 whitespace-nowrap">{STAGES[stage][0]}</td>
                {sources.map((s) => {
                  const c = f.bySource[s.name];
                  const value = c?.[stage] ?? 0;
                  return (
                    <td key={s.name} className="px-2 py-1.5">
                      <div className="flex items-center gap-2">
                        <span className="w-12 shrink-0 text-right tabular-nums">{value}</span>
                        <Bar value={value} max={c?.active ?? 0} color={s.color} title={`${s.label} · ${STAGES[stage][0]}: ${value} of ${c?.active ?? 0} online`} />
                      </div>
                    </td>
                  );
                })}
                <td className="px-2 py-1.5 text-right tabular-nums">{f.total[stage]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-xs text-slate-600 dark:text-slate-300">
          <thead>
            <tr className="text-left text-slate-500">
              <th className="py-1 pr-3 font-normal">Today</th>
              <th className="px-2 font-normal">Collected</th>
              <th className="px-2 font-normal">Waiting</th>
              <th className="px-2 font-normal">Prescreened</th>
              <th className="px-2 font-normal">Assessed</th>
            </tr>
          </thead>
          <tbody>
            {f.ops.map((o) => {
              const s = sources.find((x) => x.name === o.source);
              return (
                <tr key={o.source} className="border-t border-slate-100 dark:border-slate-800">
                  <td className="py-1 pr-3 font-medium whitespace-nowrap">{s?.label ?? o.source}</td>
                  <td className="px-2 whitespace-nowrap">
                    {o.lastRun ? ago(o.lastRun) : "never"} · {o.collect === "pc" ? "from your PC" : "by the server"}
                  </td>
                  <td className="px-2 tabular-nums">
                    {o.pending > 0 ? `${o.pending} to fetch` : ""}
                    {o.pending > 0 && o.unscored > 0 ? " · " : ""}
                    {o.unscored > 0 ? `${o.unscored} to score` : ""}
                    {o.pending + o.unscored === 0 && "–"}
                  </td>
                  <td className="px-2 tabular-nums">{o.screened}</td>
                  <td className="px-2 tabular-nums">{o.used}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-xs text-slate-600 dark:text-slate-300">
          <thead>
            <tr className="text-left text-slate-500">
              <th className="py-1 pr-3 font-normal">Scenario</th>
              <th className="px-2 font-normal">Share</th>
              <th className="px-2 font-normal">Prescreened today</th>
              <th className="px-2 font-normal">Assessed today</th>
              <th className="px-2 font-normal">of which samples</th>
              <th className="px-2 font-normal">Suggested today</th>
              <th className="px-2 font-normal">Suggested, 7 days</th>
            </tr>
          </thead>
          <tbody>
            {f.scenarios.map((p) => (
              <tr key={p.key} className="border-t border-slate-100 dark:border-slate-800">
                <td className="py-1 pr-3 font-medium whitespace-nowrap">{p.label}</td>
                <td className="px-2 tabular-nums">{p.share} %</td>
                <td className="px-2 tabular-nums">{p.screened}</td>
                <td className="px-2 tabular-nums">{p.assessed}</td>
                <td className="px-2 tabular-nums">{p.samples || "–"}</td>
                <td className="px-2 tabular-nums">{p.suggestedToday}</td>
                <td className="px-2 tabular-nums">
                  {p.suggestedWeek}
                  {p.weekShare !== null && ` (${p.weekShare} %)`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className={muted}>
        {f.open > 0 ? `${f.open} prefiltered postings are not assessed yet.` : "Every posting that passes the prefilter is assessed."} The
        boards are not rationed, only watched; the places of every stage are split by the shares of the scenarios (share: in personal.yaml),
        and what a scenario cannot use goes to the others.
      </p>
    </Section>
  );
}

function AnswerBar({ c }: { c: LearnCounts }) {
  const total = c.yes + c.no + c.undecided;
  return (
    <Stack
      total={total}
      parts={(["yes", "no", "undecided"] as const).map((k) => ({ key: k, value: c[k], color: ANSWER[k].bar, title: `${ANSWER[k].label}: ${c[k]}` }))}
    />
  );
}

function Learning({ d, sources }: { d: Dashboard; sources: Src[] }) {
  const l = d.learning;
  const anything = sources.some((s) => (l.bySource[s.name]?.recommended ?? 0) > 0) || l.picked.length > 0;
  const maxPicked = Math.max(1, ...l.picked.map((p) => p.count));
  const maxWeek = Math.max(1, ...l.weeks.flatMap((w) => sources.map((s) => w.bySource[s.name]?.recommended ?? 0)));
  // from the first week with a recommendation on
  const first = l.weeks.findIndex((w) => sources.some((s) => (w.bySource[s.name]?.recommended ?? 0) > 0));
  const weeks = l.weeks.slice(Math.max(first, 0));
  return (
    <Section
      title="Learning curve"
      hint="Is the AI getting better at picking for you? Of what it recommended, how much you said yes to – and what you had to find yourself."
    >
      {!anything && <p className="text-sm text-slate-500">No answers yet. Review the recommendations – this fills as you say yes and no.</p>}
      {anything && (
        <>
          <Legend items={(["yes", "no", "undecided"] as const).map((k) => ({ label: ANSWER[k].label, color: ANSWER[k].bar }))} />
          <div className="grid gap-4 lg:grid-cols-2">
            {sources.map((s) => {
              const c = l.bySource[s.name];
              if (!c || (c.recommended === 0 && c.picked === 0 && c.samples === 0)) return null;
              return (
                <div key={s.name} className="space-y-2 rounded-lg border border-slate-100 p-3 dark:border-slate-800">
                  <div className="flex flex-wrap items-baseline gap-x-3">
                    <span className="inline-flex items-center gap-1.5 text-sm font-medium">
                      <span className={`inline-block size-2.5 rounded-sm ${s.color}`} /> {s.label}
                    </span>
                    <span className={muted}>
                      {c.recommended} recommended · {c.picked} picked by you
                    </span>
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <Stat
                      label="Yes rate"
                      value={c.yesRate === null ? "–" : pct(c.yesRate)}
                      sub={`${c.yes} yes · ${c.no} no · ${c.undecided} open`}
                      title="Of the recommendations you answered, the share you said yes to"
                    />
                    <Stat
                      label="Samples below the cut"
                      value={c.samples ? `${c.sampleApply} / ${c.samples}` : "–"}
                      sub={c.samples ? `recommended · ${c.sampleYes} your yes` : "none assessed yet"}
                      title="Postings the pipeline would not have chosen, assessed anyway: hits here mean the stages before lose good postings"
                    />
                  </div>
                  <ul className="space-y-1">
                    {weeks.map((w) => {
                      const wc = w.bySource[s.name] ?? { recommended: 0, yes: 0, no: 0, undecided: 0 };
                      return (
                        <li key={w.week} className="flex items-center gap-2 text-xs">
                          <span className="w-16 shrink-0 text-slate-500 tabular-nums">{new Date(w.week).toLocaleDateString(undefined, { day: "numeric", month: "short" })}</span>
                          <div className="flex-1">
                            <div style={{ width: `${(100 * wc.recommended) / maxWeek}%` }} className="flex min-w-0">
                              {wc.recommended > 0 && <AnswerBar c={wc} />}
                            </div>
                          </div>
                          <span className="w-6 shrink-0 text-right tabular-nums">{wc.recommended || ""}</span>
                        </li>
                      );
                    })}
                  </ul>
                  <div className={muted}>Recommendations per week (week starting)</div>
                </div>
              );
            })}
          </div>
          <div className="grid gap-4 sm:grid-cols-[1fr_auto]">
            <div className="space-y-1.5">
              <div className="text-sm font-medium">Picked by you: where the pipeline lost them</div>
              {l.picked.length === 0 && <p className={muted}>Nothing picked from the catalogue yet.</p>}
              {l.picked.map((p) => (
                <div key={p.stage} className="flex items-center gap-2 text-sm">
                  <span className="w-56 shrink-0 truncate">{STAGE[p.stage] ?? p.stage}</span>
                  <Bar value={p.count} max={maxPicked} color="bg-slate-500 dark:bg-slate-400" title={`${STAGE[p.stage] ?? p.stage}: ${p.count}`} />
                  <span className="w-6 text-right text-xs tabular-nums">{p.count}</span>
                </div>
              ))}
            </div>
            <div className="grid grid-cols-2 gap-2 self-start">
              <Stat label="Watch list" value={l.watch} sub="yes, not applied yet" />
              <Stat label="In application" value={l.applied} sub="tickets started" />
            </div>
          </div>
        </>
      )}
    </Section>
  );
}

/** apply / maybe / no as one stacked bar with labels (status colors never stand alone). */
function VerdictBar({ v }: { v: Verdicts }) {
  const total = v.apply + v.maybe + v.no;
  if (!total) return null;
  const keys = Object.keys(VERDICT) as (keyof Verdicts)[];
  return (
    <div className="space-y-1">
      <Stack total={total} height="h-3" parts={keys.map((k) => ({ key: k, value: v[k], color: VERDICT[k].bar, title: `${k}: ${v[k]}` }))} />
      <div className="flex flex-wrap gap-3 text-xs">
        {keys.map((k) => (
          <span key={k} className="inline-flex items-center gap-1">
            <span className={`inline-block size-2.5 rounded-sm ${VERDICT[k].bar}`} />
            {VERDICT[k].label} <span className="tabular-nums text-slate-500">{v[k]}</span>
          </span>
        ))}
      </div>
    </div>
  );
}

function Trend({ now, before }: { now: number; before: number }) {
  const Icon = now > before ? ArrowUpRight : now < before ? ArrowDownRight : ArrowRight;
  return (
    <span className="inline-flex items-center gap-0.5 tabular-nums" title={`${now} new in the last 7 days, ${before} in the 7 days before`}>
      <Icon className="size-3.5" /> {now} <span className="text-slate-400">/ {before}</span>
    </span>
  );
}

function Demand({ d, sources }: { d: Dashboard; sources: Src[] }) {
  const max = Math.max(...d.demand.map((p) => Math.max(p.share, p.weight)), 0.01);
  const total = d.demand.reduce((n, p) => n + p.good, 0);
  return (
    <Section
      title="Demand per profile"
      hint={`Postings with a prefilter fit ≥ ${d.goodFit} to the profile, by job board. The bar is the profile's share of these postings; the mark is the weight you gave the profile.`}
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <Legend items={sources.map((s) => ({ label: s.label, color: s.color }))} />
        <span className="inline-flex items-center gap-1.5 text-xs">
          <span className="inline-block h-3 w-0.5 bg-slate-900 dark:bg-slate-100" /> your weight
        </span>
      </div>
      <ul className="space-y-3">
        {d.demand.map((p) => (
          <li key={p.slug} className="space-y-1 text-sm">
            <div className="flex flex-wrap items-baseline gap-x-3">
              <span className="font-medium">{p.title}</span>
              <span className={muted}>
                {sources
                  .filter((s) => (p.bySource[s.name]?.good ?? 0) > 0)
                  .map((s) => `${s.label} ${p.bySource[s.name].good} (${p.bySource[s.name].near} reachable)`)
                  .join(" · ") || "no postings"}{" "}
                · new 7 days <Trend now={p.newWeek} before={p.newWeekBefore} />
              </span>
            </div>
            <div className="flex items-center gap-2">
              <div className="relative flex-1">
                <div style={{ width: `${(100 * p.share) / max}%` }} className="flex">
                  <Stack
                    total={p.good}
                    parts={sources.map((s) => ({
                      key: s.name,
                      value: p.bySource[s.name]?.good ?? 0,
                      color: s.color,
                      title: `${s.label}: ${p.bySource[s.name]?.good ?? 0} of ${total} good postings`,
                    }))}
                  />
                </div>
                <div
                  className="absolute -top-1 h-4.5 w-0.5 bg-slate-900 dark:bg-slate-100"
                  style={{ left: `${(100 * p.weight) / max}%` }}
                  title={`your weight ${pct(p.weight)}`}
                />
              </div>
              <span className="w-28 shrink-0 text-right text-xs tabular-nums">
                {pct(p.share)} <span className="text-slate-400">· weight {pct(p.weight)}</span>
              </span>
            </div>
          </li>
        ))}
      </ul>
    </Section>
  );
}

function Scenarios({ d }: { d: Dashboard }) {
  const rows = d.places.scenarios;
  if (rows.length === 0) return null;
  return (
    <Section
      title="Living scenarios"
      hint="Every online posting by the scenario it falls into, down the funnel: in the scenario, through the prefilter, assessed by the AI, recommended, and your yes. It shows where the jobs are and which way of living your yes follows."
    >
      <ScenarioTable
        rows={rows}
        extra={[
          { label: "Postings", title: "Online postings in this scenario", value: (s) => s.reach },
          { label: "Pass", title: "Pass the prefilter", value: (s) => s.passed },
          { label: "Assessed", title: "Assessed by the AI", value: (s) => s.assessed },
          { label: "Apply", title: "The AI recommends an application", value: (s) => s.apply },
          { label: "Yes", title: "Your yes", value: (s) => s.yes },
        ]}
      />
    </Section>
  );
}

function Places({ d, sources }: { d: Dashboard; sources: Src[] }) {
  const { columns, scenarios, rows, commuteMedian } = d.places;
  const labels = new Map(scenarios.map((s) => [s.key, s.label]));
  const max = Math.max(1, ...rows.flatMap((r) => columns.map((c) => r.counts[c] ?? 0)));
  const step = (v: number) => (v <= 0 ? 0 : Math.min(RAMP.length - 1, 1 + Math.floor(((RAMP.length - 2) * v) / max)));
  return (
    <Section
      title="Profile × scenario"
      hint={`Postings with a prefilter fit ≥ ${d.goodFit}. Your living scenarios first; then the most frequent cities out of reach. The strip under a number shows which boards the postings come from.`}
    >
      <Legend items={sources.map((s) => ({ label: s.label, color: s.color }))} />
      <div className="overflow-x-auto">
        <table className="w-full border-separate border-spacing-0.5 text-xs">
          <thead>
            <tr>
              <th className="text-left font-normal text-slate-500" />
              {columns.map((c) => (
                <th key={c} className={`px-1 text-center font-medium ${labels.has(c) ? "" : "text-slate-500"}`}>
                  {labels.get(c) ?? c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.slug}>
                <td className="max-w-48 truncate pr-2" title={r.title}>
                  {r.title}
                </td>
                {columns.map((c) => {
                  const v = r.counts[c] ?? 0;
                  const s = step(v);
                  const split = r.bySource[c] ?? {};
                  const names = sources.filter((x) => (split[x.name] ?? 0) > 0);
                  return (
                    <td key={c} className="min-w-14 p-0 align-top" title={`${r.title} · ${labels.get(c) ?? c}: ${names.map((x) => `${x.label} ${split[x.name]}`).join(", ") || "0"}`}>
                      <div
                        className={`flex h-7 items-center justify-center rounded-t tabular-nums ${s === 0 ? "text-slate-400" : s >= 4 ? "text-white" : "text-slate-900"}`}
                        style={{ background: s ? RAMP[s] : undefined }}
                      >
                        {v}
                      </div>
                      <div className="flex h-1.5 gap-0.5 overflow-hidden rounded-b">
                        {names.map((x) => (
                          <div key={x.name} className={x.color} style={{ width: `${(100 * (split[x.name] ?? 0)) / Math.max(v, 1)}%` }} />
                        ))}
                      </div>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {Object.keys(commuteMedian).length > 0 && (
        <p className={muted}>
          Median drive to the postings in reach of a home:{" "}
          {Object.entries(commuteMedian)
            .map(([home, m]) => `${home} ${m === null ? "–" : `${Math.round(m)} min`}`)
            .join(" · ")}
        </p>
      )}
    </Section>
  );
}

function Calibration({ points, selected, onSelect }: { points: Quality["points"]; selected: string | null; onSelect: (key: string) => void }) {
  const size = 240;
  const pad = 28;
  const x = (v: number) => pad + ((size - pad - 8) * v) / 100;
  const y = (v: number) => size - pad - ((size - pad - 8) * v) / 100;
  return (
    <svg viewBox={`0 0 ${size} ${size}`} className="w-full max-w-72" role="img" aria-label="Prefilter fit against AI fit" {...KEEP_DRAWER}>
      {[0, 50, 100].map((t) => (
        <g key={t} className="text-slate-300 dark:text-slate-700">
          <line x1={x(0)} x2={x(100)} y1={y(t)} y2={y(t)} stroke="currentColor" strokeWidth={0.5} />
          <text x={pad - 4} y={y(t) + 3} textAnchor="end" className="fill-slate-500 text-[8px]">
            {t}
          </text>
          <text x={x(t)} y={size - pad + 12} textAnchor="middle" className="fill-slate-500 text-[8px]">
            {t}
          </text>
        </g>
      ))}
      <line x1={x(0)} y1={y(0)} x2={x(100)} y2={y(100)} className="stroke-slate-400" strokeDasharray="3 3" strokeWidth={1} />
      <text x={x(100)} y={y(100) - 3} textAnchor="end" className="fill-slate-500 text-[7px]">
        equal
      </text>
      {points
        .filter((p) => p.ai !== null)
        .map((p) => (
          <g key={p.key} className="cursor-pointer" onClick={() => onSelect(p.key)} role="button" tabIndex={0} onKeyDown={(e) => e.key === "Enter" && onSelect(p.key)}>
            <circle cx={x(p.prefilter)} cy={y(p.ai ?? 0)} r={9} fill="transparent" />
            <circle
              cx={x(p.prefilter)}
              cy={y(p.ai ?? 0)}
              r={p.key === selected ? 6.5 : 4.5}
              fill={p.recommendation ? VERDICT[p.recommendation].fill : "#a3a29d"}
              className={p.key === selected ? "stroke-slate-900 dark:stroke-white" : "stroke-white dark:stroke-slate-950"}
              strokeWidth={2}
            >
              <title>{`${p.title}: prefilter ${p.prefilter}, AI ${p.ai} (${p.recommendation})${p.kind === "sample" ? " · sample" : ""} – click to open`}</title>
            </circle>
          </g>
        ))}
      <text x={x(50)} y={size - 2} textAnchor="middle" className="fill-slate-500 text-[8px]">
        prefilter fit
      </text>
      <text x={8} y={y(50)} textAnchor="middle" transform={`rotate(-90 8 ${y(50)})`} className="fill-slate-500 text-[8px]">
        AI fit
      </text>
    </svg>
  );
}

function QualityView({ d, sources }: { d: Dashboard; sources: Src[] }) {
  const all = d.quality;
  const withData = sources.filter((s) => all?.bySource[s.name]);
  const [picked, setPicked] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  if (!all || withData.length === 0) {
    return (
      <Section title="AI assessment">
        <p className="text-sm text-slate-500">No assessments yet – the matcher runs every 10 minutes.</p>
      </Section>
    );
  }
  const source = withData.find((s) => s.name === picked) ?? withData[0];
  const q = all.bySource[source.name];
  const offset = q.offset ?? 0;
  return (
    <Section
      title="AI assessment"
      hint="How the AI judges the prefiltered postings of one job board, and how well the rule prefilter predicts it. Click a point to open the posting."
      actions={
        withData.length > 1 && (
          <Segmented size="sm" label="Job board" value={source.name} onChange={setPicked} options={withData.map((s) => ({ id: s.name, label: s.label }))} />
        )
      }
    >
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat label="Worth a look" value={pct(q.hitRate)} sub={`apply or maybe · ${q.assessed} assessed`} />
        <Stat label="Same best profile" value={q.sameProfile === null ? "–" : pct(q.sameProfile)} sub="prefilter = AI" />
        <Stat
          label="Prefilter vs. AI"
          value={`${offset > 0 ? "+" : ""}${Math.round(offset)}`}
          sub={`Ø ${Math.round(q.prefilterMean ?? 0)} vs. ${Math.round(q.aiMean ?? 0)} points`}
        />
        <Stat
          label="Per assessment"
          value={q.tokensMean ? `${Math.round(q.tokensMean / 1000)}k` : "–"}
          sub={q.listEurMean !== null ? `tokens · ≈ ${q.listEurMean.toFixed(2)} € API price` : "tokens"}
        />
      </div>
      <div className="grid items-start gap-4 sm:grid-cols-[18rem_1fr]">
        <Calibration points={q.points} selected={open} onSelect={setOpen} />
        <div className="space-y-3 text-sm">
          <p className="text-slate-600 dark:text-slate-300">
            {offset >= 15
              ? `On ${source.label} the prefilter rates postings about ${Math.round(offset)} points higher than the AI: it overestimates. Points below the dashed line are postings the AI likes less than the rules.`
              : offset <= -15
                ? `On ${source.label} the AI rates postings about ${Math.round(-offset)} points higher than the prefilter: the prefilter may be too strict.`
                : `On ${source.label} prefilter and AI agree on average.`}
          </p>
          <div className="space-y-2">
            <div className={muted}>Verdict by best profile</div>
            {q.byProfile.map((p) => (
              <div key={p.slug}>
                <div className="text-xs">{p.title}</div>
                <VerdictBar v={p.counts} />
              </div>
            ))}
          </div>
          {(q.stale > 0 || all.failed > 0) && (
            <p className={muted}>
              {q.stale > 0 && `${q.stale} outdated (profiles changed since) `}
              {all.failed > 0 && `· ${all.failed} failed (all boards)`}
            </p>
          )}
          <p className={muted}>API value of the assessments of this board so far: ≈ {q.listEurTotal.toFixed(2)} € (paid by the subscription)</p>
        </div>
      </div>
      {open && <PostingDrawer postingKey={open} onClose={() => setOpen(null)} />}
    </Section>
  );
}

export function DashboardView() {
  const queryClient = useQueryClient();
  const dashboard = useQuery(dashboardQuery(false));
  const d = dashboard.data;
  if (dashboard.error) return <p className="text-sm text-red-600">{dashboard.error.message}</p>;
  if (!d) return <p className="text-sm text-slate-400">Calculating…</p>;
  return <Sections d={d} onRefresh={() => queryClient.fetchQuery(dashboardQuery(true)).then((fresh) => queryClient.setQueryData(dashboardQuery(false).queryKey, fresh))} />;
}

function Sections({ d, onRefresh }: { d: Dashboard; onRefresh: () => void }) {
  const sources = useSources(d);
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 text-xs text-slate-500">
        <Bot className="size-4" />
        <span className="flex-1">As of {new Date(d.generatedAt).toLocaleString()}</span>
        <Button size="sm" icon={RefreshCw} onClick={onRefresh}>
          Recalculate
        </Button>
      </div>
      <Funnel d={d} sources={sources} />
      <Learning d={d} sources={sources} />
      <QualityView d={d} sources={sources} />
      <Demand d={d} sources={sources} />
      <Scenarios d={d} />
      <Places d={d} sources={sources} />
    </div>
  );
}
