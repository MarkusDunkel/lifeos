import { describe, expect, it } from "vitest";
import { bySide, contractsAt, deadlineSpan, docLink, faultLabel, insideOf, knowledgePath, statusLabel } from "./definitions";
import type { BlockDef, ContractDef, Definitions, Vocabulary } from "./definitions";

const doc = { path: "defaults/x.md", store: "code", rev: "abc" };
const block = (id: string, parent = "", order = 1): BlockDef => ({
  id, label: id, kind: "process", process: "applications", parent, order, position: "", layout: "",
  summary: "", inside: false, settings: {}, prompts: [], body: "", doc, problems: [],
});
const contract = (id: string, sender: string, receiver: string): ContractDef => ({
  id, code: id, label: id, sender, receiver, senderLabel: sender, receiverLabel: receiver, summary: "", trigger: "",
  deadlineMinutes: null, repair: "", repairLabel: "", fix: "", fields: [], criteria: [], body: "", doc, problems: [],
});
const vocabulary: Vocabulary = {
  statuses: { green: { label: "Fulfilled", meaning: "Every criterion passed." } },
  faults: { quality: { label: "Quality fault" } },
  body: "",
  doc,
};
const defs: Definitions = {
  dir: "ready/knowledge/Room",
  index: null,
  vocabulary,
  blocks: [block("writer", "circle", 2), block("start"), block("research", "circle", 1), block("circle")],
  contracts: [contract("C1", "start", "circle"), contract("research", "research", "writer"), contract("writer", "writer", "research")],
  problems: [],
};

describe("knowledgePath", () => {
  it("is the path below the knowledge hub", () => {
    expect(knowledgePath("ready/knowledge/Projects/Room/C1.md")).toBe("Projects/Room/C1.md");
    expect(knowledgePath("ready\\knowledge\\a.md")).toBe("a.md");
  });
  it("is null for what lies elsewhere", () => {
    expect(knowledgePath("applications/2026/letter.md")).toBeNull();
    expect(knowledgePath("ready/knowledge/")).toBeNull();
    expect(knowledgePath(null)).toBeNull();
  });
});

describe("docLink", () => {
  it("links a file of the vault and not a starter version", () => {
    expect(docLink({ path: "ready/knowledge/Room/C1.md", store: "vault", rev: "1", knowledge: "Room/C1.md" })).toBe("Room/C1.md");
    expect(docLink({ path: "ready/knowledge/Room/C1.md", store: "vault", rev: "1" })).toBe("Room/C1.md");
    expect(docLink(doc)).toBeNull();
    expect(docLink(null)).toBeNull();
  });
});

describe("the vocabulary", () => {
  it("names a status and a fault, and falls back to the key", () => {
    expect(statusLabel(vocabulary, "green")).toBe("Fulfilled");
    expect(statusLabel(vocabulary, "red")).toBe("red");
    expect(statusLabel(undefined, "grey")).toBe("grey");
    expect(faultLabel(vocabulary, "quality")).toBe("Quality fault");
    expect(faultLabel(vocabulary, "")).toBe("");
  });
});

describe("blocks and contracts", () => {
  it("lists the inside of a process in order", () => {
    expect(insideOf(defs, "circle").map((b) => b.id)).toEqual(["research", "writer"]);
    expect(insideOf(defs, "").map((b) => b.id)).toEqual(["start", "circle"]);
  });
  it("finds what a block reads and writes", () => {
    const at = contractsAt(defs, "writer");
    expect(at.reads.map((c) => c.id)).toEqual(["research"]);
    expect(at.writes.map((c) => c.id)).toEqual(["writer"]);
  });
  it("groups criteria by who owes them", () => {
    const sides = bySide([{ side: "written" as const, id: "a" }, { side: "read" as const, id: "b" }]);
    expect(sides.written.map((c) => c.id)).toEqual(["a"]);
    expect(sides.read.map((c) => c.id)).toEqual(["b"]);
  });
});

describe("deadlineSpan", () => {
  it("writes minutes, hours and days", () => {
    expect(deadlineSpan(45)).toBe("45 min");
    expect(deadlineSpan(240)).toBe("4 h");
    expect(deadlineSpan(4320)).toBe("3 days");
    expect(deadlineSpan(null)).toBe("");
  });
});
