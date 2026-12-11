/**
 * The job loop: what the AI recommends, the owner's yes or no with a reason, the watch list
 * of what to apply for, and the postings the owner picked that the pipeline missed.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ChevronDown, ChevronRight, ExternalLink, Lightbulb, Send, X } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Badge, Button, Card, EmptyState, QueryState, SectionTitle } from "../../components/ui";
import { answerFinding, type Card as PostingCard, recommendationsQuery, startApplication, type WishFinding } from "./api";
import { ago, formatSalary } from "./format";
import { DecisionBar, FitBadges, PostingDetails, SourceBadge, STAGE, VerdictBadge } from "./posting";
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

function ApplyButton({ card }: { card: PostingCard }) {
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
        Apply now
      </Button>
      {apply.error && <span className="text-xs text-red-600">{apply.error.message}</span>}
    </>
  );
}

function CardView({ card, mode }: { card: PostingCard; mode: "open" | "watch" | "picked" | "no" }) {
  const [open, setOpen] = useState(false);
  const a = card.assessment;
  const facts = [card.company, card.place, formatSalary(card.salary ?? null)].filter(Boolean);
  if (card.missing) {
    return (
      <Card className="text-sm">
        <div className="flex flex-wrap items-baseline gap-2">
          <span className="font-medium">{card.title}</span>
          <SourceBadge row={card} />
          <Badge>no longer in the catalogue</Badge>
        </div>
        <div className="text-slate-600 dark:text-slate-300">{card.company}</div>
        <DecisionBar postingKey={card.key} decision={card.decision} />
      </Card>
    );
  }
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
            {card.goneAt && <Badge>offline</Badge>}
          </div>
          <div className="text-slate-600 dark:text-slate-300">{facts.join(" · ")}</div>
        </div>
        <span className="shrink-0 text-xs text-slate-400">{ago(a?.at ?? card.firstSeen)}</span>
      </div>
      {a?.summary && <p>{a.summary}</p>}
      {a && mode !== "no" && (
        <div className="grid gap-3 sm:grid-cols-3">
          <Points title="Speaks for you" items={a.strengths} tone="text-emerald-700 dark:text-emerald-400" />
          <Points title="Gaps" items={a.gaps} tone="text-amber-700 dark:text-amber-400" />
          <Points title="Red flags" items={a.redFlags} tone="text-red-700 dark:text-red-400" />
        </div>
      )}
      {a?.homeOffice && mode !== "no" && <p className="text-xs text-slate-500">Home office: {a.homeOffice}</p>}
      {mode === "picked" && !a && (
        <p className="text-xs text-slate-500">{card.queued ? "The AI assesses it within minutes." : "Not assessed yet."}</p>
      )}
      <DecisionBar postingKey={card.key} recommendation={a?.recommendation} decision={card.decision} />
      <div className="flex flex-wrap items-center gap-3">
        {(mode === "watch" || mode === "picked") && <ApplyButton card={card} />}
        <Button size="sm" variant="ghost" icon={open ? ChevronDown : ChevronRight} onClick={() => setOpen(!open)}>
          {open ? "Hide the posting" : "Read the posting"}
        </Button>
      </div>
      {open && <PostingDetails postingKey={card.key} />}
    </Card>
  );
}

function Wishes({ findings, file }: { findings: WishFinding[]; file: string }) {
  const queryClient = useQueryClient();
  const answer = useMutation({
    mutationFn: (v: { id: string; status: "accepted" | "dismissed" }) => answerFinding(v.id, v.status),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["jobsearch", "recommendations"] }),
  });
  if (findings.length === 0) return null;
  return (
    <Card>
      <SectionTitle hint={`Your reasons keep saying this, and ${file} does not state it yet. Accepted lines are written there.`}>
        <span className="inline-flex items-center gap-2">
          <Lightbulb className="size-4 text-amber-500" /> Add to your wishes?
        </span>
      </SectionTitle>
      <ul className="space-y-2 text-sm">
        {findings.map((f) => (
          <li key={f.id} className="flex flex-wrap items-center gap-2">
            <div className="min-w-0 flex-1">
              <div className="font-medium">{f.text}</div>
              <div className="text-xs text-slate-500">{f.because}</div>
            </div>
            <Button size="sm" variant="primary" icon={Check} onClick={() => answer.mutate({ id: f.id, status: "accepted" })}>
              Accept
            </Button>
            <Button size="sm" icon={X} onClick={() => answer.mutate({ id: f.id, status: "dismissed" })}>
              Dismiss
            </Button>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Group({ title, hint, children }: { title: ReactNode; hint: string; children: ReactNode }) {
  return (
    <section className="space-y-3">
      <SectionTitle hint={hint}>{title}</SectionTitle>
      {children}
    </section>
  );
}

export function RecommendationsView() {
  const recs = useQuery(recommendationsQuery);
  const [showNo, setShowNo] = useState(false);
  const [scenario, setScenario] = useState("");
  const all = recs.data;
  if (!all) return <QueryState query={recs} rows={4} what="the recommendations" />;
  const nothing = all.open.length + all.yes.length + all.picked.length + all.no.length === 0;
  if (nothing) {
    return (
      <EmptyState title="No recommendations yet">
        The AI assesses the best postings of each job board every few minutes. A posting it rates “apply” appears here for
        your review. Found a fitting posting yourself? Open it in the catalogue and click “Would have fitted”.
      </EmptyState>
    );
  }
  const mine = (cards: PostingCard[]) => (scenario ? cards.filter((c) => c.fit?.scenario === scenario) : cards);
  const r = { ...all, open: mine(all.open), yes: mine(all.yes), picked: mine(all.picked), no: mine(all.no) };
  const stages = new Map<string, number>();
  for (const c of r.picked) {
    const stage = c.decision?.diagnosis?.stage ?? "unknown";
    stages.set(stage, (stages.get(stage) ?? 0) + 1);
  }
  return (
    <div className="space-y-8">
      <Wishes findings={r.findings} file={r.wishesFile} />
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-slate-600 dark:text-slate-300">
        <ScenarioSelect value={scenario} onChange={setScenario} />
      </div>
      <Group
        title={`To review (${r.open.length})`}
        hint="The AI recommends an application. Say yes if you want to apply – it stays on your watch list, also if not right now – or no, and why."
      >
        {r.open.length === 0 && <p className="text-sm text-slate-500">Nothing waits for your answer.</p>}
        {r.open.map((c) => (
          <CardView key={c.key} card={c} mode="open" />
        ))}
      </Group>
      {r.yes.length > 0 && (
        <Group title={`Watch list (${r.yes.length})`} hint="Your yes. Start the application when you are ready; a posting that goes offline stays here as missed.">
          {r.yes.map((c) => (
            <CardView key={c.key} card={c} mode="watch" />
          ))}
        </Group>
      )}
      {r.picked.length > 0 && (
        <Group
          title={`Picked by you (${r.picked.length})`}
          hint={`Postings you found in the catalogue that the pipeline did not recommend. Where they got stuck: ${[...stages]
            .map(([s, n]) => `${STAGE[s] ?? s} ${n}`)
            .join(" · ")}.`}
        >
          {r.picked.map((c) => (
            <CardView key={c.key} card={c} mode="picked" />
          ))}
        </Group>
      )}
      {r.no.length > 0 && (
        <section className="space-y-3">
          <Button size="sm" variant="ghost" icon={showNo ? ChevronDown : ChevronRight} onClick={() => setShowNo(!showNo)}>
            Declined ({r.no.length})
          </Button>
          {showNo && r.no.map((c) => <CardView key={c.key} card={c} mode="no" />)}
        </section>
      )}
    </div>
  );
}
