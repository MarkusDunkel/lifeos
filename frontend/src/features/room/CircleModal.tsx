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
import {
  AGENT_LABEL,
  agentLabel,
  CENTER,
  circleAt,
  MIDDLE,
  middlePosition,
  position,
  RING,
  shownStep,
  stepLabel,
} from "./circle";
import type { Picture } from "./circle";
import { ContractDetails } from "./ContractPanel";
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
  return (
    <Dialog title="Application circle" full onClose={close}>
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
              selected={search.contract}
              onSelect={(contract) => go({ contract })}
            />
            <Timeline
              view={view}
              at={at}
              following={following}
              onStep={(step, contract) => go({ step, contract })}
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

const NODE = 38;

/** A line from one point towards another, shortened so it ends at the rim of the nodes. */
function between(
  a: { x: number; y: number },
  b: { x: number; y: number },
  gapA = NODE + 4,
  gapB = NODE + 10,
) {
  const length = Math.hypot(b.x - a.x, b.y - a.y) || 1;
  const ux = (b.x - a.x) / length;
  const uy = (b.y - a.y) / length;
  return {
    x1: a.x + ux * gapA,
    y1: a.y + uy * gapA,
    x2: b.x - ux * gapB,
    y2: b.y - uy * gapB,
  };
}

function CirclePicture({
  view,
  at,
  selected,
  onSelect,
}: {
  view: RunView;
  at: number;
  selected: string | undefined;
  onSelect: (contract: StepAgent) => void;
}) {
  const ring = view.ring?.length ? view.ring : RING;
  const middle = view.center?.length ? view.center : MIDDLE;
  const picture: Picture = circleAt(view.steps, at, ring);
  const working =
    view.working && view.working.step <= at ? view.working.agent : null;
  const status = (agent: StepAgent): Status =>
    view.contracts[agent]?.status ?? "grey";
  const entry = picture.entry ?? ring[0];
  const entryAt = position(entry, ring);
  const exitAt = position(ring[ring.length - 1], ring);
  const exitY = Math.min(exitAt.y + 62, 410);
  // the last agent on the right hands the work over on the right, past the middle
  const exitRight = exitAt.x > CENTER.x + 40;
  const done =
    !view.live && at === view.lastStep && view.run.outcome !== "error";
  const last = picture.lastSpoke;
  // the work goes to the first node of the middle (the reader) and comes back from the manager
  const small = middle.length > 1;
  const middleRadius = small ? 34 : 46;
  const inAt = middlePosition(middle[0], middle);
  const outAt = middlePosition("manager", middle);
  return (
    <svg
      viewBox="0 0 600 420"
      className="w-full rounded-xl border border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-900/40"
      role="img"
      aria-label="The application circle"
    >
      <defs>
        <marker
          id="room-arrow"
          viewBox="0 0 10 10"
          refX="9"
          refY="5"
          markerWidth="7"
          markerHeight="7"
          orient="auto-start-reverse"
        >
          <path d="M0 0 10 5 0 10z" className="fill-slate-500" />
        </marker>
        <marker
          id="room-arrow-on"
          viewBox="0 0 10 10"
          refX="9"
          refY="5"
          markerWidth="7"
          markerHeight="7"
          orient="auto-start-reverse"
        >
          <path d="M0 0 10 5 0 10z" className="fill-accent-600" />
        </marker>
      </defs>
      <circle
        cx={CENTER.x}
        cy={CENTER.y}
        r={140}
        className="fill-none stroke-slate-200 dark:stroke-slate-800"
        strokeDasharray="3 6"
      />

      {/* in: the ticket in Active; out: the ticket in In Review */}
      <text x={18} y={entryAt.y - 46} className="fill-slate-500 text-[13px]">
        Active
      </text>
      <line
        x1={22}
        y1={entryAt.y - 38}
        x2={entryAt.x - NODE - 10}
        y2={entryAt.y - 8}
        markerEnd="url(#room-arrow)"
        className={
          picture.entry
            ? "stroke-slate-500"
            : "stroke-slate-300 dark:stroke-slate-700"
        }
        strokeWidth={1.5}
      />
      <text
        x={exitRight ? 582 : 18}
        y={exitY}
        textAnchor={exitRight ? "end" : "start"}
        className={`text-[13px] ${done ? "fill-slate-600 dark:fill-slate-300" : "fill-slate-400"}`}
      >
        In Review
      </text>
      {done &&
        (exitRight ? (
          <line
            x1={exitAt.x + NODE + 4}
            y1={exitAt.y + 10}
            x2={538}
            y2={exitY - 16}
            markerEnd="url(#room-arrow)"
            className="stroke-slate-500"
            strokeWidth={1.5}
          />
        ) : (
          <line
            x1={exitAt.x - NODE - 4}
            y1={exitAt.y + 10}
            x2={62}
            y2={exitY - 16}
            markerEnd="url(#room-arrow)"
            className="stroke-slate-500"
            strokeWidth={1.5}
          />
        ))}

      {/* arrows between neighbours appear once the work has passed them */}
      {picture.arcs.map((arc) => {
        const [from, to] = arc.split(">") as [AgentId, AgentId];
        const line = between(position(from, ring), position(to, ring));
        return (
          <line
            key={arc}
            {...line}
            markerEnd="url(#room-arrow)"
            className="stroke-slate-500"
            strokeWidth={1.75}
          />
        );
      })}

      {/* spokes to and from the manager; the one used last stands out */}
      {dedupe(picture).map((spoke) => {
        const on =
          last !== null &&
          last.agent === spoke.agent &&
          last.direction === spoke.direction;
        const agentAt = position(spoke.agent, ring);
        const line =
          spoke.direction === "to-manager"
            ? between(agentAt, inAt, NODE + 4, middleRadius + 10)
            : between(outAt, agentAt, middleRadius + 4, NODE + 10);
        return (
          <line
            key={`${spoke.agent}-${spoke.direction}`}
            {...line}
            markerEnd={on ? "url(#room-arrow-on)" : "url(#room-arrow)"}
            className={on ? "stroke-accent-600" : "stroke-slate-400"}
            strokeWidth={on ? 3 : 1.25}
            strokeDasharray={on ? undefined : "4 4"}
          />
        );
      })}

      {ring.map((agent) => (
        <Node
          key={agent}
          at={position(agent, ring)}
          label={AGENT_LABEL[agent]}
          status={status(agent)}
          count={picture.counts[agent] ?? 0}
          working={working === agent}
          selected={selected === agent}
          sub={
            working === agent
              ? `step ${view.working?.step}`
              : (view.contracts[agent]?.note ?? "")
          }
          onClick={() => onSelect(agent)}
        />
      ))}
      {/* the middle: the reader hands its judgement to the manager */}
      {small && picture.read > 0 && (
        <line
          {...between(inAt, outAt, middleRadius + 2, middleRadius + 6)}
          markerEnd="url(#room-arrow)"
          className="stroke-slate-500"
          strokeWidth={1.5}
        />
      )}
      {middle.map((who) => (
        <Node
          key={who}
          at={middlePosition(who, middle)}
          radius={middleRadius}
          label={agentLabel(who, ring)}
          status={status(who)}
          count={who === "manager" ? picture.judged : picture.read}
          working={working === who}
          selected={selected === who}
          sub={working === who ? `step ${view.working?.step}` : ""}
          onClick={() => onSelect(who)}
        />
      ))}
      {working && (
        <text
          x={588}
          y={404}
          textAnchor="end"
          className="fill-sky-600 text-[12px]"
        >
          {agentLabel(working, ring)} is working ·{" "}
          {view.tokens.toLocaleString("en")} tokens so far
        </text>
      )}
    </svg>
  );
}

/** Each spoke once per direction, the last one at the end so it is drawn on top. */
function dedupe(picture: Picture) {
  const seen = new Map<string, Picture["spokes"][number]>();
  for (const spoke of picture.spokes) {
    const key = `${spoke.agent}-${spoke.direction}`;
    seen.delete(key);
    seen.set(key, spoke);
  }
  return [...seen.values()];
}

function Node({
  at,
  radius = NODE,
  label,
  status,
  count,
  working,
  selected,
  sub,
  onClick,
}: {
  at: { x: number; y: number };
  radius?: number;
  label: string;
  status: Status;
  count: number;
  working: boolean;
  selected: boolean;
  sub: string;
  onClick: () => void;
}) {
  const style = STATUS_STYLE[working ? "running" : status];
  return (
    <g
      onClick={onClick}
      className="cursor-pointer"
      role="button"
      aria-label={`${label}: ${style.label}`}
    >
      {working && (
        <circle
          cx={at.x}
          cy={at.y}
          r={radius + 8}
          fill="none"
          stroke={style.stroke}
          strokeWidth={3}
          opacity={0.5}
        >
          <animate
            attributeName="r"
            values={`${radius + 4};${radius + 14};${radius + 4}`}
            dur="1.6s"
            repeatCount="indefinite"
          />
          <animate
            attributeName="opacity"
            values="0.6;0.1;0.6"
            dur="1.6s"
            repeatCount="indefinite"
          />
        </circle>
      )}
      <circle
        cx={at.x}
        cy={at.y}
        r={radius}
        stroke={style.stroke}
        strokeWidth={selected ? 4 : 2.5}
        className="fill-white dark:fill-slate-900"
      />
      <text
        x={at.x}
        y={at.y + 1}
        textAnchor="middle"
        dominantBaseline="middle"
        className="fill-slate-800 text-[13px] font-medium dark:fill-slate-100"
      >
        {label}
      </text>
      {sub && (
        <text
          x={at.x}
          y={at.y + radius + 15}
          textAnchor="middle"
          className="fill-slate-500 text-[11px]"
        >
          {sub.length > 34 ? `${sub.slice(0, 33)}…` : sub}
        </text>
      )}
      {count > 0 && (
        <g>
          <circle
            cx={at.x + radius * 0.72}
            cy={at.y - radius * 0.72}
            r={11}
            fill={style.stroke}
          />
          <text
            x={at.x + radius * 0.72}
            y={at.y - radius * 0.72 + 1}
            textAnchor="middle"
            dominantBaseline="middle"
            className="fill-white text-[11px] font-semibold"
          >
            {count}
          </text>
        </g>
      )}
    </g>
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
        Click a node of the circle to see its contract; click a step to see the
        run as it was then.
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
