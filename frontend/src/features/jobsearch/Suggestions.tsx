/**
 * What the pipeline suggests: per living scenario the best postings the AI did not rule out,
 * in the proportion of the scenarios' shares. Every night the daily picks start applications to
 * the next best ones; the owner can start one himself. Nothing is learned from either.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, ExternalLink, Send } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Badge, Button, Card, EmptyState, QueryState, SectionTitle } from "../../components/ui";
import { type ScenarioPlaces, type SuggestionCard, startApplication, suggestionsQuery } from "./api";
import { ago, formatSalary } from "./format";
import { FitBadges, PostingDetails, SourceBadge, VerdictBadge, WhyNotSuggested } from "./posting";
import { ScenarioSelect } from "./Scenarios";

export function Points({ title, items, tone }: { title: string; items: string[]; tone: string }) {
  if (items.length === 0) return null;
  return (
    <div>
      <div className={`text-xs font-medium ${tone}`}>{title}</div>
      <ul className="list-disc pl-5 text-sm">
        {items.slice(0, 4).map((i) => (
          <li key={i}>{i}</li>
        ))}
      </ul>
    </div>
  );
}

function ApplyButton({ card }: { card: SuggestionCard }) {
  const queryClient = useQueryClient();
  const apply = useMutation({
    mutationFn: () => startApplication(card.key),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["jobsearch"] }),
  });
  if (card.application) {
    return (
      <a href={card.application} target="_blank" rel="noopener noreferrer" className="text-sm text-emerald-700 hover:underline dark:text-emerald-400">
        In application – open the ticket
      </a>
    );
  }
  if (card.goneAt) return <Badge>offline – missed</Badge>;
  return (
    <>
      <Button
        size="sm"
        variant="primary"
        icon={Send}
        loading={apply.isPending}
        onClick={() => {
          if (window.confirm(`Apply to "${card.title}" at ${card.company}? This creates a ticket in the first column.`)) apply.mutate();
        }}
      >
        Start an application
      </Button>
      {apply.error && <span className="text-xs text-red-600">{apply.error.message}</span>}
    </>
  );
}

const KIND: Record<string, { label: string; title: string }> = {
  challenger: { label: "challenger", title: "An earlier version suggested it because you had not applied in this scenario for a while" },
  migrated: { label: "from the former review", title: "It waited in the former review (an AI apply or your yes)" },
};

function CardView({ card, applied = false }: { card: SuggestionCard; applied?: boolean }) {
  const [open, setOpen] = useState(false);
  const a = card.assessment;
  const facts = [card.company, card.place, formatSalary(card.salary ?? null)].filter(Boolean);
  const kind = card.suggestion ? KIND[card.suggestion.kind] : undefined;
  return (
    <Card className="text-sm">
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-baseline gap-2">
            <a href={card.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-baseline gap-1 font-medium hover:underline">
              {card.title} <ExternalLink className="size-3.5 self-center text-slate-400" />
            </a>
            <SourceBadge row={card} />
            {a && <VerdictBadge a={a} />}
            {card.fit && <FitBadges fit={card.fit} commute={card.commute} />}
            {kind && (
              <Badge tone={card.suggestion?.kind === "challenger" ? "warn" : "neutral"} title={card.suggestion?.note || kind.title}>
                {kind.label}
              </Badge>
            )}
            {card.goneAt && <Badge>offline</Badge>}
          </div>
          <div className="text-slate-600 dark:text-slate-300">{facts.join(" · ")}</div>
        </div>
        <span className="shrink-0 text-xs text-slate-400">{card.suggestion ? card.suggestion.day : ago(card.firstSeen)}</span>
      </div>
      {a?.summary && !applied && <p>{a.summary}</p>}
      {a && !applied && (
        <div className="grid gap-3 sm:grid-cols-3">
          <Points title="Speaks for you" items={a.strengths} tone="text-emerald-700 dark:text-emerald-400" />
          <Points title="Gaps" items={a.gaps} tone="text-amber-700 dark:text-amber-400" />
          <Points title="Red flags" items={a.redFlags} tone="text-red-700 dark:text-red-400" />
        </div>
      )}
      {a?.homeOffice && !applied && <p className="text-xs text-slate-500">Home office: {a.homeOffice}</p>}
      {applied && <WhyNotSuggested diagnosis={card.diagnosis} />}
      <div className="flex flex-wrap items-center gap-3">
        <ApplyButton card={card} />
        <Button size="sm" variant="ghost" icon={open ? ChevronDown : ChevronRight} onClick={() => setOpen(!open)}>
          {open ? "Hide the posting" : "Read the posting"}
        </Button>
      </div>
      {open && <PostingDetails postingKey={card.key} />}
    </Card>
  );
}

/** Per scenario: its share against what it really got among the suggestions of the last 7 days. */
function Shares({ rows }: { rows: ScenarioPlaces[] }) {
  if (rows.length === 0) return null;
  return (
    <Card>
      <SectionTitle hint="Every stage splits its places by these shares (set as share: in personal.yaml); the postings of a scenario only compete with each other.">
        Shares of the scenarios
      </SectionTitle>
      <div className="space-y-1.5 text-sm">
        {rows.map((r) => (
          <div key={r.key} className="grid grid-cols-[10rem_1fr_9rem] items-center gap-3">
            <span className="truncate">{r.label}</span>
            <div className="relative h-2.5 rounded-full bg-slate-100 dark:bg-slate-800" title={`Share ${r.share} %, got ${r.weekShare ?? 0} % in 7 days`}>
              <div className="absolute inset-y-0 left-0 rounded-full bg-accent-500" style={{ width: `${Math.min(r.weekShare ?? 0, 100)}%` }} />
              <div className="absolute inset-y-[-3px] w-0.5 bg-slate-700 dark:bg-slate-200" style={{ left: `${Math.min(r.share, 100)}%` }} />
            </div>
            <span className="text-xs tabular-nums text-slate-500">
              {r.weekShare ?? 0} % of {r.share} % · today {r.suggestedToday}
            </span>
          </div>
        ))}
      </div>
    </Card>
  );
}

function Group({ title, hint, children }: { title: ReactNode; hint?: string; children: ReactNode }) {
  return (
    <section className="space-y-3">
      <SectionTitle hint={hint}>{title}</SectionTitle>
      {children}
    </section>
  );
}

export function SuggestionsView() {
  const query = useQuery(suggestionsQuery);
  const [scenario, setScenario] = useState("");
  const data = query.data;
  if (!data) return <QueryState query={query} rows={4} what="the suggestions" />;
  if (data.open.length + data.applied.length === 0) {
    return (
      <EmptyState title="No suggestions yet">
        Every day the AI assesses the best postings of each living scenario and suggests the best of them, in the
        proportion of the scenarios' shares. They appear here.
      </EmptyState>
    );
  }
  const mine = (cards: SuggestionCard[]) => (scenario ? cards.filter((c) => (c.suggestion?.scenario ?? c.fit?.scenario) === scenario) : cards);
  const groups = new Map<string, SuggestionCard[]>();
  for (const c of mine(data.open)) {
    const label = c.suggestion?.scenarioLabel ?? c.suggestion?.scenario ?? "–";
    groups.set(label, [...(groups.get(label) ?? []), c]);
  }
  const applied = mine(data.applied);
  return (
    <div className="space-y-8">
      <Shares rows={data.scenarios} />
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-slate-600 dark:text-slate-300">
        <ScenarioSelect value={scenario} onChange={setScenario} />
        <span className="text-xs text-slate-500">
          Every night the next best "apply" postings start on their own; one you start here comes on top. A suggestion stays
          until the posting goes offline or its application starts.
        </span>
      </div>
      {groups.size === 0 && <p className="text-sm text-slate-500">No open suggestions.</p>}
      {[...groups].map(([label, cards]) => (
        <Group key={label} title={`${label} (${cards.length})`}>
          {cards.map((c) => (
            <CardView key={c.key} card={c} />
          ))}
        </Group>
      ))}
      {applied.length > 0 && (
        <Group title={`Applications started (${applied.length})`} hint="From the pool; for one the pipeline did not suggest, where it got stuck.">
          {applied.map((c) => (
            <CardView key={c.key} card={c} applied />
          ))}
        </Group>
      )}
    </div>
  );
}
