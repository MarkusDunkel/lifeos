import { useQuery } from "@tanstack/react-query";
import { Bot, Briefcase, ChevronDown, ChevronRight, ExternalLink } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";
import { Badge, Button, Card, Loading, Page, PageHeader, SearchInput, Select, Tabs } from "../../components/ui";
import {
  fitOptionsQuery,
  jobsearchStatusQuery,
  matcherQuery,
  PAGE_SIZE,
  type PostingRow,
  type PostingsFilter,
  postingsQuery,
  recommendationsQuery,
} from "./api";
import { AmsView } from "./Ams";
import { referralsQuery } from "./amsApi";
import { DashboardView } from "./Dashboard";
import { ago, formatEmployment, formatSalary } from "./format";
import { Badges, PostingDetails } from "./posting";
import { RecommendationsView } from "./Recommendations";
import { ScenarioSelect, ScenariosButton } from "./Scenarios";

const PERIODS: [string, number | null][] = [
  ["any time", null],
  ["last day", 1],
  ["last 7 days", 7],
  ["last 30 days", 30],
];

// the map library is heavy: loaded when the tab is opened
const MapView = lazy(() => import("./MapView"));

export type JobsView = "recommendations" | "ams" | "catalogue" | "map" | "dashboard";

export function JobsPage({ view = "recommendations", onView }: { view?: JobsView; onView?: (view: JobsView) => void }) {
  const open = useQuery(recommendationsQuery).data?.open.length;
  const assigned = useQuery(referralsQuery).data?.open;
  return (
    <Page width="lg">
      <PageHeader
        icon={Briefcase}
        title="Jobs"
        actions={<ScenariosButton />}
        subtitle={
          <>
            Every job board feeds one catalogue. The AI looks at the best postings of each board (a quota per board,
            boards are never ranked against each other) and recommends where to apply – you say yes or no, and it learns
            from your answer.
          </>
        }
      />
      <Tabs
        value={view}
        onChange={(v: JobsView) => onView?.(v)}
        tabs={[
          { id: "recommendations", label: "Recommendations", count: open || undefined },
          { id: "ams", label: "AMS", count: assigned || undefined },
          { id: "catalogue", label: "Catalogue" },
          { id: "map", label: "Map" },
          { id: "dashboard", label: "Dashboard" },
        ]}
      />
      {view === "dashboard" ? (
        <DashboardView />
      ) : view === "ams" ? (
        <AmsView />
      ) : view === "catalogue" ? (
        <Catalogue />
      ) : view === "map" ? (
        <Suspense fallback={<Loading />}>
          <MapView />
        </Suspense>
      ) : (
        <RecommendationsView />
      )}
    </Page>
  );
}

function Catalogue() {
  const [text, setText] = useState("");
  const [filter, setFilter] = useState<PostingsFilter>({
    q: "",
    source: "",
    verdict: "",
    duplicates: false,
    gone: false,
    applied: false,
    days: null,
    sort: "new",
    profile: "",
    scenario: "",
    reach: false,
    passed: false,
    recommended: false,
  });
  const options = useQuery(fitOptionsQuery);
  const [pages, setPages] = useState(1);

  // Search after a short pause in typing; any filter change starts at the first page.
  useEffect(() => {
    const timer = setTimeout(() => setFilter((f) => (f.q === text ? f : { ...f, q: text })), 300);
    return () => clearTimeout(timer);
  }, [text]);
  useEffect(() => setPages(1), [filter]);

  const check = (key: "reach" | "passed" | "applied" | "duplicates" | "gone", label: string, title?: string) => (
    <label className="flex items-center gap-2" title={title}>
      <input type="checkbox" checked={filter[key]} onChange={(e) => setFilter({ ...filter, [key]: e.target.checked })} />
      {label}
    </label>
  );
  const sorted = filter.sort !== "new" && !filter.source && (options.data?.sources.length ?? 0) > 1;
  return (
    <>
      <SourcesCard />
      <section className="space-y-3">
        <SearchInput value={text} onChange={setText} placeholder="Search title, company, place or technology…" />
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-slate-600 dark:text-slate-300">
          <label className="flex items-center gap-2">
            Source
            <Select value={filter.source} onChange={(e) => setFilter({ ...filter, source: e.target.value })}>
              <option value="">all</option>
              {options.data?.sources.map((s) => (
                <option key={s.name} value={s.name}>
                  {s.label}
                </option>
              ))}
            </Select>
          </label>
          <label className="flex items-center gap-2">
            New
            <Select value={filter.days ?? ""} onChange={(e) => setFilter({ ...filter, days: e.target.value ? Number(e.target.value) : null })}>
              {PERIODS.map(([label, days]) => (
                <option key={label} value={days ?? ""}>
                  {label}
                </option>
              ))}
            </Select>
          </label>
          <label className="flex items-center gap-2">
            Sort
            <Select value={filter.sort} onChange={(e) => setFilter({ ...filter, sort: e.target.value as PostingsFilter["sort"] })}>
              <option value="new">newest first</option>
              <option value="match">AI recommendation</option>
              <option value="fit">best prefilter fit</option>
            </Select>
          </label>
          <label className="flex items-center gap-2">
            Profile
            <Select value={filter.profile} onChange={(e) => setFilter({ ...filter, profile: e.target.value })}>
              <option value="">any</option>
              {options.data?.profiles.map((p) => (
                <option key={p.slug} value={p.slug}>
                  {p.title}
                </option>
              ))}
            </Select>
          </label>
          <ScenarioSelect value={filter.scenario} onChange={(scenario) => setFilter({ ...filter, scenario })} />
          <label className="flex items-center gap-2">
            AI says
            <Select value={filter.verdict} onChange={(e) => setFilter({ ...filter, verdict: e.target.value as PostingsFilter["verdict"] })}>
              <option value="">anything</option>
              <option value="apply">apply</option>
              <option value="maybe">maybe</option>
              <option value="no">no</option>
              <option value="none">not assessed</option>
            </Select>
          </label>
          {check("reach", "Reachable", "One of your living scenarios holds for the posting")}
          {check("passed", "Passes the prefilter", "Reachable and a fit of at least the pass mark of its source")}
          {check("applied", "In application")}
          {check("duplicates", "Show duplicates")}
          {check("gone", "Show offline postings")}
        </div>
        {sorted && (
          <p className="text-xs text-slate-500">
            Sorted within each job board, one board after the other: boards publish differently, so their scores are not
            compared. Pick a source to see one ranking.
          </p>
        )}
        <Results filter={filter} pages={pages} onMore={() => setPages(pages + 1)} />
      </section>
    </>
  );
}

/** One line per job board: what is online, what waits, and today's share of the AI. */
function SourcesCard() {
  const status = useQuery(jobsearchStatusQuery);
  const matcher = useQuery(matcherQuery).data;
  const s = status.data;
  if (!s) return null;
  const pushed = s.sources.filter((x) => x.collect === "pc");
  return (
    <Card className="text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="flex-1 font-semibold">Job boards</h2>
        {pushed.length > 0 && <Badge tone={s.doneToday ? "ok" : "warn"}>{s.doneToday ? "PC import done today" : "PC import not run today"}</Badge>}
      </div>
      <ul className="space-y-1.5">
        {s.sources.map((x) => {
          const c = x.counts;
          const quota = matcher?.dailyLimits?.[x.name] ?? matcher?.dailyLimits?.["*"];
          return (
            <li key={x.name} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
              <span className="w-32 shrink-0 font-medium">{x.label}</span>
              <span className="text-slate-600 dark:text-slate-300">
                {c.fetched ?? 0} online
                {(c.pending ?? 0) > 0 && ` · ${c.pending} still to fetch`}
                {(c.unscored ?? 0) > 0 && ` · ${c.unscored} to score`}
                {(c.failed ?? 0) > 0 && ` · ${c.failed} failed`}
              </span>
              <span className="text-xs text-slate-500">
                {x.collect === "pc" ? "imported from your PC" : x.collect === "server" ? "collected by the server" : "not installed"}
                {x.lastRun && ` · last ${ago(x.lastRun.at)}`}
                {x.steps.length > 0 && ` · prepared: ${x.steps.join(", ").replace(/_/g, " ")}`}
              </span>
              {matcher?.configured && quota !== undefined && (
                <span className="inline-flex items-center gap-1 text-xs text-slate-500">
                  <Bot className="size-3.5" /> today {matcher.autoBySource?.[x.name] ?? 0}/{quota} assessed
                </span>
              )}
            </li>
          );
        })}
      </ul>
      {matcher?.configured && (
        <p className="text-xs text-slate-500">
          On request today: {matcher.manualToday}/{matcher.manualLimit}
          {matcher.queued ? ` · ${matcher.queued} waiting` : ""} · quotas per board are set in agents/job-matcher.md
        </p>
      )}
    </Card>
  );
}

function Results({ filter, pages, onMore }: { filter: PostingsFilter; pages: number; onMore: () => void }) {
  const offsets = Array.from({ length: pages }, (_, i) => i * PAGE_SIZE);
  const first = useQuery(postingsQuery(filter, 0));
  const total = first.data?.total ?? 0;
  if (first.error) return <p className="text-sm text-red-600">{first.error.message}</p>;
  if (!first.data) return <Loading />;
  return (
    <>
      <p className="text-sm text-slate-500">
        {total} posting{total === 1 ? "" : "s"}
      </p>
      {total > 0 && (
        <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200 dark:divide-slate-800 dark:border-slate-800">
          {offsets.map((offset) => (
            <ResultPage key={offset} filter={filter} offset={offset} />
          ))}
        </ul>
      )}
      {pages * PAGE_SIZE < total && <Button onClick={onMore}>Show more</Button>}
    </>
  );
}

function ResultPage({ filter, offset }: { filter: PostingsFilter; offset: number }) {
  const page = useQuery(postingsQuery(filter, offset));
  return <>{page.data?.items.map((row) => <PostingItem key={row.key} row={row} />)}</>;
}

function PostingItem({ row }: { row: PostingRow }) {
  const [open, setOpen] = useState(false);
  const facts = [row.place, formatSalary(row.salary), formatEmployment(row.employment_type)].filter(Boolean);
  return (
    <li className="px-4 py-3 text-sm">
      <div className="flex items-start gap-2">
        <button
          className="mt-0.5 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
          onClick={() => setOpen(!open)}
          aria-label={open ? "Hide details" : "Show details"}
          aria-expanded={open}
        >
          {open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
        </button>
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-baseline gap-2">
            <button className="text-left font-medium hover:underline" onClick={() => setOpen(!open)}>
              {row.title}
            </button>
            <Badges row={row} />
          </div>
          <div className="text-slate-600 dark:text-slate-300">
            {row.company}
            {facts.length > 0 && <span className="text-slate-500"> · {facts.join(" · ")}</span>}
          </div>
          {row.skills.length > 0 && (
            <div className="flex flex-wrap gap-1">
              {row.skills.slice(0, 14).map((skill) => (
                <span key={skill} className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                  {skill}
                </span>
              ))}
            </div>
          )}
        </div>
        <div className="shrink-0 text-right text-xs text-slate-400">
          <div>{ago(row.firstSeen)}</div>
          <a href={row.url} target="_blank" rel="noopener noreferrer" className="inline-flex text-slate-400 hover:text-accent-600" aria-label="Open the posting">
            <ExternalLink className="size-4" />
          </a>
        </div>
      </div>
      {open && (
        <div className="mt-3 pl-6">
          <PostingDetails postingKey={row.key} />
        </div>
      )}
    </li>
  );
}
