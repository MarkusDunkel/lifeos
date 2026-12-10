import { useQuery } from "@tanstack/react-query";
import { Radio } from "lucide-react";
import { useState } from "react";
import {
  Badge,
  Button,
  Dialog,
  Notice,
  QueryState,
  SectionTitle,
  Select,
} from "../../components/ui";
import type { Tone } from "../../components/ui";
import { formatAgo } from "../../lib/time";
import { runQuery, runsQuery } from "./api";
import type { AgentId, RunSummary, RunView, Status, StepAgent } from "./api";
import { Block } from "./Block";
import { AGENT_LABEL, agentLabel, circleAt, layout, MIDDLE, RING, shownStep, stepLabel } from "./circle";
import type { Picture } from "./circle";
import { ContractChip } from "./ContractChip";
import { blockDef, definitionsQuery } from "./definitions";
import { RingGraph } from "./Graph";
import { BlockPanel, ContractDetails } from "./Panel";
import type { RoomSearch } from "./RoomPage";
import { STATUS_STYLE } from "./status";

export const CIRCLE = "applications-circle";

const OUTCOME: Record<RunSummary["outcome"], { label: string; tone: Tone }> = {
  running: { label: "running", tone: "accent" },
  passed: { label: "accepted", tone: "ok" },
  red: { label: "stopped with open findings", tone: "error" },
  error: { label: "broken", tone: "error" },
  blocked: { label: "waiting for you", tone: "warn" },
  superseded: { label: "replaced by a newer run", tone: "neutral" },
};
const REVISED = { label: "revised once", tone: "ok" as Tone };

/** How a run ended; a run the reviewer sent back once and that then passed is "revised once". */
const outcomeOf = (run: RunSummary) =>
  run.outcome === "passed" && run.stopReason.startsWith("revised")
    ? REVISED
    : (OUTCOME[run.outcome] ?? OUTCOME.running);

/** The application circle as a window of its own: one run, live or as it was after any step. */
export function CircleModal({
  search,
  onSearch,
}: {
  search: RoomSearch;
  onSearch: (next: RoomSearch) => void;
}) {
  const close = () => onSearch({});
  const pick = (run: number) => onSearch({ process: CIRCLE, run });
  const def = blockDef(useQuery(definitionsQuery).data, CIRCLE);
  return (
    <Dialog title={def?.label ?? "Application circle"} full onClose={close}>
      {def?.summary && (
        <p className="-mt-2 text-sm text-slate-500">
          {def.summary}{" "}
          {search.run && (
            <button
              type="button"
              className="underline"
              onClick={() => onSearch({ process: CIRCLE, run: search.run, step: search.step, block: CIRCLE })}
            >
              About this block
            </button>
          )}
        </p>
      )}
      {search.run ? (
        <RunWindow
          number={search.run}
          search={search}
          onSearch={onSearch}
          onPick={pick}
        />
      ) : (
        <RunPicker onPick={pick} />
      )}
    </Dialog>
  );
}

function RunWindow({
  number,
  search,
  onSearch,
  onPick,
}: {
  number: number;
  search: RoomSearch;
  onSearch: (next: RoomSearch) => void;
  onPick: (run: number) => void;
}) {
  const query = useQuery(runQuery(number, search.step));
  const [choosing, setChoosing] = useState(false);
  if (query.error && !query.data) {
    return (
      <div className="space-y-4">
        <Notice tone="warn">
          Run {number} does not exist. Pick one of these:
        </Notice>
        <RunPicker onPick={onPick} />
      </div>
    );
  }
  const view = query.data;
  if (!view) return <QueryState query={query} what="the run" />;
  const at = shownStep(search.step, view.lastStep);
  const following = search.step === undefined;
  const go = (next: Partial<RoomSearch>) =>
    onSearch({
      process: CIRCLE,
      run: number,
      step: search.step,
      contract: search.contract,
      block: search.block,
      ...next,
    });
  const outcome = outcomeOf(view.run);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <div className="min-w-0">
          <div className="truncate text-base font-semibold">
            {view.subject.company || `Ticket #${view.subject.ticket}`}
          </div>
          <div className="truncate text-sm text-slate-500">
            {view.subject.position} · ticket #{view.subject.ticket}
          </div>
        </div>
        <Badge tone={outcome.tone}>
          Run {view.run.number} · {outcome.label}
        </Badge>
        {view.run.stopReason &&
          view.run.stopReason !== "accepted" &&
          outcome !== REVISED && (
            <span className="text-xs text-slate-500">
              {view.run.stopReason}
            </span>
          )}
        <span className="ml-auto text-xs text-slate-500">
          {view.tokens.toLocaleString("en")} tokens ·{" "}
          {view.run.costEur.toFixed(2)} € at list price · started{" "}
          {formatAgo(view.run.started)}
        </span>
        <Button size="sm" onClick={() => setChoosing((v) => !v)}>
          {choosing ? "Back to the run" : "Other runs"}
        </Button>
      </div>
      {choosing ? (
        <RunPicker
          ticket={view.subject.ticket}
          current={number}
          onPick={(run) => (setChoosing(false), onPick(run))}
        />
      ) : (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_24rem]">
          <div className="space-y-3">
            <CirclePicture
              view={view}
              at={at}
              search={search}
              onContract={(contract) => go({ contract, block: undefined })}
              onBlock={(block) => go({ block, contract: undefined })}
            />
            <Timeline
              view={view}
              at={at}
              following={following}
              onStep={(step, contract) => go({ step, contract, block: undefined })}
              onLive={() => go({ step: undefined })}
            />
          </div>
          <div className="min-w-0 border-t border-slate-100 pt-4 lg:border-t-0 lg:border-l lg:pt-0 lg:pl-5 dark:border-slate-800">
            {search.contract ? (
              <ContractDetails
                contract={search.contract}
                ticket={view.subject.ticket}
                run={number}
                step={following ? undefined : at}
                onBack={() => go({ contract: undefined })}
                backLabel="The whole run"
              />
            ) : search.block ? (
              <BlockPanel
                block={search.block}
                states={view.contracts}
                onContract={(contract) => go({ contract, block: undefined })}
                onBack={() => go({ block: undefined })}
                backLabel="The whole run"
              />
            ) : (
              <RunSummaryPanel view={view} />
            )}
          </div>
        </div>
      )}
    </div>
  );
}

// -- the picture ---------------------------------------------------------------------------------

/**
 * The inside of the circle, drawn like the chain: its agents are blocks, and between two
 * blocks lies one contract. The contracts of the chain lead in and out.
 */
function CirclePicture({
  view,
  at,
  search,
  onContract,
  onBlock,
}: {
  view: RunView;
  at: number;
  search: RoomSearch;
  onContract: (contract: string) => void;
  onBlock: (block: string) => void;
}) {
  const defs = useQuery(definitionsQuery).data;
  const ring = view.ring?.length ? view.ring : RING;
  const middle = view.center?.length ? view.center : MIDDLE;
  const picture: Picture = circleAt(view.steps, at, ring);
  const working = view.working && view.working.step <= at ? view.working.agent : null;
  const status = (contract: string): Status => view.contracts[contract]?.status ?? "grey";
  const contracts = defs?.contracts ?? [];
  const drawn = layout(
    ring,
    middle,
    contracts.filter((c) => c.parent === CIRCLE),
    { process: CIRCLE, chain: contracts.filter((c) => !c.parent) },
  );
  const count = (id: string): number | undefined =>
    id === "manager" ? picture.judged : id === "reader" ? picture.read : picture.counts[id as AgentId];
  return (
    <RingGraph
      label="The application circle"
      places={drawn.at}
      edges={drawn.edges}
      status={(edge) => status(edge.contract)}
      block={(id) => {
        const outside = id === drawn.entry || id === drawn.exit;
        return (
          <Block
            id={id}
            label={outside ? undefined : agentLabel(id as StepAgent, ring)}
            compact
            status={outside ? "grey" : status(id)}
            count={outside ? undefined : count(id)}
            working={working === id}
            selected={search.block === id}
            note={working === id ? `step ${view.working?.step}` : outside ? undefined : view.contracts[id]?.note || undefined}
            onOpen={() => onBlock(id)}
          />
        );
      }}
      chip={(edge) => (
        <ContractChip
          id={edge.contract}
          label={agentLabel(edge.contract as StepAgent, ring)}
          status={status(edge.contract)}
          compact
          selected={search.contract === edge.contract}
          onOpen={() => onContract(edge.contract)}
        />
      )}
      footer={
        working ? (
          <>
            {agentLabel(working, ring)} is working · {view.tokens.toLocaleString("en")} tokens so far
          </>
        ) : undefined
      }
    />
  );
}

// -- the timeline ----------------------------------------------------------------------------------

function Timeline({
  view,
  at,
  following,
  onStep,
  onLive,
}: {
  view: RunView;
  at: number;
  following: boolean;
  onStep: (step: number, contract: StepAgent | undefined) => void;
  onLive: () => void;
}) {
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-1.5">
        {view.steps.map((step) => {
          const style = STATUS_STYLE[step.status];
          const on = step.step === at;
          return (
            <button
              key={step.step}
              type="button"
              onClick={() => onStep(step.step, step.agent)}
              title={
                step.decision ||
                step.problems.join("; ") ||
                (step.rework ? "rework" : "")
              }
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs transition ${on ? "border-accent-500 bg-accent-50 text-accent-900 dark:bg-accent-950/40 dark:text-accent-100" : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"}`}
            >
              <span className={`size-2 rounded-full ${style.dot}`} />
              {stepLabel(step, view.ring?.length ? view.ring : RING)}
              {step.retries > 0 && (
                <span className="text-slate-400">↻{step.retries}</span>
              )}
            </button>
          );
        })}
        {!view.steps.length && (
          <span className="text-sm text-slate-500">No step yet.</span>
        )}
      </div>
      <div className="flex items-center gap-3">
        <input
          type="range"
          min={0}
          max={Math.max(view.lastStep, 1)}
          value={at}
          onChange={(e) => onStep(Number(e.target.value), undefined)}
          aria-label="Step shown"
          className="min-w-0 flex-1 accent-accent-600"
        />
        <span className="w-28 shrink-0 text-right text-xs text-slate-500">
          step {at} of {view.lastStep}
        </span>
        <Button
          size="sm"
          icon={Radio}
          variant={following ? "primary" : "secondary"}
          onClick={onLive}
          title="Follow the run as it goes on"
        >
          {view.live ? "Live" : "Latest"}
        </Button>
      </div>
      {!following && (
        <p className="text-xs text-slate-500">
          The view is frozen after step {at}: contracts are shown as they were
          then.
        </p>
      )}
    </div>
  );
}

// -- the run as a whole ----------------------------------------------------------------------------

function RunSummaryPanel({ view }: { view: RunView }) {
  const decision = view.decisions[view.decisions.length - 1];
  const ring = view.ring?.length ? view.ring : RING;
  const reader = (view.center ?? MIDDLE).includes("reader");
  const sent = view.rounds.some((r) => r.quality != null);
  const middle = agentLabel("manager", ring);
  return (
    <div className="space-y-4 text-sm">
      <p className="text-slate-500">
        Click a block to read what it does and its prompt, a contract to see
        how it stands, a step to see the run as it was then.
      </p>
      {view.working && (
        <Notice tone="accent">
          {agentLabel(view.working.agent, ring)} is working on step{" "}
          {view.working.step} since{" "}
          {formatAgo(view.working.started).replace(" ago", "")}.
        </Notice>
      )}
      {decision && (
        <div>
          <SectionTitle>{middle}'s last decision</SectionTitle>
          <p>{decision.decision}</p>
        </div>
      )}
      {view.rounds.length > 0 && (
        <div>
          <SectionTitle hint="Scores of 5; from 4 on an agent's work is good enough to send. Invite: would the person who hires invite? Sent: as good as your sent applications.">
            Rounds
          </SectionTitle>
          <table className="w-full text-left text-xs">
            <thead className="text-slate-500">
              <tr>
                <th className="py-1 font-medium">Round</th>
                {ring.map((a) => (
                  <th key={a} className="py-1 font-medium">
                    {AGENT_LABEL[a]}
                  </th>
                ))}
                <th className="py-1 font-medium">
                  {reader ? "Reader" : sent ? "Invite" : "Interview"}
                </th>
                {sent && <th className="py-1 font-medium">Sent</th>}
              </tr>
            </thead>
            <tbody>
              {view.rounds.map((round) => (
                <tr
                  key={round.step}
                  className="border-t border-slate-100 dark:border-slate-800"
                >
                  <td className="py-1.5">{round.round}</td>
                  {ring.map((a) => (
                    <td
                      key={a}
                      className={`py-1.5 ${(round.scores[a] ?? 5) < 4 ? "font-semibold text-red-600" : ""}`}
                    >
                      {round.scores[a] ?? "–"}
                    </td>
                  ))}
                  <td
                    className={`py-1.5 ${(round.interview ?? 5) < 4 ? "font-semibold text-red-600" : ""}`}
                  >
                    {round.interview ?? "–"}
                  </td>
                  {sent && (
                    <td
                      className={`py-1.5 ${(round.quality ?? 5) < 4 ? "font-semibold text-red-600" : ""}`}
                    >
                      {round.quality ?? "–"}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
          {view.rounds[view.rounds.length - 1]?.summary && (
            <p className="mt-2 text-slate-600 dark:text-slate-300">
              {view.rounds[view.rounds.length - 1]?.summary}
            </p>
          )}
        </div>
      )}
      {!view.live && (
        <div>
          <SectionTitle>What came of it</SectionTitle>
          <p className="text-slate-600 dark:text-slate-300">
            {view.run.sent ? "This application was sent." : "Not sent yet."}{" "}
            {view.run.comments > 0
              ? `The order had ${view.run.comments} comment(s) of yours.`
              : "A first draft, without comments of yours."}
          </p>
        </div>
      )}
    </div>
  );
}

// -- choosing a run --------------------------------------------------------------------------------

function RunPicker({
  ticket,
  current,
  onPick,
}: {
  ticket?: number;
  current?: number;
  onPick: (run: number) => void;
}) {
  const [scope, setScope] = useState<"all" | "this">(ticket ? "this" : "all");
  const query = useQuery(runsQuery(scope === "this" ? ticket : undefined));
  if (!query.data) return <QueryState query={query} what="the runs" />;
  const runs = query.data.items;
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <SectionTitle>Runs, newest first</SectionTitle>
        {ticket && (
          <Select
            value={scope}
            onChange={(e) => setScope(e.target.value as "all" | "this")}
            className="ml-auto w-auto"
            aria-label="Which runs"
          >
            <option value="this">Only this application</option>
            <option value="all">All applications</option>
          </Select>
        )}
      </div>
      {!runs.length && (
        <p className="text-sm text-slate-500">
          The circle has not run yet. It starts when a ticket is moved to
          Active.
        </p>
      )}
      <ul className="space-y-1.5">
        {runs.map((run) => {
          const outcome = outcomeOf(run);
          const bad = run.outcome === "red" || run.outcome === "error";
          return (
            <li key={run.number}>
              <button
                type="button"
                onClick={() => onPick(run.number)}
                className={`flex w-full flex-wrap items-center gap-2 rounded-lg border px-3 py-2 text-left text-sm transition hover:shadow-sm ${run.number === current ? "border-accent-400" : bad ? "border-red-300 bg-red-50 dark:border-red-900 dark:bg-red-950/30" : "border-slate-200 dark:border-slate-800"}`}
              >
                <span className="font-medium">Run {run.number}</span>
                <span className="min-w-0 flex-1 truncate text-slate-600 dark:text-slate-300">
                  {run.company || `Ticket #${run.ticket}`} · #{run.ticket}
                </span>
                <Badge tone={outcome.tone}>{outcome.label}</Badge>
                {run.interview != null && (
                  <span className="text-xs text-slate-500">
                    invite {run.interview}/5
                  </span>
                )}
                <span className="text-xs text-slate-400">
                  {formatAgo(run.started)}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
