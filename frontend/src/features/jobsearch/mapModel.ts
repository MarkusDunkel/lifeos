/** What the map shows, without the map: stages, tiers, filtering and counting. */
import type { FeatureCollection, Point } from "geojson";
import type { MapPosting, MapStage } from "./api";

/**
 * The stages a posting passes, the furthest first. Colours are states, validated for
 * colour-vision deficiencies (dataviz palette; the yellow/green pair leans on the size and
 * the legend as second encoding). ``order`` draws further stages on top; ``radius`` grows
 * with the stage.
 */
export const STAGES: Record<MapStage, { label: string; hint: string; color: string; radius: number; order: number }> = {
  application: { label: "in application", hint: "A ticket on the applications board", color: "#e24d8b", radius: 10, order: 5 },
  yes: { label: "my yes", hint: "On your watch list", color: "#257de0", radius: 9, order: 4 },
  apply: { label: "recommended", hint: "The AI says apply; waits for your yes or no", color: "#008a17", radius: 8, order: 3 },
  maybe: { label: "maybe", hint: "The AI says maybe", color: "#d28e05", radius: 7, order: 2 },
  prefiltered: { label: "waiting", hint: "Passed the reading of the AI, not assessed yet", color: "#64748b", radius: 5.5, order: 1 },
  no: { label: "no", hint: "The AI's no or yours", color: "#cbd5e1", radius: 5, order: 0 },
};

export const STAGE_ORDER = Object.keys(STAGES) as MapStage[];
export const DEFAULT_STAGES: MapStage[] = ["application", "yes", "apply", "maybe", "prefiltered"];

export type Tier = "ideal" | "interesting" | "flat";

/** The tier of a scenario by its points: the ring around a marker. */
export function tierOf(points: number): Tier {
  return points > 0 ? "ideal" : points === 0 ? "interesting" : "flat";
}

export const TIERS: Record<Tier, { label: string; width: number; color: string }> = {
  ideal: { label: "ideal (points above 0)", width: 2.5, color: "#0f172a" },
  interesting: { label: "interesting (0 points)", width: 1.25, color: "#0f172a" },
  flat: { label: "ranked lower (points below 0)", width: 1, color: "#ffffff" },
};

export type MapFilter = {
  source: string;
  profile: string;
  scenario: string;
  minFit: number;
  days: number | null;
  stages: MapStage[];
};

export function filterRows(rows: MapPosting[], f: MapFilter, now: Date = new Date()): MapPosting[] {
  const since = f.days ? new Date(now.getTime() - f.days * 86_400_000).toISOString() : null;
  return rows.filter(
    (r) =>
      f.stages.includes(r.stage) &&
      (!f.source || r.source === f.source) &&
      (!f.profile || r.profile === f.profile) &&
      (!f.scenario || r.scenario === f.scenario) &&
      r.fit >= f.minFit &&
      (!since || (r.firstSeen ?? "") >= since),
  );
}

/** How many postings each scenario holds (``""`` = none set up). */
export function countByScenario(rows: MapPosting[]): Map<string, number> {
  const out = new Map<string, number>();
  for (const r of rows) out.set(r.scenario ?? "", (out.get(r.scenario ?? "") ?? 0) + 1);
  return out;
}

export function countByStage(rows: MapPosting[]): Map<MapStage, number> {
  const out = new Map<MapStage, number>();
  for (const r of rows) out.set(r.stage, (out.get(r.stage) ?? 0) + 1);
  return out;
}

export type PointProps = { key: string; stage: MapStage; s: number; tier: Tier };

/** The postings with a place as GeoJSON points (remote ones have none). */
export function toGeoJSON(rows: MapPosting[]): FeatureCollection<Point, PointProps> {
  return {
    type: "FeatureCollection",
    features: rows
      .filter((r) => r.lat !== null && r.lon !== null)
      .map((r) => ({
        type: "Feature",
        geometry: { type: "Point", coordinates: [r.lon as number, r.lat as number] },
        properties: { key: r.key, stage: r.stage, s: STAGES[r.stage].order, tier: tierOf(r.points) },
      })),
  };
}

/** The stage a cluster is coloured by: the furthest of its postings. */
export function stageOfOrder(order: number): MapStage {
  return STAGE_ORDER.find((s) => STAGES[s].order === order) ?? "prefiltered";
}

export function minutesText(m: number | null): string {
  if (m === null || m >= 9000) return "";
  return m >= 60 ? `${Math.floor(m / 60)} h ${Math.round(m % 60)} min` : `${Math.round(m)} min`;
}
