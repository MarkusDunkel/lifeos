import { describe, expect, it } from "vitest";
import type { MapPosting } from "./api";
import { countByScenario, countByStage, DEFAULT_STAGES, filterRows, type MapFilter, minutesText, stageOfOrder, tierOf, toGeoJSON } from "./mapModel";

const row = (over: Partial<MapPosting>): MapPosting => ({
  key: "board:1",
  title: "Data Engineer",
  company: "ACME",
  source: "board",
  firstSeen: "2026-01-10T08:00:00+00:00",
  lat: 47.07,
  lon: 15.44,
  scenario: "near",
  points: 10,
  minutes: 12,
  fit: 60,
  profile: "data",
  stage: "prefiltered",
  passed: true,
  ...over,
});
const any: MapFilter = { source: "", profile: "", scenario: "", minFit: 0, days: null, stages: DEFAULT_STAGES };
const rows = [
  row({}),
  row({ key: "board:2", stage: "apply", scenario: "flat", points: -10, fit: 40 }),
  row({ key: "other:3", source: "other", stage: "no", profile: "qa" }),
  row({ key: "board:4", stage: "yes", scenario: "remote", lat: null, lon: null, firstSeen: "2026-01-01T08:00:00+00:00" }),
];

describe("the map model", () => {
  it("hides a no by default and filters by every field", () => {
    expect(filterRows(rows, any).map((r) => r.key)).toEqual(["board:1", "board:2", "board:4"]);
    expect(filterRows(rows, { ...any, stages: ["no"] }).map((r) => r.key)).toEqual(["other:3"]);
    expect(filterRows(rows, { ...any, scenario: "flat" })).toHaveLength(1);
    expect(filterRows(rows, { ...any, minFit: 50 }).map((r) => r.key)).toEqual(["board:1", "board:4"]);
    expect(filterRows(rows, { ...any, profile: "qa", stages: ["no"] })).toHaveLength(1);
    const now = new Date("2026-01-11T08:00:00+00:00");
    expect(filterRows(rows, { ...any, days: 7 }, now).map((r) => r.key)).toEqual(["board:1", "board:2"]);
  });

  it("counts by scenario and by stage", () => {
    expect(Object.fromEntries(countByScenario(rows))).toEqual({ near: 2, flat: 1, remote: 1 });
    expect(countByStage(rows).get("apply")).toBe(1);
  });

  it("draws only postings with a place, with stage and tier", () => {
    const geo = toGeoJSON(rows);
    expect(geo.features).toHaveLength(3);
    expect(geo.features[0].geometry.coordinates).toEqual([15.44, 47.07]);
    expect(geo.features[1].properties).toEqual({ key: "board:2", stage: "apply", s: 3, tier: "flat" });
  });

  it("names tiers, cluster stages and minutes", () => {
    expect([tierOf(10), tierOf(0), tierOf(-10)]).toEqual(["ideal", "interesting", "flat"]);
    expect(stageOfOrder(5)).toBe("application");
    expect(stageOfOrder(0)).toBe("no");
    expect([minutesText(48), minutesText(75), minutesText(null), minutesText(9999)]).toEqual(["48 min", "1 h 15 min", "", ""]);
  });
});
