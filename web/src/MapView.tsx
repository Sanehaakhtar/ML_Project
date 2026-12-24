import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  AttributionControl,
  Map as MLMap,
  Marker,
  NavigationControl,
  ScaleControl,
  type ExpressionSpecification,
  type GeoJSONSource,
  type ImageSource,
  type MapMouseEvent,
} from "maplibre-gl";
import { setWorkerUrl } from "maplibre-gl";
// MapLibre 6 loads its worker from a file next to its module; Vite bundles it and gives the URL.
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import type { Meta, Overlay } from "./api";
import { COLORS } from "./ui";

setWorkerUrl(workerUrl);

export interface Coloring {
  values: Map<string, number>;
  stops: [number, string][];
  categorical?: boolean;
}

export interface MapLayers {
  rgb: Overlay | null;
  ndvi: Overlay | null;
  ndviOpacity: number;
  fieldsOpacity: number;
  waterways: boolean;
  commands: boolean;
}

export interface Drawing {
  points: [number, number][];
  onAdd: (p: [number, number]) => void;
  onFinish: () => void;
}

/** What a page asks the map to show besides the coloured fields. */
export interface MapExtras {
  /** Watercourse outlines of the current layout; null shows the base layout. */
  outlines?: GeoJSON.FeatureCollection | null;
  /** Outlets of the current layout (points); null shows the base layout's. */
  outlets?: GeoJSON.FeatureCollection | null;
  /** Outline of the working area. */
  region?: GeoJSON.FeatureCollection | null;
  /** Canal to highlight (key from /api/canals). */
  canal?: string | null;
  /** The wider canal system, shown faintly around the block. */
  network?: GeoJSON.FeatureCollection | null;
  /** Fields of the selected watercourse: the rest fade. */
  members?: Set<string> | null;
  /** Fields without a value fade (they are outside the area or not wheat). */
  dimUncoloured?: boolean;
  /** Fly to these bounds whenever `key` changes. */
  fit?: { key: string; bounds: [number, number, number, number] } | null;
  drawing?: Drawing | null;
  labels?: { lon: number; lat: number; text: string; tone?: "canal" | "outlet" }[];
  onPickCanal?: (key: string) => void;
}

const NODATA = "#c9cec8";
const ACCENT = "#1f5fd1";
const BLANK = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=";
const EMPTY: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };

type BBox = [number, number, number, number];

interface GeoIndex {
  byId: Map<string, GeoJSON.Feature>;
  bboxes: Map<string, BBox>;
}

const geoIndexCache = new WeakMap<GeoJSON.FeatureCollection, GeoIndex>();

function ringBounds(ring: number[][], box: BBox) {
  for (let i = 0; i < ring.length; i++) {
    const x = ring[i][0];
    const y = ring[i][1];
    if (x < box[0]) box[0] = x;
    if (y < box[1]) box[1] = y;
    if (x > box[2]) box[2] = x;
    if (y > box[3]) box[3] = y;
  }
}

/** Build O(1) lookup and per-field bounding box index once per FeatureCollection. */
function getGeoIndex(fc: GeoJSON.FeatureCollection): GeoIndex {
  const cached = geoIndexCache.get(fc);
  if (cached) return cached;
  const byId = new Map<string, GeoJSON.Feature>();
  const bboxes = new Map<string, BBox>();
  for (const f of fc.features) {
    const id = f.properties?.field_id;
    if (id == null) continue;
    const key = String(id);
    byId.set(key, f);
    const g = f.geometry;
    const box: BBox = [Infinity, Infinity, -Infinity, -Infinity];
    if (g.type === "Polygon" && g.coordinates[0]) {
      ringBounds(g.coordinates[0], box);
    } else if (g.type === "MultiPolygon") {
      for (const poly of g.coordinates) if (poly[0]) ringBounds(poly[0], box);
    }
    if (Number.isFinite(box[0])) bboxes.set(key, box);
  }
  const idx = { byId, bboxes };
  geoIndexCache.set(fc, idx);
  return idx;
}

/** Look up a single field feature in O(1). */
export function fieldFeature(fc: GeoJSON.FeatureCollection | null, id: string | null): GeoJSON.Feature | null {
  if (!fc || !id) return null;
  return getGeoIndex(fc).byId.get(id) ?? null;
}

function fillColor(c: Coloring): ExpressionSpecification {
  const v: ExpressionSpecification = ["coalesce", ["feature-state", "v"], -1e9];
  if (c.categorical) {
    const pairs = c.stops.flatMap(([k, col]) => [k, col]);
    return ["match", v, ...pairs, NODATA] as unknown as ExpressionSpecification;
  }
  return [
    "case",
    ["<", v, -1e8],
    NODATA,
    ["interpolate", ["linear"], v, ...c.stops.flatMap(([k, col]) => [k, col])],
  ] as unknown as ExpressionSpecification;
}

const canalKey: ExpressionSpecification = [
  "case",
  ["all", ["has", "name"], ["!=", ["get", "name"], null]],
  ["get", "name"],
  ["concat", "way-", ["to-string", ["get", "osm_id"]]],
];

export function MapView(props: {
  meta: Meta;
  fields: GeoJSON.FeatureCollection | null;
  coloring: Coloring;
  layers: MapLayers;
  extras?: MapExtras;
  selectedField: string | null;
  onSelectField: (id: string | null) => void;
  hoverText?: (p: Record<string, unknown>) => ReactNode;
  children?: ReactNode;
}) {
  const [hoverNode, setHoverNode] = useState<ReactNode>(null);
  const hoverKeyRef = useRef<string | null>(null);
  const hoverFieldRef = useRef<string | null>(null);
  const tooltipEl = useRef<HTMLDivElement>(null);
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<MLMap | null>(null);
  const [ready, setReady] = useState(false);
  const ex = props.extras ?? {};
  // Event handlers read the latest props through refs (the map is created once).
  const live = useRef({ props, ex });
  live.current = { props, ex };

  useEffect(() => {
    if (!el.current) return;
    const [w, s, e, n] = props.meta.bbox;
    const m = new MLMap({
      container: el.current,
      style: {
        version: 8,
        sources: {},
        layers: [{ id: "bg", type: "background", paint: { "background-color": "#dfe3de" } }],
      },
      bounds: [w, s, e, n],
      fitBoundsOptions: { padding: 24 },
      attributionControl: false,
      dragRotate: false,
      pitchWithRotate: false,
      maxZoom: 18,
      minZoom: 7,
    });
    map.current = m;
    // The map's box changes with the layout (panel width, stacking on narrow screens), not only the window.
    const ro = new ResizeObserver(() => m.resize());
    ro.observe(el.current!);
    m.touchZoomRotate.disableRotation();
    m.addControl(new NavigationControl({ showCompass: false }), "top-right");
    m.addControl(new ScaleControl({ unit: "metric", maxWidth: 120 }), "bottom-left");
    m.addControl(
      new AttributionControl({
        compact: true,
        customAttribution: "Copernicus Sentinel-2 (2024–25) · © OpenStreetMap contributors · ESA WorldCover 2021 · ISRIC SoilGrids",
      }),
      "bottom-right",
    );
    const corners: [[number, number], [number, number], [number, number], [number, number]] = [
      [w, n],
      [e, n],
      [e, s],
      [w, s],
    ];

    let rafId = 0;
    let pendingEv: MapMouseEvent | null = null;

    const clearHoverField = () => {
      if (hoverFieldRef.current) m.setFeatureState({ source: "fields", id: hoverFieldRef.current }, { hover: false });
      hoverFieldRef.current = null;
    };

    const hideTooltip = () => {
      if (hoverKeyRef.current !== null) {
        hoverKeyRef.current = null;
        setHoverNode(null);
      }
    };

    const moveTooltip = (px: number, py: number) => {
      const tip = tooltipEl.current;
      if (!tip) return;
      const box = el.current;
      const maxX = box ? Math.max(8, box.clientWidth - tip.offsetWidth - 12) : px + 14;
      const maxY = box ? Math.max(8, box.clientHeight - tip.offsetHeight - 12) : py + 14;
      const x = Math.min(px + 14, maxX);
      const y = Math.min(py + 14, maxY);
      tip.style.transform = `translate3d(${x}px, ${y}px, 0)`;
    };

    const clearRubber = () => {
      const src = m.getSource("draw-rubber") as GeoJSONSource | undefined;
      if (src) src.setData(EMPTY);
    };

    m.on("load", () => {
      m.addSource("network", { type: "geojson", data: EMPTY });
      m.addLayer({
        id: "network",
        type: "line",
        source: "network",
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": COLORS.canal, "line-width": ["interpolate", ["linear"], ["zoom"], 7, 0.6, 12, 1.6], "line-opacity": 0.85 },
      });
      m.addSource("rgb", { type: "image", url: BLANK, coordinates: corners });
      m.addLayer({
        id: "rgb",
        type: "raster",
        source: "rgb",
        paint: { "raster-fade-duration": 0, "raster-saturation": -0.35, "raster-contrast": 0.08, "raster-brightness-max": 0.96 },
      });
      m.addSource("ndvi", { type: "image", url: BLANK, coordinates: corners });
      m.addLayer({ id: "ndvi", type: "raster", source: "ndvi", paint: { "raster-fade-duration": 0, "raster-opacity": 0 } });
      m.addSource("coverage", {
        type: "geojson",
        data: { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [[...corners, corners[0]]] } },
      });
      m.addLayer({ id: "coverage", type: "line", source: "coverage", paint: { "line-color": "#14201c", "line-width": 1, "line-dasharray": [4, 3], "line-opacity": 0.6 } });
      m.addSource("fields", { type: "geojson", data: EMPTY, promoteId: "field_id" });
      m.addLayer({ id: "fields-fill", type: "fill", source: "fields", paint: { "fill-color": NODATA, "fill-opacity": 0.8 } });
      m.addLayer({
        id: "fields-line",
        type: "line",
        source: "fields",
        minzoom: 11.5,
        paint: {
          "line-color": ["case", ["boolean", ["feature-state", "hover"], false], "#14201c", "rgba(255,255,255,0.6)"],
          "line-width": [
            "interpolate",
            ["linear"],
            ["zoom"],
            12,
            ["case", ["boolean", ["feature-state", "hover"], false], 1.5, 0.25],
            16,
            ["case", ["boolean", ["feature-state", "hover"], false], 2.5, 1],
          ],
        },
      });
      m.addSource("commands", { type: "geojson", data: "/layers/commands.geojson" });
      m.addLayer({ id: "commands-casing", type: "line", source: "commands", paint: { "line-color": "#ffffff", "line-width": 3.6, "line-opacity": 0.7 } });
      m.addLayer({
        id: "commands-line",
        type: "line",
        source: "commands",
        paint: { "line-color": COLORS.watercourse, "line-width": 1.8, "line-dasharray": [3, 2] },
      });
      m.addSource("waterways", { type: "geojson", data: "/layers/waterways.geojson" });
      m.addLayer({
        id: "waterways-casing",
        type: "line",
        source: "waterways",
        filter: ["!=", ["get", "waterway"], "drain"],
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": "#ffffff", "line-opacity": 0.95, "line-width": ["match", ["get", "waterway"], "canal", 8, 5] },
      });
      m.addLayer({
        id: "waterways",
        type: "line",
        source: "waterways",
        layout: { "line-cap": "round", "line-join": "round" },
        paint: {
          "line-color": ["match", ["get", "waterway"], "canal", COLORS.canal, "ditch", COLORS.watercourse, "#6b5a4a"],
          "line-width": ["match", ["get", "waterway"], "canal", 5, "ditch", 2.6, 1.1],
          "line-dasharray": ["match", ["get", "waterway"], "drain", ["literal", [2, 1.5]], ["literal", [1, 0]]],
        },
      });
      m.addLayer({
        id: "canal-sel-casing",
        type: "line",
        source: "waterways",
        filter: ["==", canalKey, "\u0000"],
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": "#ffffff", "line-width": 9 },
      });
      m.addLayer({
        id: "canal-sel",
        type: "line",
        source: "waterways",
        filter: ["==", canalKey, "\u0000"],
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": "#14201c", "line-width": 4.5 },
      });
      // Wide, invisible: canals are easier to pick than a 2.6 px line.
      m.addLayer({
        id: "canal-hit",
        type: "line",
        source: "waterways",
        filter: ["==", ["get", "waterway"], "canal"],
        paint: { "line-color": "#000000", "line-width": 16, "line-opacity": 0 },
      });
      m.addSource("region", { type: "geojson", data: EMPTY });
      m.addLayer({ id: "region-casing", type: "line", source: "region", paint: { "line-color": "#ffffff", "line-width": 4.5, "line-opacity": 0.9 } });
      m.addLayer({ id: "region", type: "line", source: "region", paint: { "line-color": "#14201c", "line-width": 2, "line-dasharray": [3, 2] } });
      // Dedicated 1-feature source for the selected field: O(1) update instead of filtering 12k polygons.
      m.addSource("selected-field", { type: "geojson", data: EMPTY });
      m.addLayer({
        id: "fields-sel-casing",
        type: "line",
        source: "selected-field",
        paint: { "line-color": "#14201c", "line-width": 4.5 },
      });
      m.addLayer({
        id: "fields-sel",
        type: "line",
        source: "selected-field",
        paint: { "line-color": "#ffffff", "line-width": 2 },
      });
      m.addSource("outlets", { type: "geojson", data: "/layers/outlets.geojson" });
      m.addLayer({
        id: "outlets",
        type: "circle",
        source: "outlets",
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 11, 2.5, 15, 5.5],
          "circle-color": "#ffffff",
          "circle-stroke-color": COLORS.watercourse,
          "circle-stroke-width": 2.2,
        },
      });
      m.addSource("draw", { type: "geojson", data: EMPTY });
      m.addLayer({ id: "draw-fill", type: "fill", source: "draw", filter: ["==", ["geometry-type"], "Polygon"], paint: { "fill-color": ACCENT, "fill-opacity": 0.12 } });
      m.addLayer({ id: "draw-line", type: "line", source: "draw", filter: ["!=", ["geometry-type"], "Point"], paint: { "line-color": ACCENT, "line-width": 2 } });
      m.addSource("draw-rubber", { type: "geojson", data: EMPTY });
      m.addLayer({ id: "draw-rubber-line", type: "line", source: "draw-rubber", paint: { "line-color": ACCENT, "line-width": 1.5, "line-dasharray": [3, 2], "line-opacity": 0.65 } });
      m.addLayer({
        id: "draw-pts",
        type: "circle",
        source: "draw",
        filter: ["==", ["geometry-type"], "Point"],
        paint: { "circle-radius": 4.5, "circle-color": "#ffffff", "circle-stroke-color": ACCENT, "circle-stroke-width": 2 },
      });

      m.on("click", (ev: MapMouseEvent) => {
        const { props: P, ex: X } = live.current;
        if (X.drawing) {
          const pts = X.drawing.points;
          const pt: [number, number] = [ev.lngLat.lng, ev.lngLat.lat];
          // Clicking near the first corner closes the outline.
          if (pts.length >= 3) {
            const first = m.project(pts[0]);
            if (Math.hypot(first.x - ev.point.x, first.y - ev.point.y) < 10) {
              clearRubber();
              return X.drawing.onFinish();
            }
          }
          return X.drawing.onAdd(pt);
        }
        if (X.onPickCanal) {
          const c = m.queryRenderedFeatures(ev.point, { layers: ["canal-hit"] })[0];
          if (c) {
            const p = c.properties as Record<string, unknown>;
            return X.onPickCanal(p.name ? String(p.name) : `way-${p.osm_id}`);
          }
        }
        const f = m.queryRenderedFeatures(ev.point, { layers: ["fields-fill"] })[0];
        P.onSelectField(f ? String(f.properties?.field_id) : null);
      });
      m.on("dblclick", (ev) => {
        const X = live.current.ex;
        if (X.drawing && X.drawing.points.length >= 3) {
          ev.preventDefault();
          clearRubber();
          X.drawing.onFinish();
        }
      });

      const processMove = () => {
        rafId = 0;
        const ev = pendingEv;
        pendingEv = null;
        if (!ev) return;
        const { props: P, ex: X } = live.current;
        if (X.drawing) {
          clearHoverField();
          hideTooltip();
          m.getCanvas().style.cursor = "crosshair";
          const pts = X.drawing.points;
          const src = m.getSource("draw-rubber") as GeoJSONSource | undefined;
          if (src) {
            if (pts.length >= 1) {
              const cursor: [number, number] = [ev.lngLat.lng, ev.lngLat.lat];
              const coords = pts.length >= 2 ? [pts[pts.length - 1], cursor, pts[0]] : [pts[0], cursor];
              src.setData({ type: "FeatureCollection", features: [{ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: coords } }] });
            } else {
              src.setData(EMPTY);
            }
          }
          return;
        }
        if (X.onPickCanal) {
          const c = m.queryRenderedFeatures(ev.point, { layers: ["canal-hit"] })[0];
          if (c) {
            clearHoverField();
            const p = c.properties as Record<string, unknown>;
            const cKey = `c:${p.name ? String(p.name) : String(p.osm_id ?? "")}`;
            m.getCanvas().style.cursor = "pointer";
            if (hoverKeyRef.current !== cKey) {
              hoverKeyRef.current = cKey;
              setHoverNode(<>{p.name ? String(p.name) : "Unnamed canal"}: click to plan along it</>);
            }
            moveTooltip(ev.point.x, ev.point.y);
            return;
          }
        }
        const f = m.queryRenderedFeatures(ev.point, { layers: ["fields-fill"] })[0];
        if (!f) {
          clearHoverField();
          m.getCanvas().style.cursor = "";
          hideTooltip();
          return;
        }
        const id = String(f.properties?.field_id);
        const fKey = `f:${id}`;
        if (hoverFieldRef.current !== id) {
          clearHoverField();
          hoverFieldRef.current = id;
          m.setFeatureState({ source: "fields", id }, { hover: true });
        }
        m.getCanvas().style.cursor = "pointer";
        if (hoverKeyRef.current !== fKey) {
          hoverKeyRef.current = fKey;
          const node = P.hoverText?.(f.properties as Record<string, unknown>) ?? null;
          setHoverNode(node);
        }
        moveTooltip(ev.point.x, ev.point.y);
      };

      m.on("mousemove", (ev: MapMouseEvent) => {
        pendingEv = ev;
        if (!rafId) rafId = window.requestAnimationFrame(processMove);
      });
      m.on("mouseout", () => {
        if (rafId) {
          window.cancelAnimationFrame(rafId);
          rafId = 0;
        }
        pendingEv = null;
        clearHoverField();
        clearRubber();
        hideTooltip();
      });
      setReady(true);
    });
    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
      ro.disconnect();
      m.remove();
    };
  }, [props.meta.bbox]);

  // Keep tooltip refreshed if the page swaps hoverText while pointer sits on a field.
  useEffect(() => {
    if (hoverKeyRef.current && hoverFieldRef.current && props.fields) {
      const f = fieldFeature(props.fields, hoverFieldRef.current);
      if (f?.properties) setHoverNode(props.hoverText?.(f.properties as Record<string, unknown>) ?? null);
    }
  }, [props.hoverText, props.fields]);

  useEffect(() => {
    const m = map.current;
    if (!ready || !m || !props.fields) return;
    getGeoIndex(props.fields);
    (m.getSource("fields") as GeoJSONSource).setData(props.fields);
  }, [ready, props.fields]);

  // Feature-state & fill-color ONLY: never runs on opacity or layer toggles.
  useEffect(() => {
    const m = map.current;
    if (!ready || !m || !props.fields) return;
    m.removeFeatureState({ source: "fields" });
    for (const [id, v] of props.coloring.values) m.setFeatureState({ source: "fields", id }, { v, has: true });
    if (ex.members) for (const id of ex.members) m.setFeatureState({ source: "fields", id }, { m: true });
    if (hoverFieldRef.current) m.setFeatureState({ source: "fields", id: hoverFieldRef.current }, { hover: true });
    m.setPaintProperty("fields-fill", "fill-color", fillColor(props.coloring));
  }, [ready, props.fields, props.coloring, ex.members]);

  // Fill opacity in its own tiny effect.
  useEffect(() => {
    const m = map.current;
    if (!ready || !m) return;
    const op = props.layers.fieldsOpacity;
    const has: ExpressionSpecification = ["boolean", ["feature-state", "has"], false];
    const base: ExpressionSpecification | number = ex.dimUncoloured ? ["case", has, op, op * 0.12] : op;
    m.setPaintProperty(
      "fields-fill",
      "fill-opacity",
      ex.members ? (["case", ["boolean", ["feature-state", "m"], false], Math.max(op, 0.85), op * 0.22] as ExpressionSpecification) : base,
    );
  }, [ready, props.layers.fieldsOpacity, ex.members, ex.dimUncoloured]);

  // Dedicated 1-feature selected-field source updated in O(1).
  useEffect(() => {
    const m = map.current;
    if (!ready || !m) return;
    const feat = fieldFeature(props.fields, props.selectedField);
    (m.getSource("selected-field") as GeoJSONSource).setData(feat ? { type: "FeatureCollection", features: [feat] } : EMPTY);
  }, [ready, props.fields, props.selectedField]);

  useEffect(() => {
    const m = map.current;
    if (!ready || !m) return;
    (m.getSource("commands") as GeoJSONSource).setData(ex.outlines ?? "/layers/commands.geojson");
  }, [ready, ex.outlines]);

  useEffect(() => {
    const m = map.current;
    if (!ready || !m) return;
    (m.getSource("outlets") as GeoJSONSource).setData(ex.outlets ?? "/layers/outlets.geojson");
  }, [ready, ex.outlets]);

  useEffect(() => {
    const m = map.current;
    if (!ready || !m) return;
    (m.getSource("region") as GeoJSONSource).setData(ex.region ?? EMPTY);
  }, [ready, ex.region]);

  useEffect(() => {
    const m = map.current;
    if (!ready || !m) return;
    (m.getSource("network") as GeoJSONSource).setData(ex.network ?? EMPTY);
  }, [ready, ex.network]);

  useEffect(() => {
    const m = map.current;
    if (!ready || !m) return;
    const f = ["==", canalKey, ex.canal ?? "\u0000"] as ExpressionSpecification;
    m.setFilter("canal-sel", f);
    m.setFilter("canal-sel-casing", f);
  }, [ready, ex.canal]);

  useEffect(() => {
    const m = map.current;
    if (!ready || !m) return;
    const pts = ex.drawing?.points ?? [];
    const feats: GeoJSON.Feature[] = pts.map((p) => ({ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: p } }));
    if (pts.length >= 3) feats.push({ type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [[...pts, pts[0]]] } });
    else if (pts.length === 2) feats.push({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: pts } });
    (m.getSource("draw") as GeoJSONSource).setData({ type: "FeatureCollection", features: feats });
    if (!ex.drawing || pts.length === 0) (m.getSource("draw-rubber") as GeoJSONSource).setData(EMPTY);
    if (ex.drawing) {
      m.doubleClickZoom.disable();
      hoverKeyRef.current = null;
      setHoverNode(null);
    } else {
      m.doubleClickZoom.enable();
      m.getCanvas().style.cursor = "";
    }
  }, [ready, ex.drawing]);

  const fitKey = ex.fit?.key;
  useEffect(() => {
    const m = map.current;
    const f = live.current.ex.fit;
    if (!ready || !m || !f) return;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const [w, s, e, n] = f.bounds;
    m.fitBounds(
      [
        [w, s],
        [e, n],
      ],
      // Keep clear of the map key on the left when there is room for it.
      { padding: { top: 60, bottom: 40, left: m.getContainer().clientWidth > 720 ? 300 : 24, right: 60 }, maxZoom: 15.5, duration: still ? 0 : 700 },
    );
  }, [ready, fitKey]);

  const labelKey = JSON.stringify(ex.labels ?? []);
  useEffect(() => {
    const m = map.current;
    if (!ready || !m) return;
    const markers = (live.current.ex.labels ?? []).map((l) => {
      const d = document.createElement("div");
      d.className = l.tone === "outlet" ? "map-label map-label-outlet" : "map-label";
      d.textContent = l.text;
      return new Marker({ element: d, anchor: "left", offset: [8, 0] }).setLngLat([l.lon, l.lat]).addTo(m);
    });
    return () => markers.forEach((mk) => mk.remove());
  }, [ready, labelKey]);

  // RGB image source updates only when the RGB image URL changes.
  const rgbUrl = props.layers.rgb?.url ?? null;
  useEffect(() => {
    const m = map.current;
    const o = live.current.props.layers.rgb;
    if (!ready || !m || !o) return;
    (m.getSource("rgb") as ImageSource).updateImage({ url: `/layers/${o.url}`, coordinates: o.coordinates as never });
  }, [ready, rgbUrl]);

  // NDVI image source updates only when the NDVI image URL changes.
  const ndviUrl = props.layers.ndvi?.url ?? null;
  useEffect(() => {
    const m = map.current;
    const o = live.current.props.layers.ndvi;
    if (!ready || !m || !o) return;
    (m.getSource("ndvi") as ImageSource).updateImage({ url: `/layers/${o.url}`, coordinates: o.coordinates as never });
  }, [ready, ndviUrl]);

  // Visibility & raster opacity toggles in their own lightweight effect.
  const hasRgb = !!props.layers.rgb;
  const hasNdvi = !!props.layers.ndvi;
  useEffect(() => {
    const m = map.current;
    if (!ready || !m) return;
    m.setLayoutProperty("rgb", "visibility", hasRgb ? "visible" : "none");
    m.setPaintProperty("ndvi", "raster-opacity", hasNdvi ? props.layers.ndviOpacity : 0);
    for (const id of ["waterways", "waterways-casing", "outlets"]) m.setLayoutProperty(id, "visibility", props.layers.waterways ? "visible" : "none");
    for (const id of ["commands-line", "commands-casing"]) m.setLayoutProperty(id, "visibility", props.layers.commands ? "visible" : "none");
  }, [ready, hasRgb, hasNdvi, props.layers.ndviOpacity, props.layers.waterways, props.layers.commands]);

  return (
    <div className="relative h-full w-full">
      {/* Inline: maplibre-gl.css sets .maplibregl-map to position: relative, and unlayered CSS beats Tailwind's layered utilities. */}
      <div ref={el} style={{ position: "absolute", inset: 0 }} />
      {props.children}
      <div
        ref={tooltipEl}
        className="absolute left-0 top-0 pointer-events-none bg-ink text-white text-meta px-2.5 py-1.5 whitespace-nowrap z-10 will-change-transform"
        style={{ display: hoverNode ? "block" : "none" }}
      >
        {hoverNode}
      </div>
    </div>
  );
}

/** Bounds of a GeoJSON collection (lon/lat), or null when empty. */
export function boundsOf(fc: GeoJSON.FeatureCollection | GeoJSON.Geometry | null | undefined): [number, number, number, number] | null {
  if (!fc) return null;
  let [x0, y0, x1, y1] = [Infinity, Infinity, -Infinity, -Infinity];
  const walk = (c: unknown): void => {
    if (Array.isArray(c) && typeof c[0] === "number") {
      x0 = Math.min(x0, c[0] as number);
      y0 = Math.min(y0, c[1] as number);
      x1 = Math.max(x1, c[0] as number);
      y1 = Math.max(y1, c[1] as number);
    } else if (Array.isArray(c)) c.forEach(walk);
  };
  const geoms = "features" in fc ? fc.features.map((f) => f.geometry) : [fc];
  for (const g of geoms) if (g && "coordinates" in g) walk(g.coordinates);
  return Number.isFinite(x0) ? [x0, y0, x1, y1] : null;
}

/** Bounds of the given fields (by id) in a field collection, using the precomputed per-field bbox index. */
export function boundsOfFields(fc: GeoJSON.FeatureCollection | null, ids: Set<string>): [number, number, number, number] | null {
  if (!fc || !ids.size) return null;
  const { bboxes } = getGeoIndex(fc);
  let [x0, y0, x1, y1] = [Infinity, Infinity, -Infinity, -Infinity];
  for (const id of ids) {
    const b = bboxes.get(id);
    if (!b) continue;
    if (b[0] < x0) x0 = b[0];
    if (b[1] < y0) y0 = b[1];
    if (b[2] > x1) x1 = b[2];
    if (b[3] > y1) y1 = b[3];
  }
  return Number.isFinite(x0) ? [x0, y0, x1, y1] : null;
}
