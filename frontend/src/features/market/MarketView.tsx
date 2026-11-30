import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ExternalLink, Home, Undo2, Users, X } from "lucide-react";
import { useEffect, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  Badge,
  Button,
  Card,
  Drawer,
  EmptyState,
  QueryState,
  SearchInput,
  SectionTitle,
  Segmented,
  Stat,
} from "../../components/ui";
import { ago } from "../jobsearch/format";
import {
  decide,
  MARKET_PAGE,
  type MarketFilter,
  type MarketRow,
  type MarketStats,
  marketPostingQuery,
  marketPostingsQuery,
  marketStatsQuery,
  marketStatusQuery,
} from "./api";

const euro = (n: number | null) =>
  n === null ? "–" : new Intl.NumberFormat("en-GB", { style: "currency", currency: "EUR", maximumFractionDigits: 0 }).format(n);
const pct = (share: number | null) => (share === null ? "–" : `${Math.round(share * 100)} %`);
const num = (n: number | undefined) => (n ?? 0).toLocaleString("en-GB");

/** The market pool: every posting of the market boards, what they ask for, and which go on to the job search. */
export function MarketView() {
  const status = useQuery(marketStatusQuery);
  const [view, setView] = useState<"analysis" | "postings">("analysis");
  if (!status.data) return <QueryState query={status} what="the market" />;
  if (status.data.sources.length === 0) {
    return (
      <EmptyState title="No market board connected">
        Market boards come from extensions (<code>LIFEOS_EXTENSIONS</code>); the worker job <code>market-import</code>{" "}
        collects their postings.
      </EmptyState>
    );
  }
  return (
    <div className="space-y-5">
      <SourcesCard />
      <Segmented
        label="Market view"
        value={view}
        onChange={setView}
        options={[
          { id: "analysis", label: "Analysis" },
          { id: "postings", label: "All postings" },
        ]}
      />
      {view === "analysis" ? <Analysis /> : <Postings promoteFit={status.data.promoteFit} />}
    </div>
  );
}

function SourcesCard() {
  const { data } = useQuery(marketStatusQuery);
  if (!data) return null;
  const last = data.runs[0];
  return (
    <Card>
      <SectionTitle
        hint={
          <>
            Every online posting of the market boards. Postings that are reachable and reach a fit of {data.promoteFit}{" "}
            to any job profile go on to the job search; a posting the curated board also has stays its duplicate.
            {last && ` Last activity ${ago(last.at)}: ${last.source} ${last.kind}.`}
          </>
        }
      >
        Market boards
      </SectionTitle>
      {data.sources.map((s) => (
        <div key={s.name} className="space-y-2">
          <div className="text-sm font-medium">
            {s.label} {!s.installed && <Badge tone="warn">not connected</Badge>}
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            <Stat label="Online" value={num(s.counts.active)} sub={`${num(s.counts.gone)} gone offline`} />
            <Stat label="Fetched" value={num(s.counts.fetched)} sub={`${num(s.counts.pending)} waiting`} />
            <Stat label="To the job search" value={num(s.counts.promoted)} />
            <Stat label="Rejected by you" value={num(s.counts.rejected)} />
            <Stat label="Could not be read" value={num(s.counts.failed)} />
          </div>
        </div>
      ))}
    </Card>
  );
}

// -- analysis --------------------------------------------------------------------------------------

/** One series as horizontal bars: the label and value in text ink, the bar in the accent. */
function Bars({ items, total, limit = 12 }: { items: [string, number][]; total?: number; limit?: number }) {
  const shown = items.slice(0, limit);
  const max = Math.max(1, ...shown.map(([, n]) => n));
  if (shown.length === 0) return <p className="text-sm text-slate-500">No data yet.</p>;
  return (
    <ul className="space-y-0.5">
      {shown.map(([label, n]) => (
        <li
          key={label}
          className="grid grid-cols-[minmax(0,10rem)_1fr_3.5rem] items-center gap-2 rounded px-1 py-0.5 text-sm hover:bg-slate-50 dark:hover:bg-slate-800/60"
          title={`${label}: ${n.toLocaleString("en-GB")}${total ? ` (${Math.round((n / total) * 100)} %)` : ""}`}
        >
          <span className="truncate">{label}</span>
          <span className="h-3">
            <span className="block h-full rounded-r bg-accent-500" style={{ width: `${(n / max) * 100}%` }} />
          </span>
          <span className="text-right tabular-nums text-slate-600 dark:text-slate-300">{n.toLocaleString("en-GB")}</span>
        </li>
      ))}
    </ul>
  );
}

function Analysis() {
  const stats = useQuery(marketStatsQuery);
  if (!stats.data) return <QueryState query={stats} what="the analysis" />;
  const s: MarketStats = stats.data;
  if (s.postings === 0) return <EmptyState title="Nothing fetched yet">The first round fills the pool over a few hours.</EmptyState>;
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat label="Online postings" value={num(s.postings)} />
        <Stat label="Home office possible" value={pct(s.homeOffice.share)} sub={`of ${num(s.homeOffice.known)} that say`} />
        <Stat label="Posted by agencies" value={pct(s.agency.share)} sub={`${num(s.agency.yes)} postings`} />
        <Stat label="Median salary (min.)" value={euro(s.salary.median)} sub={`per year, ${num(s.salary.known)} with salary`} />
      </div>
      <Card>
        <SectionTitle
          hint={`Reachable from a home (or remote) with a fit of at least ${s.fit.promoteFit}. "Only here" are jobs the curated board does not have.`}
        >
          Fit to your profiles
        </SectionTitle>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          <Stat label="Fit and reachable" value={num(s.fit.relevant)} />
          <Stat label="In the job search" value={num(s.jobs.promoted)} />
          <Stat label="Only here" value={num(s.jobs.own)} title="Not a duplicate of a posting of the curated board" />
          <Stat label="Not scored yet" value={num(s.fit.unscored)} />
        </div>
        <Bars items={s.fit.byProfile} total={s.fit.relevant} />
      </Card>
      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <SectionTitle hint="Share of postings that name the skill">Skills asked for</SectionTitle>
          <Bars items={s.skills} total={s.postings} limit={20} />
        </Card>
        <Card>
          <SectionTitle hint="Titles without gender suffix and place">Job titles</SectionTitle>
          <Bars items={s.titles} total={s.postings} limit={20} />
        </Card>
        <Card>
          <SectionTitle>Regions</SectionTitle>
          <Bars items={s.regions} total={s.postings} />
        </Card>
        <Card>
          <SectionTitle hint="Median of the published minimum salaries, per year">Level and salary</SectionTitle>
          <Bars items={s.levels} total={s.postings} />
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-slate-500">
              <tr>
                <th className="font-normal">Level</th>
                <th className="text-right font-normal">With salary</th>
                <th className="text-right font-normal">Median</th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {s.salary.byLevel.map((l) => (
                <tr key={l.level}>
                  <td>{l.level}</td>
                  <td className="text-right">{num(l.postings)}</td>
                  <td className="text-right">{euro(l.median)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
        <Card>
          <SectionTitle hint="Without recruiting agencies">Employers with the most postings</SectionTitle>
          <Bars items={s.companies} total={s.postings} limit={15} />
        </Card>
        <Card>
          <SectionTitle>Employment</SectionTitle>
          <Bars items={s.employment} total={s.postings} />
        </Card>
      </div>
    </div>
  );
}

// -- postings --------------------------------------------------------------------------------------

function Postings({ promoteFit }: { promoteFit: number }) {
  const [text, setText] = useState("");
  const [filter, setFilter] = useState<MarketFilter>({ q: "", decision: "", relevant: false, sort: "new" });
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState<MarketRow | null>(null);
  useEffect(() => {
    const timer = setTimeout(() => setFilter((f) => (f.q === text ? f : { ...f, q: text })), 300);
    return () => clearTimeout(timer);
  }, [text]);
  useEffect(() => setOffset(0), [filter]);
  const rows = useQuery(marketPostingsQuery(filter, promoteFit, offset));
  return (
    <section className="space-y-3">
      <SearchInput value={text} onChange={setText} placeholder="Search title, company, place or skill…" />
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <Segmented
          size="sm"
          label="Decision"
          value={filter.decision || "all"}
          onChange={(v) => setFilter({ ...filter, decision: v === "all" ? "" : v })}
          options={[
            { id: "all", label: "All" },
            { id: "promoted", label: "In the job search" },
            { id: "none", label: "Not promoted" },
            { id: "rejected", label: "Rejected" },
          ]}
        />
        <Segmented
          size="sm"
          label="Sort"
          value={filter.sort}
          onChange={(v) => setFilter({ ...filter, sort: v })}
          options={[
            { id: "new", label: "Newest" },
            { id: "fit", label: "Best fit" },
          ]}
        />
        <label className="flex items-center gap-2 text-slate-600 dark:text-slate-300">
          <input type="checkbox" checked={filter.relevant} onChange={(e) => setFilter({ ...filter, relevant: e.target.checked })} />
          fit ≥ {promoteFit} and reachable
        </label>
        {rows.data && <span className="text-slate-500">{num(rows.data.total)} postings</span>}
      </div>
      {!rows.data ? (
        <QueryState query={rows} what="the postings" />
      ) : (
        <>
          <ul className="divide-y divide-slate-200 dark:divide-slate-800">
            {rows.data.rows.map((r) => (
              <PostingLine key={r.key} row={r} onOpen={() => setOpen(r)} />
            ))}
          </ul>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - MARKET_PAGE))}>
              Previous
            </Button>
            <Button
              size="sm"
              variant="secondary"
              disabled={offset + MARKET_PAGE >= rows.data.total}
              onClick={() => setOffset(offset + MARKET_PAGE)}
            >
              Next
            </Button>
          </div>
        </>
      )}
      {open && <PostingDrawer row={open} onClose={() => setOpen(null)} />}
    </section>
  );
}

function DecisionBadge({ row }: { row: MarketRow }) {
  if (row.decision === "rejected") return <Badge tone="neutral">rejected</Badge>;
  if (!row.decision) return null;
  if (row.duplicateOf) return <Badge tone="neutral" title={`Duplicate of ${row.duplicateOf}`}>also on the curated board</Badge>;
  return <Badge tone="accent">{row.decision === "manual" ? "added by you" : "in the job search"}</Badge>;
}

function PostingLine({ row, onOpen }: { row: MarketRow; onOpen: () => void }) {
  return (
    <li>
      <button type="button" onClick={onOpen} className="w-full space-y-1 py-2 text-left hover:bg-slate-50 dark:hover:bg-slate-800/50">
        <div className="flex flex-wrap items-baseline gap-2">
          <span className="font-medium">{row.title}</span>
          <DecisionBadge row={row} />
          {row.fit !== null && (
            <Badge tone={row.reach ? "ok" : "neutral"} title={row.reach ? "Reachable" : "Not near a home"}>
              fit {row.fit}
              {row.profile ? ` · ${row.profile}` : ""}
            </Badge>
          )}
        </div>
        <div className="flex flex-wrap gap-x-3 text-xs text-slate-500 dark:text-slate-400">
          <span>{row.company}</span>
          {row.agency && (
            <span className="inline-flex items-center gap-1">
              <Users className="size-3" /> agency
            </span>
          )}
          <span>{row.cities.join(", ")}</span>
          {row.homeOffice && (
            <span className="inline-flex items-center gap-1">
              <Home className="size-3" /> home office
            </span>
          )}
          {row.jobLevel && <span>{row.jobLevel}</span>}
          {row.salaryYear && <span>from {euro(row.salaryYear)} / year</span>}
          <span>{ago(row.datePosted ?? row.firstSeen)}</span>
          <span>{row.sourceLabel}</span>
        </div>
      </button>
    </li>
  );
}

function PostingDrawer({ row, onClose }: { row: MarketRow; onClose: () => void }) {
  const detail = useQuery(marketPostingQuery(row.source, row.id));
  const client = useQueryClient();
  const mutation = useMutation({
    mutationFn: (d: "manual" | "rejected" | null) => decide(row.source, row.id, d),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["market"] });
      client.invalidateQueries({ queryKey: ["jobsearch"] });
    },
  });
  const d = detail.data;
  const decision = d?.decision ?? row.decision;
  return (
    <Drawer label="Market posting" onClose={onClose}>
      <div className="space-y-4">
        <h2 className="text-lg font-semibold">{row.title}</h2>
        <div className="flex flex-wrap gap-2">
          {decision !== "manual" && decision !== "auto" && (
            <Button size="sm" variant="primary" icon={Check} onClick={() => mutation.mutate("manual")} disabled={mutation.isPending}>
              Add to the job search
            </Button>
          )}
          {decision !== "rejected" && (
            <Button size="sm" variant="secondary" icon={X} onClick={() => mutation.mutate("rejected")} disabled={mutation.isPending}>
              Reject
            </Button>
          )}
          {decision && (
            <Button size="sm" variant="ghost" icon={Undo2} onClick={() => mutation.mutate(null)} disabled={mutation.isPending}>
              Leave it to the rules
            </Button>
          )}
          {d && (
            <a className="inline-flex items-center gap-1 text-sm text-accent-700 hover:underline dark:text-accent-300" href={d.posting.url} target="_blank" rel="noopener noreferrer">
              <ExternalLink className="size-4" /> Open on {row.sourceLabel}
            </a>
          )}
        </div>
        {mutation.data && (
          <p className="text-xs text-slate-500">
            Saved{mutation.data.added ? " – now in the job search" : ""}
            {mutation.data.gone ? " – removed from the job search" : ""}.
          </p>
        )}
        {!d ? (
          <QueryState query={detail} what="the posting" />
        ) : (
          <>
            <div className="text-sm text-slate-600 dark:text-slate-300">
              {d.company} · {d.cities.join(", ")}
              {d.fit !== null && ` · fit ${d.fit}${d.profile ? ` (${d.profile})` : ""}${d.reach ? "" : ", not near a home"}`}
            </div>
            {d.skills.length > 0 && (
              <div className="flex flex-wrap gap-1">
                {d.skills.map((s) => (
                  <Badge key={s}>{s}</Badge>
                ))}
              </div>
            )}
            <div className="prose prose-sm max-w-none dark:prose-invert">
              <Markdown remarkPlugins={[remarkGfm]}>{d.posting.description}</Markdown>
            </div>
          </>
        )}
      </div>
    </Drawer>
  );
}
