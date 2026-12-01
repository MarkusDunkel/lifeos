/**
 * The prefiltered postings on a map: where they are, how far each is in the process (the
 * colour) and which living scenario it falls into (the ring, the hover text, the counts).
 * Loaded on demand – the map library is heavy.
 */
import { useQuery } from "@tanstack/react-query";
import type { Point } from "geojson";
import maplibregl, { type GeoJSONSource, type Map as MlMap, type StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { useEffect, useMemo, useRef, useState } from "react";
import { Card, KEEP_DRAWER, Notice, QueryState, Select } from "../../components/ui";
import { fitOptionsQuery, type MapPosting, mapQuery, type MapStage } from "./api";
import {
  countByScenario,
  countByStage,
  DEFAULT_STAGES,
  filterRows,
  type MapFilter,
  minutesText,
  STAGE_ORDER,
  STAGES,
  stageOfOrder,
  TIERS,
  toGeoJSON,
} from "./mapModel";
import { PostingDrawer } from "./posting";
import { ScenarioSelect } from "./Scenarios";

// basemap.at (the grey map): free, no key, Austria only.
const BASEMAP = "https://mapsneu.wien.gv.at/basemap/bmapgrau/normal/google3857/{z}/{y}/{x}.png";
const AUSTRIA: [number, number, number, number] = [9.4, 46.3, 17.2, 49.1];
const STYLE: StyleSpecification = {
  version: 8,
  sources: {
    base: {
      type: "raster",
      tiles: [BASEMAP],
      tileSize: 256,
      maxzoom: 19,
      bounds: AUSTRIA,
      attribution: 'Map: <a href="https://basemap.at/" target="_blank" rel="noreferrer">basemap.at</a>',
    },
  },
  layers: [
    { id: "background", type: "background", paint: { "background-color": "#e5e7eb" } },
    { id: "base", type: "raster", source: "base" },
  ],
};
const CLUSTER_MAX_ZOOM = 12;
const PERIODS: [string, number | null][] = [
  ["any time", null],
  ["last day", 1],
  ["last 7 days", 7],
  ["last 30 days", 30],
];
const FITS = [0, 35, 50, 60, 70];

const byStage = <T,>(pick: (s: MapStage) => T) => ["match", ["get", "stage"], ...STAGE_ORDER.flatMap((s) => [s, pick(s)]), pick("prefiltered")];
const byTier = <T,>(pick: (t: keyof typeof TIERS) => T) =>
  ["match", ["get", "tier"], "ideal", pick("ideal"), "interesting", pick("interesting"), pick("flat")];

function Dot({ stage, size = 12 }: { stage: MapStage; size?: number }) {
  return <span className="inline-block shrink-0 rounded-full ring-1 ring-white" style={{ width: size, height: size, background: STAGES[stage].color }} />;
}

export default function MapView() {
  const [below, setBelow] = useState(false);
  const data = useQuery(mapQuery(below));
  const options = useQuery(fitOptionsQuery).data;
  const [filter, setFilter] = useState<MapFilter>({ source: "", profile: "", scenario: "", minFit: 0, days: null, stages: DEFAULT_STAGES });
  const [open, setOpen] = useState<string | null>(null);
  const [picked, setPicked] = useState<{ title: string; rows: MapPosting[] } | null>(null);
  const [failed, setFailed] = useState(false);
  const [ready, setReady] = useState(false);
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MlMap | null>(null);
  const rowsRef = useRef(new Map<string, MapPosting>());
  const fitted = useRef(false);

  const all = data.data?.items;
  const rows = useMemo(() => filterRows(all ?? [], filter), [all, filter]);
  const labels = useMemo(() => new Map((options?.scenarios ?? []).map((s) => [s.key, s.label])), [options]);
  const labelsRef = useRef(labels);
  labelsRef.current = labels;
  const scenarioText = (r: MapPosting) => [r.scenario ? (labelsRef.current.get(r.scenario) ?? r.scenario) : "", minutesText(r.minutes)].filter(Boolean).join(" · ");

  // the map itself, once
  useEffect(() => {
    let map: MlMap;
    try {
      map = new maplibregl.Map({
        container: container.current as HTMLDivElement,
        style: STYLE,
        bounds: [13.2, 46.4, 17.0, 48.9],
        maxBounds: [7.5, 45.2, 19.2, 50.2],
        pixelRatio: Math.min(window.devicePixelRatio || 1, 2),
        attributionControl: { compact: true },
      });
    } catch {
      setFailed(true); // no WebGL
      return;
    }
    mapRef.current = map;
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    map.addControl(new maplibregl.ScaleControl({ maxWidth: 110 }), "bottom-left");
    const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 10 });
    const clusters = new Map<number, maplibregl.Marker>();

    const drawClusters = () => {
      if (!map.getSource("jobs") || !map.isSourceLoaded("jobs")) return;
      const seen = new Set<number>();
      for (const f of map.querySourceFeatures("jobs", { filter: ["has", "point_count"] })) {
        const p = f.properties as { cluster_id: number; point_count: number; top: number };
        if (seen.has(p.cluster_id)) continue;
        seen.add(p.cluster_id);
        if (clusters.has(p.cluster_id)) continue;
        const stage = stageOfOrder(p.top);
        const size = 22 + Math.min(22, Math.round(6 * Math.log10(p.point_count + 1) * 2));
        const el = document.createElement("button");
        el.type = "button";
        el.textContent = String(p.point_count);
        el.title = `${p.point_count} postings; the furthest: ${STAGES[stage].label}`;
        el.style.cssText = `width:${size}px;height:${size}px;border-radius:9999px;border:2px solid #fff;background:${STAGES[stage].color};color:${stage === "no" ? "#0f172a" : "#fff"};font:600 11px system-ui;cursor:pointer;box-shadow:0 1px 3px rgba(15,23,42,.35)`;
        const coordinates = (f.geometry as Point).coordinates as [number, number];
        el.addEventListener("click", async () => {
          const zoom = await (map.getSource("jobs") as GeoJSONSource).getClusterExpansionZoom(p.cluster_id);
          // at least two levels closer, so a big bundle opens in a few clicks
          map.easeTo({ center: coordinates, zoom: Math.min(Math.max(zoom, map.getZoom() + 2), CLUSTER_MAX_ZOOM + 1) });
        });
        clusters.set(p.cluster_id, new maplibregl.Marker({ element: el }).setLngLat(coordinates).addTo(map));
      }
      for (const [id, marker] of clusters) {
        if (!seen.has(id)) {
          marker.remove();
          clusters.delete(id);
        }
      }
    };

    map.on("load", () => {
      map.addSource("jobs", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
        cluster: true,
        clusterRadius: 36,
        clusterMaxZoom: CLUSTER_MAX_ZOOM,
        clusterProperties: { top: ["max", ["get", "s"]] },
      });
      map.addLayer({
        id: "points",
        type: "circle",
        source: "jobs",
        filter: ["!", ["has", "point_count"]],
        layout: { "circle-sort-key": ["get", "s"] },
        paint: {
          "circle-color": byStage((s) => STAGES[s].color) as any,
          "circle-radius": byStage((s) => STAGES[s].radius) as any,
          "circle-stroke-color": byTier((t) => TIERS[t].color) as any,
          "circle-stroke-width": byTier((t) => TIERS[t].width) as any,
        },
      });
      map.on("render", drawClusters);
      map.on("mouseenter", "points", () => {
        map.getCanvas().style.cursor = "pointer";
      });
      map.on("mouseleave", "points", () => {
        map.getCanvas().style.cursor = "";
        popup.remove();
      });
      map.on("mousemove", "points", (e) => {
        const found = (e.features ?? []).map((f) => rowsRef.current.get(String(f.properties?.key))).filter((r): r is MapPosting => !!r);
        if (found.length === 0) return;
        const box = document.createElement("div");
        box.style.cssText = "font:12px system-ui;color:#0f172a;max-width:260px";
        const line = (text: string, bold = false) => {
          const div = document.createElement("div");
          div.textContent = text;
          if (bold) div.style.fontWeight = "600";
          box.append(div);
        };
        const first = found[0];
        line(first.title, true);
        line(first.company);
        line([STAGES[first.stage].label, scenarioText(first), `fit ${first.fit}`].filter(Boolean).join(" · "));
        if (found.length > 1) line(`+ ${found.length - 1} more here – click for the list`);
        popup.setLngLat(e.lngLat).setDOMContent(box).addTo(map);
      });
      map.on("click", "points", (e) => {
        const keys = [...new Set((e.features ?? []).map((f) => String(f.properties?.key)))];
        const found = keys.map((k) => rowsRef.current.get(k)).filter((r): r is MapPosting => !!r);
        if (found.length === 1) setOpen(found[0].key);
        else if (found.length > 1) setPicked({ title: `${found.length} postings at this place`, rows: found });
      });
      setReady(true);
    });
    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // the homes
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const markers = (options?.homes ?? []).map((h) => {
      const el = document.createElement("div");
      el.textContent = "⌂";
      el.title = h.label;
      el.style.cssText = "width:24px;height:24px;border-radius:6px;background:#0f172a;color:#fff;font:700 16px/24px system-ui;text-align:center;border:2px solid #fff;box-shadow:0 1px 3px rgba(15,23,42,.4)";
      return new maplibregl.Marker({ element: el }).setLngLat([h.lon, h.lat]).addTo(map);
    });
    return () => markers.forEach((m) => m.remove());
  }, [options, ready]);

  // the postings
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    rowsRef.current = new Map(rows.map((r) => [r.key, r]));
    const geo = toGeoJSON(rows);
    (map.getSource("jobs") as GeoJSONSource).setData(geo);
    if (!fitted.current && geo.features.length > 0) {
      fitted.current = true;
      const bounds = new maplibregl.LngLatBounds();
      for (const f of geo.features) bounds.extend(f.geometry.coordinates as [number, number]);
      for (const h of options?.homes ?? []) bounds.extend([h.lon, h.lat]);
      map.fitBounds(bounds, { padding: 40, maxZoom: 10, duration: 0 });
    }
  }, [rows, ready, options]);

  const scenarioCounts = countByScenario(rows);
  const stageCounts = countByStage(filterRows(all ?? [], { ...filter, stages: STAGE_ORDER }));
  const remote = rows.filter((r) => r.lat === null);
  const toggle = (s: MapStage) => setFilter({ ...filter, stages: filter.stages.includes(s) ? filter.stages.filter((x) => x !== s) : [...filter.stages, s] });

  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-slate-600 dark:text-slate-300">
        <label className="flex items-center gap-2">
          Source
          <Select value={filter.source} onChange={(e) => setFilter({ ...filter, source: e.target.value })}>
            <option value="">all</option>
            {options?.sources.map((s) => (
              <option key={s.name} value={s.name}>
                {s.label}
              </option>
            ))}
          </Select>
        </label>
        <label className="flex items-center gap-2">
          Profile
          <Select value={filter.profile} onChange={(e) => setFilter({ ...filter, profile: e.target.value })}>
            <option value="">any</option>
            {options?.profiles.map((p) => (
              <option key={p.slug} value={p.slug}>
                {p.title}
              </option>
            ))}
          </Select>
        </label>
        <ScenarioSelect value={filter.scenario} onChange={(scenario) => setFilter({ ...filter, scenario })} />
        <label className="flex items-center gap-2">
          Fit from
          <Select value={filter.minFit} onChange={(e) => setFilter({ ...filter, minFit: Number(e.target.value) })}>
            {FITS.map((v) => (
              <option key={v} value={v}>
                {v === 0 ? "any" : v}
              </option>
            ))}
          </Select>
        </label>
        <label className="flex items-center gap-2">
          New
          <Select value={filter.days ?? ""} onChange={(e) => setFilter({ ...filter, days: e.target.value ? Number(e.target.value) : null })}>
            {PERIODS.map(([label, days]) => (
              <option key={label} value={days ?? ""}>
                {label}
              </option>
            ))}
          </Select>
        </label>
        <label className="flex items-center gap-2" title="Also reachable postings whose fit is under the pass mark of their job board">
          <input type="checkbox" checked={below} onChange={(e) => setBelow(e.target.checked)} />
          Also below the prefilter
        </label>
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-sm">
        {STAGE_ORDER.map((s) => (
          <label key={s} className="flex items-center gap-1.5" title={STAGES[s].hint}>
            <input type="checkbox" checked={filter.stages.includes(s)} onChange={() => toggle(s)} />
            <Dot stage={s} /> {STAGES[s].label}
            <span className="tabular-nums text-slate-400">{stageCounts.get(s) ?? 0}</span>
          </label>
        ))}
      </div>
      {failed && <Notice tone="warn">The map cannot be shown on this device (WebGL is missing).</Notice>}
      {!all && <QueryState query={data} rows={2} what="the postings" />}
      <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_17rem]">
        <div {...KEEP_DRAWER} ref={container} className="h-[64vh] min-h-96 overflow-hidden rounded-xl border border-slate-200 dark:border-slate-800" />
        <div className="space-y-3 text-sm">
          <Card>
            <div className="font-semibold">
              {rows.length} posting{rows.length === 1 ? "" : "s"}
            </div>
            <ul className="space-y-1">
              {(options?.scenarios ?? []).map((s) => (
                <li key={s.key}>
                  <button
                    type="button"
                    className={`flex w-full items-baseline justify-between gap-2 rounded px-1 text-left hover:bg-slate-100 dark:hover:bg-slate-800 ${filter.scenario === s.key ? "font-semibold" : ""}`}
                    title={`${s.area}${s.condition ? ` · to negotiate: ${s.condition}` : ""} · rank ${s.rank}`}
                    onClick={() => setFilter({ ...filter, scenario: filter.scenario === s.key ? "" : s.key })}
                  >
                    <span>{s.label}</span>
                    <span className="tabular-nums text-slate-500">{scenarioCounts.get(s.key) ?? 0}</span>
                  </button>
                </li>
              ))}
            </ul>
            {remote.length > 0 && (
              <button type="button" className="text-left text-accent-700 hover:underline dark:text-accent-300" onClick={() => setPicked({ title: "Remote postings (no place on the map)", rows: remote })}>
                List the {remote.length} remote posting{remote.length === 1 ? "" : "s"}
              </button>
            )}
          </Card>
          <Card className="text-xs text-slate-600 dark:text-slate-300">
            <div className="font-semibold">Legend</div>
            <div>Colour and size: how far a posting is in the process (see the row above the map).</div>
            <div>Ring: the tier of its living scenario.</div>
            <ul className="space-y-1">
              {(Object.keys(TIERS) as (keyof typeof TIERS)[]).map((t) => (
                <li key={t} className="flex items-center gap-2">
                  <span className="inline-block size-3 rounded-full bg-slate-400" style={{ boxShadow: `0 0 0 ${TIERS[t].width}px ${TIERS[t].color}` }} />
                  {TIERS[t].label}
                </li>
              ))}
              <li className="flex items-center gap-2">
                <span className="inline-block size-3.5 rounded bg-slate-900 text-center text-[9px] leading-[14px] text-white">⌂</span> your homes
              </li>
            </ul>
            <div>A number is a bundle of postings, coloured by the furthest among them: click to zoom in.</div>
          </Card>
          {picked && (
            <Card {...KEEP_DRAWER}>
              <div className="flex items-baseline justify-between gap-2">
                <div className="font-semibold">{picked.title}</div>
                <button type="button" className="text-xs text-slate-500 hover:underline" onClick={() => setPicked(null)}>
                  close
                </button>
              </div>
              <ul className="max-h-80 space-y-1.5 overflow-y-auto">
                {[...picked.rows]
                  .sort((a, b) => STAGES[b.stage].order - STAGES[a.stage].order || b.fit - a.fit)
                  .map((r) => (
                    <li key={r.key}>
                      <button type="button" className="flex w-full items-start gap-2 rounded px-1 text-left hover:bg-slate-100 dark:hover:bg-slate-800" onClick={() => setOpen(r.key)}>
                        <span className="mt-1">
                          <Dot stage={r.stage} size={10} />
                        </span>
                        <span className="min-w-0">
                          <span className="block truncate font-medium">{r.title}</span>
                          <span className="block truncate text-xs text-slate-500">
                            {[r.company, STAGES[r.stage].label, scenarioText(r), `fit ${r.fit}`].filter(Boolean).join(" · ")}
                          </span>
                        </span>
                      </button>
                    </li>
                  ))}
              </ul>
            </Card>
          )}
        </div>
      </div>
      {open && <PostingDrawer postingKey={open} onClose={() => setOpen(null)} />}
    </section>
  );
}
