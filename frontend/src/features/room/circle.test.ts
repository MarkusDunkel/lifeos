import { describe, expect, it } from "vitest";
import type { AgentId, Step, StepAgent } from "./api";
import { CENTER, circleAt, middlePosition, position, shownStep, stepLabel } from "./circle";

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

// one pass, the reader reads, the manager sends the work back to the editor
const RUN = steps("research", "writer", "editor", "reader", "manager", "editor", "reader", "manager");

describe("circleAt", () => {
  it("draws nothing before the first step", () => {
    const picture = circleAt(RUN, 0);
    expect(picture.arcs).toEqual([]);
    expect(picture.entry).toBeNull();
    expect(picture.counts.research).toBe(0);
  });

  it("shows only the arrows the work has passed", () => {
    expect(circleAt(RUN, 2).arcs).toEqual(["research>writer"]);
    expect(circleAt(RUN, 2).entry).toBe("research");
    expect(circleAt(RUN, 3).arcs).toEqual(["research>writer", "writer>editor"]);
    expect(circleAt(RUN, 3).spokes).toEqual([]);
  });

  it("sends the work to the reader and back from the manager", () => {
    expect(circleAt(RUN, 4).lastSpoke).toEqual({ agent: "editor", direction: "to-manager" });
    expect(circleAt(RUN, 5).lastSpoke).toEqual({ agent: "editor", direction: "to-manager" }); // the manager follows the reader
    expect(circleAt(RUN, 6).lastSpoke).toEqual({ agent: "editor", direction: "from-manager" });
    expect(circleAt(RUN, 8).spokes).toHaveLength(3);
  });

  it("counts how often each agent worked, the reader read and the manager judged", () => {
    const picture = circleAt(RUN, 8);
    expect(picture.counts).toEqual({ research: 1, writer: 1, editor: 2 });
    expect(picture.read).toBe(2);
    expect(picture.judged).toBe(2);
  });

  it("enters where a revision begins", () => {
    expect(circleAt(steps("editor", "reader", "manager"), 3).entry).toBe("editor");
  });

  it("shows the routing of the owner's comments as step 0, not as a judgement", () => {
    const run = steps("manager", "editor", "reader", "manager").map((s, i) => ({ ...s, step: i }));
    const picture = circleAt(run, 3);
    expect(picture.entry).toBe("editor");
    expect(picture.judged).toBe(1);
    expect(picture.spokes[0]).toEqual({ agent: "editor", direction: "from-manager" });
    expect(stepLabel(run[0])).toBe("0 Order");
  });

  it("still draws a run of the earlier circle with its four agents", () => {
    const earlier: AgentId[] = ["research", "strategy", "cv", "letter"];
    const run = steps("research", "strategy", "cv", "letter", "manager", "cv", "letter", "manager");
    const picture = circleAt(run, 8, earlier);
    expect(picture.counts).toEqual({ research: 1, strategy: 1, cv: 2, letter: 2 });
    expect(picture.read).toBe(0);
    expect(picture.lastSpoke).toEqual({ agent: "letter", direction: "to-manager" });
  });
});

describe("the picture", () => {
  it("places three agents top left, top right and at the bottom", () => {
    const research = position("research");
    const writer = position("writer");
    const editor = position("editor");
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
    expect(middlePosition("reader").x).toBeLessThan(middlePosition("manager").x);
    expect(middlePosition("manager", ["manager"])).toEqual(CENTER);
  });

  it("labels a step with its number and its agent", () => {
    expect(stepLabel(RUN[1])).toBe("2 Writer");
    expect(stepLabel(RUN[3])).toBe("4 Reader");
    expect(stepLabel(RUN[4])).toBe("5 Manager");
  });

  it("follows the last step while live and keeps a chosen step within the run", () => {
    expect(shownStep(undefined, 6)).toBe(6);
    expect(shownStep(3, 6)).toBe(3);
    expect(shownStep(12, 6)).toBe(6);
  });
});
