import { describe, expect, it } from "vitest";
import type { Step, StepAgent } from "./api";
import { circleAt, position, shownStep, stepLabel } from "./circle";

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

// one round, then the manager sends the work back to the CV
const RUN = steps("research", "strategy", "cv", "letter", "manager", "cv", "letter", "manager");

describe("circleAt", () => {
  it("draws nothing before the first step", () => {
    const picture = circleAt(RUN, 0);
    expect(picture.arcs).toEqual([]);
    expect(picture.entry).toBeNull();
    expect(picture.counts.research).toBe(0);
  });

  it("shows only the arrows the work has passed", () => {
    expect(circleAt(RUN, 2).arcs).toEqual(["research>strategy"]);
    expect(circleAt(RUN, 2).entry).toBe("research");
    expect(circleAt(RUN, 4).arcs).toEqual(["research>strategy", "strategy>cv", "cv>letter"]);
    expect(circleAt(RUN, 4).spokes).toEqual([]);
  });

  it("highlights the spoke used last", () => {
    expect(circleAt(RUN, 5).lastSpoke).toEqual({ agent: "letter", direction: "to-manager" });
    expect(circleAt(RUN, 6).lastSpoke).toEqual({ agent: "cv", direction: "from-manager" });
    expect(circleAt(RUN, 8).spokes).toHaveLength(3);
  });

  it("counts how often each agent worked and how often the manager judged", () => {
    const picture = circleAt(RUN, 8);
    expect(picture.counts).toEqual({ research: 1, strategy: 1, cv: 2, letter: 2 });
    expect(picture.judged).toBe(2);
  });

  it("enters where a revision begins", () => {
    expect(circleAt(steps("letter", "manager"), 2).entry).toBe("letter");
  });

  it("shows the routing of the owner's comments as step 0, not as a judgement", () => {
    const run = steps("manager", "letter", "manager").map((s, i) => ({ ...s, step: i }));
    const picture = circleAt(run, 2);
    expect(picture.entry).toBe("letter");
    expect(picture.judged).toBe(1);
    expect(picture.spokes[0]).toEqual({ agent: "letter", direction: "from-manager" });
    expect(stepLabel(run[0])).toBe("0 Order");
  });
});

describe("the picture", () => {
  it("places the agents clockwise from the top left", () => {
    const research = position("research");
    const strategy = position("strategy");
    const cv = position("cv");
    const letter = position("letter");
    expect(research.x).toBeLessThan(strategy.x);
    expect(research.y).toBeCloseTo(strategy.y);
    expect(cv.y).toBeGreaterThan(strategy.y);
    expect(letter.x).toBeLessThan(cv.x);
  });

  it("labels a step with its number and its agent", () => {
    expect(stepLabel(RUN[2])).toBe("3 CV");
    expect(stepLabel(RUN[4])).toBe("5 Manager");
  });

  it("follows the last step while live and keeps a chosen step within the run", () => {
    expect(shownStep(undefined, 6)).toBe(6);
    expect(shownStep(3, 6)).toBe(3);
    expect(shownStep(12, 6)).toBe(6);
  });
});
