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

/** Where things are in the picture (a 760 × 520 canvas; the way in and out lie below the ring). */
export const CANVAS = { width: 760, height: 520 };
export const CENTER = { x: 380, y: 270 };
export const RADIUS = 210;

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
    n === 2 ? -145 + 110 * index : -90 - 180 / n + (360 / n) * index;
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
  return { x: CENTER.x + (who === "reader" ? -72 : 72), y: CENTER.y };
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

// -- the inside of the process as blocks and contracts ---------------------------------------------

export type Point = { x: number; y: number };

/** A contract as the picture needs it: who hands it to whom. */
export type Link = { id: string; sender: string; receiver: string };

/** One edge of the picture: the contract handed from one block to the next. */
export type Edge = {
  contract: string;
  from: string;
  to: string;
  /** The line, from rim to rim of the two blocks. */
  a: Point;
  b: Point;
  /** Where the contract's chip sits on it. */
  chip: Point;
};

export type Layout = {
  /** Every block of the picture with its centre: the ring, the middle, the way in and out. */
  at: Record<string, Point>;
  edges: Edge[];
  /** The blocks of the chain the work comes from and goes to (not part of the inside). */
  entry: string | null;
  exit: string | null;
};

/** Half the size of a block in the picture, used to end the lines at its rim. */
export const BLOCK = { w: 76, h: 30 };
const ENTRY_AT = { x: 90, y: 468 };
const EXIT_AT = { x: 670, y: 468 };

/**
 * The contracts inside a circle. When the ring is the one the vault defines, its contracts
 * say who hands over to whom. Circles from before that are drawn by their order: each agent
 * to the next, the last one to the middle, the manager back to the last one.
 */
export function innerLinks(ring: AgentId[], middle: CenterId[], contracts: Link[]): Link[] {
  const members: string[] = [...ring, ...middle];
  const defined = members.map((id) => contracts.find((c) => c.id === id && members.includes(c.receiver)));
  if (defined.every((c): c is Link => c !== undefined)) return defined;
  const links: Link[] = ring.map((agent, i) => ({ id: agent, sender: agent, receiver: ring[i + 1] ?? middle[0] ?? ring[0] }));
  middle.forEach((who, i) => {
    links.push({ id: who, sender: who, receiver: middle[i + 1] ?? ring[ring.length - 1] });
  });
  return links.filter((l) => l.receiver !== undefined && l.receiver !== l.sender);
}

/** Shorten the line between two block centres so that it ends at the rim of both. */
function clip(from: Point, to: Point, shift: Point): { a: Point; b: Point } {
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  const length = Math.hypot(dx, dy) || 1;
  const ux = dx / length;
  const uy = dy / length;
  // how far the rim of a block is from its centre in this direction, plus a little air
  const rim = Math.min(BLOCK.w / Math.max(Math.abs(ux), 1e-6), BLOCK.h / Math.max(Math.abs(uy), 1e-6)) + 6;
  const cut = Math.min(rim, length / 2 - 4);
  return {
    a: { x: from.x + ux * cut + shift.x, y: from.y + uy * cut + shift.y },
    b: { x: to.x - ux * (cut + 4) + shift.x, y: to.y - uy * (cut + 4) + shift.y },
  };
}

/**
 * The picture of a process's inside: its blocks on the ring and in the middle, one edge per
 * contract with the chip in its middle, and the two contracts of the chain that lead in
 * (to the first agent) and out (from whoever judges last). Two contracts between the same
 * pair of blocks run side by side.
 */
export function layout(
  ring: AgentId[],
  middle: CenterId[],
  contracts: Link[],
  around: { process: string; chain: Link[] },
): Layout {
  const at: Record<string, Point> = {};
  ring.forEach((agent) => (at[agent] = position(agent, ring)));
  middle.forEach((who) => (at[who] = middlePosition(who, middle)));
  const links = innerLinks(ring, middle, contracts);
  const inbound = around.chain.find((c) => c.receiver === around.process);
  const outbound = around.chain.find((c) => c.sender === around.process);
  const last = middle[middle.length - 1] ?? ring[ring.length - 1];
  const all: Link[] = [...links];
  if (inbound && ring[0]) {
    at[inbound.sender] = ENTRY_AT;
    all.unshift({ id: inbound.id, sender: inbound.sender, receiver: ring[0] });
  }
  if (outbound && last) {
    at[outbound.receiver] = EXIT_AT;
    all.push({ id: outbound.id, sender: last, receiver: outbound.receiver });
  }
  const edges = all.flatMap((link): Edge[] => {
    const from = at[link.sender];
    const to = at[link.receiver];
    if (!from || !to) return [];
    const twin = all.some((other) => other.sender === link.receiver && other.receiver === link.sender);
    const length = Math.hypot(to.x - from.x, to.y - from.y) || 1;
    // to the right of the direction of travel, so the way there and the way back do not meet
    const side = twin ? 1 : 0;
    const normal = { x: (-(to.y - from.y) / length) * side, y: ((to.x - from.x) / length) * side };
    const line = clip(from, to, { x: normal.x * 10, y: normal.y * 10 });
    const mid = { x: (from.x + to.x) / 2, y: (from.y + to.y) / 2 };
    return [
      {
        contract: link.id,
        from: link.sender,
        to: link.receiver,
        ...line,
        chip: { x: mid.x + normal.x * 30, y: mid.y + normal.y * 30 },
      },
    ];
  });
  return { at, edges, entry: inbound?.sender ?? null, exit: outbound?.receiver ?? null };
}
