import type { AgentId, CenterId, Step, StepAgent } from "./api";

/** The agents in the order they work, clockwise around the middle (the current circle). */
export const RING: AgentId[] = ["research", "writer"];
/** Who sits in the middle: the reviewer judges the draft and sends it back once, or not. */
export const MIDDLE: CenterId[] = ["manager"];

export const AGENT_LABEL: Record<StepAgent, string> = {
  research: "Research",
  writer: "Writer",
  editor: "Editor",
  reader: "Reader",
  manager: "Reviewer",
  // the earlier circles (until 2026-12-08), for their runs
  strategy: "Strategy",
  cv: "CV",
  letter: "Cover letter",
};

/** Where things are in the picture (a 600 × 420 canvas, the middle in the centre). */
export const CENTER = { x: 300, y: 210 };
export const RADIUS = 140;

/** The name of an agent; in the earlier circles the middle node was the manager. */
export function agentLabel(agent: StepAgent, ring: AgentId[] = RING): string {
  if (
    agent === "manager" &&
    ring.some((a) => a === "editor" || a === "strategy")
  )
    return "Manager";
  return AGENT_LABEL[agent] ?? agent;
}

/**
 * Where an agent sits on the ring: evenly spaced, clockwise, the first one at the top left.
 * Two agents sit top left and top right (so the arrow between them passes above the middle);
 * three top left, top right and at the bottom; four in the four corners.
 */
export function position(
  agent: AgentId,
  ring: AgentId[] = RING,
): { x: number; y: number } {
  const n = Math.max(ring.length, 1);
  const index = Math.max(0, ring.indexOf(agent));
  const angle =
    n === 2 ? -150 + 120 * index : -90 - 180 / n + (360 / n) * index;
  const rad = (angle * Math.PI) / 180;
  return {
    x: CENTER.x + RADIUS * Math.cos(rad),
    y: CENTER.y + RADIUS * Math.sin(rad),
  };
}

/** Where a node of the middle sits: the manager alone in the centre, or reader and manager side by side. */
export function middlePosition(
  who: CenterId,
  middle: CenterId[] = MIDDLE,
): { x: number; y: number } {
  if (middle.length < 2) return CENTER;
  return { x: CENTER.x + (who === "reader" ? -46 : 46), y: CENTER.y };
}

export type Spoke = {
  agent: AgentId;
  direction: "to-manager" | "from-manager";
};

export type Picture = {
  /** How often each agent of the ring has worked so far. */
  counts: Partial<Record<AgentId, number>>;
  /** Arrows between neighbours that the work has passed, as ``research>writer``. */
  arcs: string[];
  /** Every spoke that was used, and the one used last (it is highlighted). */
  spokes: Spoke[];
  lastSpoke: Spoke | null;
  /** The agent the work came in at (``Active`` points to it), once the run has begun. */
  entry: AgentId | null;
  /** How often the reader read, and how often the manager judged. */
  read: number;
  judged: number;
};

const isMiddle = (agent: StepAgent): agent is CenterId =>
  agent === "reader" || agent === "manager";

/**
 * The picture of the circle after step ``at``: only what really happened is drawn. An arrow
 * between two agents appears once the work went from one to the next; a spoke appears when
 * work went to the middle (the reader, or the manager in the earlier circle) or came back
 * from the manager.
 */
export function circleAt(
  steps: Step[],
  at: number,
  ring: AgentId[] = RING,
): Picture {
  const seen = steps
    .filter((s) => s.step <= at)
    .sort((a, b) => a.step - b.step);
  const counts: Partial<Record<AgentId, number>> = Object.fromEntries(
    ring.map((a) => [a, 0]),
  );
  const arcs = new Set<string>();
  const spokes: Spoke[] = [];
  let entry: AgentId | null = null;
  let read = 0;
  let judged = 0;
  seen.forEach((step, i) => {
    const before = seen[i - 1];
    const agent = step.agent;
    if (!isMiddle(agent)) {
      counts[agent] = (counts[agent] ?? 0) + 1;
      entry ??= agent;
      if (before && !isMiddle(before.agent))
        arcs.add(`${before.agent}>${agent}`);
      else if (before) spokes.push({ agent, direction: "from-manager" });
      return;
    }
    if (agent === "reader") read += 1;
    else if (step.step > 0) judged += 1; // step 0 is the manager routing the owner's comments
    if (before && !isMiddle(before.agent))
      spokes.push({ agent: before.agent, direction: "to-manager" });
  });
  return {
    counts,
    arcs: [...arcs],
    spokes,
    lastSpoke: spokes[spokes.length - 1] ?? null,
    entry,
    read,
    judged,
  };
}

/** "1 Research · 2 Writer · …": the label of a step in the timeline. */
export function stepLabel(step: Step, ring: AgentId[] = RING): string {
  if (step.step === 0) return "0 Order";
  return `${step.step} ${agentLabel(step.agent, ring)}`;
}

/** The step the slider shows: the chosen one, or the last one while following live. */
export function shownStep(
  chosen: number | undefined,
  lastStep: number,
): number {
  return chosen === undefined
    ? lastStep
    : Math.max(0, Math.min(chosen, lastStep));
}
