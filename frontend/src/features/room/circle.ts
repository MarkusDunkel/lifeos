import type { AgentId, Step, StepAgent } from "./api";

/** The agents in the order they work: clockwise around the manager. */
export const AGENTS: AgentId[] = ["research", "strategy", "cv", "letter"];

export const AGENT_LABEL: Record<StepAgent, string> = {
  research: "Research",
  strategy: "Strategy",
  cv: "CV",
  letter: "Cover letter",
  manager: "Manager",
};

/** Where things are in the picture (a 600 × 420 canvas, the manager in the middle). */
export const CENTER = { x: 300, y: 210 };
export const RADIUS = 140;
const ANGLE: Record<AgentId, number> = { research: -135, strategy: -45, cv: 45, letter: 135 };

export function position(agent: AgentId): { x: number; y: number } {
  const rad = (ANGLE[agent] * Math.PI) / 180;
  return { x: CENTER.x + RADIUS * Math.cos(rad), y: CENTER.y + RADIUS * Math.sin(rad) };
}

export type Spoke = { agent: AgentId; direction: "to-manager" | "from-manager" };

export type Picture = {
  /** How often each agent has worked so far. */
  counts: Record<AgentId, number>;
  /** Arrows between neighbours that the work has passed, as ``research>strategy``. */
  arcs: string[];
  /** Every spoke that was used, and the one used last (it is highlighted). */
  spokes: Spoke[];
  lastSpoke: Spoke | null;
  /** The agent the work came in at (``Active`` points to it), once the run has begun. */
  entry: AgentId | null;
  /** How often the manager judged. */
  judged: number;
};

const isAgent = (agent: StepAgent): agent is AgentId => agent !== "manager";

/**
 * The picture of the circle after step ``at``: only what really happened is drawn. An arrow
 * between two agents appears once the work went from one to the next; a spoke appears when
 * work went to the manager or came back from it.
 */
export function circleAt(steps: Step[], at: number): Picture {
  const seen = steps.filter((s) => s.step <= at).sort((a, b) => a.step - b.step);
  const counts: Record<AgentId, number> = { research: 0, strategy: 0, cv: 0, letter: 0 };
  const arcs = new Set<string>();
  const spokes: Spoke[] = [];
  let entry: AgentId | null = null;
  let judged = 0;
  seen.forEach((step, i) => {
    const before = seen[i - 1];
    if (isAgent(step.agent)) {
      counts[step.agent] += 1;
      entry ??= step.agent;
      if (before && isAgent(before.agent)) arcs.add(`${before.agent}>${step.agent}`);
      else if (before) spokes.push({ agent: step.agent, direction: "from-manager" });
    } else {
      if (step.step > 0) judged += 1; // step 0 is the manager routing the owner's comments
      if (before && isAgent(before.agent)) spokes.push({ agent: before.agent, direction: "to-manager" });
    }
  });
  return { counts, arcs: [...arcs], spokes, lastSpoke: spokes[spokes.length - 1] ?? null, entry, judged };
}

/** "1 Research · 2 Strategy · …": the label of a step in the timeline. */
export function stepLabel(step: Step): string {
  if (step.step === 0) return "0 Order";
  return `${step.step} ${AGENT_LABEL[step.agent]}`;
}

/** The step the slider shows: the chosen one, or the last one while following live. */
export function shownStep(chosen: number | undefined, lastStep: number): number {
  return chosen === undefined ? lastStep : Math.max(0, Math.min(chosen, lastStep));
}
