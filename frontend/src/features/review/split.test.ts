import { describe, expect, it } from "vitest";
import { clampSplit, loadSplit, saveSplit, snapSplit, SPLIT_DEFAULT, SPLIT_KEY, splitAt, splitFor, splitMode } from "./split";

describe("split", () => {
  it("keeps a dragged position inside the area and snaps near the edges", () => {
    expect(clampSplit(-5)).toBe(0);
    expect(clampSplit(140)).toBe(100);
    expect(clampSplit(Number.NaN)).toBe(SPLIT_DEFAULT);
    expect(snapSplit(8)).toBe(0);
    expect(snapSplit(93)).toBe(100);
    expect(snapSplit(40.26)).toBe(40.3);
  });

  it("turns a pointer position into the share of the text", () => {
    expect(splitAt(300, 100, 800)).toBe(25);
    expect(splitAt(50, 100, 800)).toBe(0);
    expect(splitAt(10, 0, 0)).toBe(SPLIT_DEFAULT);
  });

  it("maps modes and positions onto each other", () => {
    expect(splitMode(0)).toBe("view");
    expect(splitMode(100)).toBe("text");
    expect(splitMode(30)).toBe("split");
    expect(splitFor("text", 30)).toBe(100);
    expect(splitFor("view", 30)).toBe(0);
    expect(splitFor("split", 30)).toBe(30);
    expect(splitFor("split", 100)).toBe(SPLIT_DEFAULT);
  });

  it("remembers the position and survives broken storage", () => {
    const data = new Map<string, string>();
    const storage = { getItem: (k: string) => data.get(k) ?? null, setItem: (k: string, v: string) => void data.set(k, v) };
    expect(loadSplit(storage)).toEqual({ split: SPLIT_DEFAULT, last: SPLIT_DEFAULT });
    saveSplit(storage, { split: 100, last: 35 });
    expect(loadSplit(storage)).toEqual({ split: 100, last: 35 });
    data.set(SPLIT_KEY, "{not json");
    expect(loadSplit(storage)).toEqual({ split: SPLIT_DEFAULT, last: SPLIT_DEFAULT });
    expect(loadSplit(undefined).split).toBe(SPLIT_DEFAULT);
  });
});
