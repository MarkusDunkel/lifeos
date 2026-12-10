import { describe, expect, it } from "vitest";
import type { AgentId, CenterId, Step, StepAgent } from "./api";
import {
  agentLabel,
  BLOCK,
  CANVAS,
  CENTER,
  circleAt,
  innerLinks,
  layout,
  middlePosition,
  position,
  RADIUS,
  shownStep,
  stepLabel,
} from "./circle";

const steps = (...agents: StepAgent[]): Step[] =>
  agents.map((agent, i) => ({
    step: i + 1,
    agent,
    round: 1,
    rework: false,
    started: "2026-12-01T09:00:00Z",
    ended: "2026-12-01T09:01:00Z",
    status: "green",
    problems: [],
    retries: 0,
  }));

// the circle since 2026-12-08: the reviewer sends the letter back to the writer once
const NOW = steps("research", "writer", "manager", "writer", "manager");

// the circle of the morning of 2026-12-08: the reader reads, the manager sends the work back to the editor
const R43: AgentId[] = ["research", "writer", "editor"];
const R43_MIDDLE: CenterId[] = ["reader", "manager"];
const RUN = steps(
  "research",
  "writer",
  "editor",
  "reader",
  "manager",
  "editor",
  "reader",
  "manager",
);

describe("the reviewer's circle", () => {
  it("goes from research to the writer, to the reviewer and back to the writer once", () => {
    expect(circleAt(NOW, 2).arcs).toEqual(["research>writer"]);
    expect(circleAt(NOW, 3).lastSpoke).toEqual({
      agent: "writer",
      direction: "to-manager",
    });
    const picture = circleAt(NOW, 5);
    expect(picture.spokes).toEqual([
      { agent: "writer", direction: "to-manager" },
      { agent: "writer", direction: "from-manager" },
      { agent: "writer", direction: "to-manager" },
    ]);
    expect(picture.counts).toEqual({ research: 1, writer: 2 });
    expect(picture.judged).toBe(2);
    expect(picture.read).toBe(0);
  });

  it("places the two agents top left and top right, above the reviewer in the centre", () => {
    const research = position("research");
    const writer = position("writer");
    expect(research.x).toBeLessThan(CENTER.x);
    expect(writer.x).toBeGreaterThan(CENTER.x);
    expect(research.y).toBeCloseTo(writer.y);
    // the arrow between them passes above the reviewer's node (radius 46)
    expect(CENTER.y - research.y).toBeGreaterThan(46 + 20);
    expect(
      Math.hypot(research.x - CENTER.x, research.y - CENTER.y),
    ).toBeCloseTo(RADIUS);
    expect(middlePosition("manager")).toEqual(CENTER);
  });

  it("calls the middle the reviewer, and the manager in the earlier circles", () => {
    expect(stepLabel(NOW[2])).toBe("3 Reviewer");
    expect(agentLabel("manager")).toBe("Reviewer");
    expect(agentLabel("manager", R43)).toBe("Manager");
    expect(
      agentLabel("manager", ["research", "strategy", "cv", "letter"]),
    ).toBe("Manager");
    expect(agentLabel("writer", R43)).toBe("Writer");
  });
});

describe("circleAt", () => {
  it("draws nothing before the first step", () => {
    const picture = circleAt(RUN, 0, R43);
    expect(picture.arcs).toEqual([]);
    expect(picture.entry).toBeNull();
    expect(picture.counts.research).toBe(0);
  });

  it("shows only the arrows the work has passed", () => {
    expect(circleAt(RUN, 2, R43).arcs).toEqual(["research>writer"]);
    expect(circleAt(RUN, 2, R43).entry).toBe("research");
    expect(circleAt(RUN, 3, R43).arcs).toEqual([
      "research>writer",
      "writer>editor",
    ]);
    expect(circleAt(RUN, 3, R43).spokes).toEqual([]);
  });

  it("sends the work to the reader and back from the manager", () => {
    expect(circleAt(RUN, 4, R43).lastSpoke).toEqual({
      agent: "editor",
      direction: "to-manager",
    });
    expect(circleAt(RUN, 5, R43).lastSpoke).toEqual({
      agent: "editor",
      direction: "to-manager",
    }); // the manager follows the reader
    expect(circleAt(RUN, 6, R43).lastSpoke).toEqual({
      agent: "editor",
      direction: "from-manager",
    });
    expect(circleAt(RUN, 8, R43).spokes).toHaveLength(3);
  });

  it("counts how often each agent worked, the reader read and the manager judged", () => {
    const picture = circleAt(RUN, 8, R43);
    expect(picture.counts).toEqual({ research: 1, writer: 1, editor: 2 });
    expect(picture.read).toBe(2);
    expect(picture.judged).toBe(2);
  });

  it("enters where a revision begins", () => {
    expect(circleAt(steps("editor", "reader", "manager"), 3, R43).entry).toBe(
      "editor",
    );
  });

  it("shows the routing of the owner's comments as step 0, not as a judgement", () => {
    const run = steps("manager", "editor", "reader", "manager").map((s, i) => ({
      ...s,
      step: i,
    }));
    const picture = circleAt(run, 3, R43);
    expect(picture.entry).toBe("editor");
    expect(picture.judged).toBe(1);
    expect(picture.spokes[0]).toEqual({
      agent: "editor",
      direction: "from-manager",
    });
    expect(stepLabel(run[0])).toBe("0 Order");
  });

  it("still draws a run of the earlier circle with its four agents", () => {
    const earlier: AgentId[] = ["research", "strategy", "cv", "letter"];
    const run = steps(
      "research",
      "strategy",
      "cv",
      "letter",
      "manager",
      "cv",
      "letter",
      "manager",
    );
    const picture = circleAt(run, 8, earlier);
    expect(picture.counts).toEqual({
      research: 1,
      strategy: 1,
      cv: 2,
      letter: 2,
    });
    expect(picture.read).toBe(0);
    expect(picture.lastSpoke).toEqual({
      agent: "letter",
      direction: "to-manager",
    });
  });
});

describe("the picture", () => {
  it("places three agents top left, top right and at the bottom", () => {
    const research = position("research", R43);
    const writer = position("writer", R43);
    const editor = position("editor", R43);
    expect(research.x).toBeLessThan(writer.x);
    expect(research.y).toBeCloseTo(writer.y);
    expect(editor.y).toBeGreaterThan(writer.y);
    expect(editor.x).toBeCloseTo(CENTER.x);
  });

  it("places the four agents of the earlier circle in the corners", () => {
    const ring: AgentId[] = ["research", "strategy", "cv", "letter"];
    const [research, strategy, cv, letter] = ring.map((a) => position(a, ring));
    expect(research.x).toBeLessThan(strategy.x);
    expect(research.y).toBeCloseTo(strategy.y);
    expect(cv.y).toBeGreaterThan(strategy.y);
    expect(letter.x).toBeLessThan(cv.x);
  });

  it("puts the reader left of the manager, or the manager alone in the centre", () => {
    expect(middlePosition("reader", R43_MIDDLE).x).toBeLessThan(
      middlePosition("manager", R43_MIDDLE).x,
    );
    expect(middlePosition("manager", ["manager"])).toEqual(CENTER);
  });

  it("labels a step with its number and its agent", () => {
    expect(stepLabel(RUN[1], R43)).toBe("2 Writer");
    expect(stepLabel(RUN[3], R43)).toBe("4 Reader");
    expect(stepLabel(RUN[4], R43)).toBe("5 Manager");
  });

  it("follows the last step while live and keeps a chosen step within the run", () => {
    expect(shownStep(undefined, 6)).toBe(6);
    expect(shownStep(3, 6)).toBe(3);
    expect(shownStep(12, 6)).toBe(6);
  });
});

describe("the inside as blocks and contracts", () => {
  // the contracts as the vault defines them: inside the circle, and the chain around it
  const INNER = [
    { id: "research", sender: "research", receiver: "writer" },
    { id: "writer", sender: "writer", receiver: "manager" },
    { id: "manager", sender: "manager", receiver: "writer" },
  ];
  const AROUND = {
    process: "applications-circle",
    chain: [
      { id: "C1", sender: "start", receiver: "start-writing" },
      { id: "C2", sender: "start-writing", receiver: "applications-circle" },
      { id: "C3", sender: "applications-circle", receiver: "review-and-send" },
    ],
  };
  const NOW_RING: AgentId[] = ["research", "writer"];
  const NOW_MIDDLE: CenterId[] = ["manager"];

  it("draws one edge per contract, with the chain leading in and out", () => {
    const drawn = layout(NOW_RING, NOW_MIDDLE, INNER, AROUND);
    expect(drawn.edges.map((e) => `${e.contract}:${e.from}>${e.to}`)).toEqual([
      "C2:start-writing>research",
      "research:research>writer",
      "writer:writer>manager",
      "manager:manager>writer",
      "C3:manager>review-and-send",
    ]);
    expect(drawn.entry).toBe("start-writing");
    expect(drawn.exit).toBe("review-and-send");
    expect(Object.keys(drawn.at).sort()).toEqual(["manager", "research", "review-and-send", "start-writing", "writer"]);
  });

  it("keeps everything on the canvas and the chips apart", () => {
    const drawn = layout(NOW_RING, NOW_MIDDLE, INNER, AROUND);
    for (const p of [...Object.values(drawn.at), ...drawn.edges.map((e) => e.chip)]) {
      expect(p.x).toBeGreaterThan(BLOCK.w / 2);
      expect(p.x).toBeLessThan(CANVAS.width - BLOCK.w / 2);
      expect(p.y).toBeGreaterThan(BLOCK.h / 2);
      expect(p.y).toBeLessThan(CANVAS.height - BLOCK.h / 2);
    }
    const chips = drawn.edges.map((e) => e.chip);
    chips.forEach((a, i) =>
      chips.slice(i + 1).forEach((b) => {
        expect(Math.abs(a.x - b.x) > 54 || Math.abs(a.y - b.y) > 30).toBe(true);
      }),
    );
  });

  it("runs the way to the reviewer and the way back side by side", () => {
    const drawn = layout(NOW_RING, NOW_MIDDLE, INNER, AROUND);
    const there = drawn.edges.find((e) => e.contract === "writer");
    const back = drawn.edges.find((e) => e.contract === "manager");
    expect(there && back).toBeTruthy();
    expect(Math.hypot((there?.chip.x ?? 0) - (back?.chip.x ?? 0), (there?.chip.y ?? 0) - (back?.chip.y ?? 0))).toBeCloseTo(60);
    // a single contract between two blocks lies on the straight line between them
    const notes = drawn.edges.find((e) => e.contract === "research");
    expect(notes?.chip.y).toBeCloseTo(drawn.at.research.y);
  });

  it("draws an earlier circle by its order when the vault does not define it", () => {
    const links = innerLinks(R43, R43_MIDDLE, INNER);
    expect(links.map((l) => `${l.sender}>${l.receiver}`)).toEqual([
      "research>writer",
      "writer>editor",
      "editor>reader",
      "reader>manager",
      "manager>editor",
    ]);
    const four: AgentId[] = ["research", "strategy", "cv", "letter"];
    const drawn = layout(four, ["manager"], INNER, AROUND);
    expect(drawn.edges).toHaveLength(7);
    expect(drawn.edges[0].to).toBe("research");
    expect(drawn.edges[6].from).toBe("manager");
  });
});
