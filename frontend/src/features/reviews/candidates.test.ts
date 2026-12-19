import { describe, expect, it } from "vitest";
import { type CandidateState, isApplicationFolder, outcomeText, startMode, startStage } from "./candidates";

const state = (over: Partial<CandidateState> = {}): CandidateState => ({
  folder: "ready/knowledge/Career/Applications/Drafts/2026-01-01 Example – Engineer",
  candidates: [],
  compare: true,
  rated: false,
  chosen: null,
  margin: null,
  reason: "",
  counts: true,
  sent: false,
  assigned: false,
  outcome: { outcome: null, at: null, sent: null, assumed: false },
  ...over,
});

describe("the candidates of an application", () => {
  it("knows an application folder, assigned ones and archived ones included", () => {
    const base = "ready/knowledge/Career/Applications";
    expect(isApplicationFolder(`${base}/Drafts/2026-01-01 Example – Engineer`)).toBe(true);
    expect(isApplicationFolder(`${base}/AMS/Sent/2026-01-01 Example – Engineer`)).toBe(true);
    expect(isApplicationFolder(`${base}/Archive/2026-01-01 Example – Engineer`)).toBe(true);
    expect(isApplicationFolder(`${base}/Knowledge`)).toBe(false);
    expect(isApplicationFolder("ready/knowledge/Career/Project-Sheets/example")).toBe(false);
  });

  it("opens side by side until a candidate is chosen, then on its text", () => {
    expect(startMode(state())).toBe("compare");
    expect(startMode(state({ chosen: "2" }))).toBe("edit");
    expect(startMode(state({ compare: false }))).toBe("edit");
    expect(startMode(undefined)).toBe("edit");
  });

  it("shows the writer's drafts first and the final versions once each has its mark", () => {
    expect(startStage(state())).toBe("draft");
    expect(startStage(state({ rated: true }))).toBe("final");
  });

  it("says how the application ended", () => {
    expect(outcomeText(state().outcome)).toBe("open");
    expect(outcomeText({ outcome: "invited", at: "2026-01-20", sent: "2026-01-02", assumed: false })).toBe("Invited");
    expect(outcomeText({ outcome: "no_answer", at: null, sent: "2026-01-02", assumed: true })).toBe(
      "No answer (six weeks of silence)",
    );
  });
});
