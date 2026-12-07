import { describe, expect, it } from "vitest";
import { counters, deadlineText, isReference } from "./status";

describe("counters", () => {
  it("shows red first and leaves empty statuses out", () => {
    expect(counters({ green: 3, red: 1, grey: 0 })).toEqual([
      { status: "red", count: 1 },
      { status: "green", count: 3 },
    ]);
  });
});

describe("deadlineText", () => {
  const now = Date.parse("2026-12-01T09:00:00Z");
  it("counts down to the deadline", () => {
    expect(deadlineText("2026-12-01T09:12:00Z", now)).toBe("due in 12 min");
    expect(deadlineText("2026-12-01T09:00:10Z", now)).toBe("due now");
  });
  it("says how late it is afterwards", () => {
    expect(deadlineText("2026-12-01T08:52:00Z", now)).toBe("8 min late");
    expect(deadlineText("2026-11-29T09:00:00Z", now)).toBe("2 days late");
  });
  it("is empty without a deadline", () => {
    expect(deadlineText(null, now)).toBe("");
  });
});

describe("isReference", () => {
  it("recognises a document reference", () => {
    expect(isReference({ path: "a/b.md", store: "vault", rev: "abc" })).toBe(true);
    expect(isReference({ number: 7 })).toBe(false);
    expect(isReference(null)).toBe(false);
  });
});
