import React, { useEffect, useMemo, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { ChevronDown, Layers, Maximize2, MoveHorizontal } from "lucide-react";
import type {
  AllocationPreview,
  MapLens,
  MonitorProgress,
  Proposal,
} from "../types";
import { DISPARITY_COLOR_STOPS, usePrefersReducedMotion } from "../utils";
import { MetricInfoButton } from "./MetricInfoButton";

interface ControlRoomMapProps {
  statesGeo: GeoJSON.FeatureCollection | null;
  compareNowGeo: GeoJSON.FeatureCollection | null;
  districtsGeo: GeoJSON.FeatureCollection | null;
  chargersGeo: GeoJSON.FeatureCollection | null;
  highwaysGeo: GeoJSON.FeatureCollection | null;
  tollPlazas: Record<string, unknown>[];
  selectedStateCode: string | null;
  selectedDistrictCode: string | null;
  highlightedStateCode: string | null;
  lens: MapLens;
  proposals: Proposal[];
  allocationPreview: AllocationPreview | null;
  monitorProgress: MonitorProgress | null;
  compareMode: boolean;
  year: number;
  dataAsOf: string;
  tier: string;
  onHoverRegion: (info: { level: "state" | "district"; id: string } | null) => void;
  onSelectState: (stateCode: string, bounds?: [[number, number], [number, number]]) => void;
  onSelectDistrict: (districtCode: string) => void;
  onResetNational: () => void;
}

const INDIA_BOUNDS: [[number, number], [number, number]] = [
  [67.2, 6.2],
  [97.8, 37.6],
];

function makeBlankStyle(durationMs: number): maplibregl.StyleSpecification {
  return {
    version: 8,
    transition: { duration: durationMs, delay: 0 },
    sources: {},
    layers: [
      {
        id: "ocean-bg",
        type: "background",
        paint: { "background-color": "#0E1217" },
      },
    ],
  };
}

function buildGraticuleGeo(): GeoJSON.FeatureCollection {
  const feats: GeoJSON.Feature[] = [];
  for (let lon = 65; lon <= 100; lon += 5) {
    feats.push({
      type: "Feature",
      properties: {},
      geometry: {
        type: "LineString",
        coordinates: [
          [lon, 4],
          [lon, 40],
        ],
      },
    });
  }
  for (let lat = 5; lat <= 40; lat += 5) {
    feats.push({
      type: "Feature",
      properties: {},
      geometry: {
        type: "LineString",
        coordinates: [
          [65, lat],
          [100, lat],
        ],
      },
    });
  }
  return { type: "FeatureCollection", features: feats };
}

function bboxOfFeature(feat: GeoJSON.Feature): [[number, number], [number, number]] | undefined {
  let minX = 180;
  let minY = 90;
  let maxX = -180;
  let maxY = -90;
  const walk = (coords: unknown) => {
    if (!Array.isArray(coords) || coords.length === 0) return;
    if (typeof coords[0] === "number" && typeof coords[1] === "number") {
      minX = Math.min(minX, coords[0]);
      maxX = Math.max(maxX, coords[0]);
      minY = Math.min(minY, coords[1]);
      maxY = Math.max(maxY, coords[1]);
    } else {
      for (const item of coords) walk(item);
    }
  };
  if (feat.geometry && "coordinates" in feat.geometry) {
    walk(feat.geometry.coordinates);
  }
  if (minX > maxX) return undefined;
  return [
    [minX, minY],
    [maxX, maxY],
  ];
}

function registerMapPatternsAndIcons(map: maplibregl.Map): void {
  if (!map.hasImage("top-decile-hatch")) {
    const size = 16;
    const canvas = document.createElement("canvas");
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext("2d");
    if (ctx) {
      ctx.strokeStyle = "rgba(255, 255, 255, 0.34)";
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.moveTo(-2, size + 2);
      ctx.lineTo(size + 2, -2);
      ctx.moveTo(-2, 2);
      ctx.lineTo(2, -2);
      ctx.moveTo(size - 2, size + 2);
      ctx.lineTo(size + 2, size - 2);
      ctx.stroke();
      const imgData = ctx.getImageData(0, 0, size, size);
      map.addImage("top-decile-hatch", { width: size, height: size, data: imgData.data });
    }
  }

  const iconSpecs: { name: string; color: string; bolt: string }[] = [
    { name: "charger-ac_slow", color: "#38BDF8", bolt: "#0E1217" },
    { name: "charger-ac_fast", color: "#2DD4BF", bolt: "#0E1217" },
    { name: "charger-dc_fast", color: "#F59E0B", bolt: "#0E1217" },
    { name: "charger-dc_ultra", color: "#FB7185", bolt: "#0E1217" },
    { name: "charger-other", color: "#94A3B8", bolt: "#0E1217" },
  ];

  for (const spec of iconSpecs) {
    if (map.hasImage(spec.name)) continue;
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">
      <circle cx="12" cy="12" r="9.5" fill="${spec.color}" stroke="#0E1217" stroke-width="2"/>
      <path d="M13 6L8.5 12.5h3.3L11 18l4.5-6.5h-3.3L13 6z" fill="${spec.bolt}"/>
    </svg>`;
    const img = new Image(24, 24);
    img.onload = () => {
      if (!map.hasImage(spec.name)) {
        map.addImage(spec.name, img);
      }
    };
    img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
  }
}

export const ControlRoomMap: React.FC<ControlRoomMapProps> = ({
  statesGeo,
  compareNowGeo,
  districtsGeo,
  chargersGeo,
  highwaysGeo,
  tollPlazas,
  selectedStateCode,
  selectedDistrictCode,
  highlightedStateCode,
  lens,
  proposals,
  allocationPreview,
  monitorProgress,
  compareMode,
  year,
  dataAsOf,
  tier,
  onHoverRegion,
  onSelectState,
  onSelectDistrict,
  onResetNational,
}) => {
  const reduced = usePrefersReducedMotion();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const compareContainerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const compareMapRef = useRef<maplibregl.Map | null>(null);
  const hoverTimerRef = useRef<number | null>(null);
  const [mapReady, setMapReady] = useState(false);
  const [compareReady, setCompareReady] = useState(false);

  // Decluttered default layers: chargers + disparity ONLY; highways & tolls opt-in
  const [layerMenuOpen, setLayerMenuOpen] = useState(false);
  const [showChargers, setShowChargers] = useState(true);
  const [showHighways, setShowHighways] = useState(false);
  const [showTolls, setShowTolls] = useState(false);
  const [curtainPct, setCurtainPct] = useState(50);
  const [draggingCurtain, setDraggingCurtain] = useState(false);

  const graticuleGeo = useMemo(() => buildGraticuleGeo(), []);

  // Merge Central lens values dynamically into states GeoJSON properties
  const enrichedStatesGeo = useMemo<GeoJSON.FeatureCollection | null>(() => {
    if (!statesGeo) return null;
    const propByState = new Map<string, Proposal>();
    for (const p of proposals) propByState.set(p.state_code, p);
    const allocByState = new Map<string, number>();
    if (allocationPreview) {
      for (const a of allocationPreview.state_allocations) {
        allocByState.set(a.state_code, a.allocated_inr_cr);
      }
    }
    const progByState = new Map<string, number>();
    if (monitorProgress) {
      for (const s of monitorProgress.states) {
        progByState.set(s.state_code, s.completion_pct);
      }
    }
    return {
      type: "FeatureCollection",
      features: statesGeo.features.map((f) => {
        const props = { ...(f.properties ?? {}) };
        const sc = String(props.state_code ?? "");
        const prop = propByState.get(sc);
        props.proposal_status = prop?.status ?? "NONE";
        props.proposal_ask = prop?.ask_inr_cr ?? 0;
        props.allocated_cr = allocByState.get(sc) ?? prop?.allocated_inr_cr ?? 0;
        props.progress_pct = progByState.get(sc) ?? 0;
        props.is_highlighted = highlightedStateCode === sc ? 1 : 0;
        return { ...f, properties: props };
      }),
    };
  }, [statesGeo, proposals, allocationPreview, monitorProgress, highlightedStateCode]);

  // Initialize Primary MapLibre Instance
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const map = new maplibregl.Map({
      container: containerRef.current,
      style: makeBlankStyle(reduced ? 0 : 850),
      bounds: INDIA_BOUNDS,
      fitBoundsOptions: { padding: 36 },
      minZoom: 3.4,
      maxZoom: 15,
      attributionControl: false,
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");

    map.on("load", () => {
      registerMapPatternsAndIcons(map);

      map.addSource("graticule", { type: "geojson", data: graticuleGeo });
      map.addLayer({
        id: "graticule-lines",
        type: "line",
        source: "graticule",
        paint: { "line-color": "rgba(139, 152, 165, 0.08)", "line-width": 1 },
      });

      map.addSource("states", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
        promoteId: "state_code",
      });
      map.addLayer({
        id: "states-fill",
        type: "fill",
        source: "states",
        paint: {
          "fill-color": [
            "interpolate",
            ["linear"],
            ["coalesce", ["get", "g_eff"], 0.45],
            ...DISPARITY_COLOR_STOPS.flat(),
          ],
          "fill-opacity": 0.78,
        },
      });
      map.addLayer({
        id: "states-hatch",
        type: "fill",
        source: "states",
        filter: ["==", ["get", "top_decile_deficit"], true],
        paint: {
          "fill-pattern": "top-decile-hatch",
          "fill-opacity": 0.45,
        },
      });
      map.addLayer({
        id: "states-outline",
        type: "line",
        source: "states",
        paint: {
          "line-color": [
            "case",
            ["boolean", ["feature-state", "hover"], false],
            "#2DD4BF",
            ["==", ["get", "is_highlighted"], 1],
            "#FBBF24",
            "rgba(230, 237, 243, 0.25)",
          ],
          "line-width": [
            "case",
            ["boolean", ["feature-state", "hover"], false],
            2.2,
            ["==", ["get", "is_highlighted"], 1],
            2.5,
            0.9,
          ],
        },
      });
      map.addLayer({
        id: "states-top5-pulse",
        type: "line",
        source: "states",
        filter: ["==", ["get", "top_5_changed"], true],
        paint: {
          "line-color": "#38BDF8",
          "line-width": 2.4,
          "line-opacity": 0.85,
        },
      });

      // Districts layer (fades in when state is selected)
      map.addSource("districts", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
        promoteId: "district_code",
      });
      map.addLayer({
        id: "districts-fill",
        type: "fill",
        source: "districts",
        paint: {
          "fill-color": [
            "interpolate",
            ["linear"],
            ["coalesce", ["get", "g_eff"], 0.45],
            ...DISPARITY_COLOR_STOPS.flat(),
          ],
          "fill-opacity": 0.82,
        },
      });
      map.addLayer({
        id: "districts-hatch",
        type: "fill",
        source: "districts",
        filter: ["==", ["get", "top_decile_deficit"], true],
        paint: { "fill-pattern": "top-decile-hatch", "fill-opacity": 0.45 },
      });
      map.addLayer({
        id: "districts-outline",
        type: "line",
        source: "districts",
        paint: {
          "line-color": [
            "case",
            ["boolean", ["feature-state", "hover"], false],
            "#2DD4BF",
            "rgba(230, 237, 243, 0.35)",
          ],
          "line-width": ["case", ["boolean", ["feature-state", "hover"], false], 2.0, 0.7],
        },
      });

      // Opt-in Highways layer
      map.addSource("highways", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addLayer({
        id: "highways-line",
        type: "line",
        source: "highways",
        layout: { visibility: "none" },
        paint: { "line-color": "#38BDF8", "line-width": 1.3, "line-opacity": 0.55 },
      });

      // Opt-in FASTag Toll Plazas
      map.addSource("tolls", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addLayer({
        id: "tolls-circle",
        type: "circle",
        source: "tolls",
        layout: { visibility: "none" },
        paint: {
          "circle-radius": 4.2,
          "circle-color": "#A78BFA",
          "circle-stroke-color": "#0E1217",
          "circle-stroke-width": 1,
        },
      });

      // Clustered Existing EV Chargers (default ON)
      map.addSource("chargers", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
        cluster: true,
        clusterMaxZoom: 10,
        clusterRadius: 42,
      });
      map.addLayer({
        id: "charger-clusters",
        type: "circle",
        source: "chargers",
        filter: ["has", "point_count"],
        paint: {
          "circle-color": [
            "step",
            ["get", "point_count"],
            "rgba(45, 212, 191, 0.85)",
            100,
            "rgba(56, 189, 248, 0.88)",
            500,
            "rgba(251, 191, 36, 0.90)",
          ],
          "circle-radius": ["step", ["get", "point_count"], 7, 100, 10, 500, 14],
          "circle-stroke-width": 3,
          "circle-stroke-color": "rgba(14, 18, 23, 0.72)",
        },
      });
      map.addLayer({
        id: "charger-points",
        type: "symbol",
        source: "chargers",
        filter: ["!", ["has", "point_count"]],
        layout: {
          "icon-image": ["concat", "charger-", ["coalesce", ["get", "charger_category"], "other"]],
          "icon-size": ["interpolate", ["linear"], ["zoom"], 4, 0.45, 10, 0.78, 14, 1.05],
          "icon-allow-overlap": true,
        },
      });

      // Interactions
      let hoveredStateId: string | number | null = null;
      let hoveredDistId: string | number | null = null;

      map.on("mousemove", "states-fill", (e) => {
        map.getCanvas().style.cursor = "pointer";
        const feat = e.features?.[0];
        const sc = String(feat?.properties?.state_code ?? "");
        if (!sc) return;
        if (hoveredStateId !== null && hoveredStateId !== sc) {
          map.setFeatureState({ source: "states", id: hoveredStateId }, { hover: false });
        }
        hoveredStateId = sc;
        map.setFeatureState({ source: "states", id: sc }, { hover: true });
        if (hoverTimerRef.current) window.clearTimeout(hoverTimerRef.current);
        hoverTimerRef.current = window.setTimeout(() => {
          onHoverRegion({ level: "state", id: sc });
        }, 120);
      });

      map.on("mouseleave", "states-fill", () => {
        map.getCanvas().style.cursor = "";
        if (hoveredStateId !== null) {
          map.setFeatureState({ source: "states", id: hoveredStateId }, { hover: false });
          hoveredStateId = null;
        }
        if (hoverTimerRef.current) window.clearTimeout(hoverTimerRef.current);
      });

      map.on("click", "states-fill", (e) => {
        const feat = e.features?.[0];
        if (!feat) return;
        const sc = String(feat.properties?.state_code ?? "");
        if (sc) {
          onSelectState(sc, bboxOfFeature(feat as GeoJSON.Feature));
        }
      });

      map.on("mousemove", "districts-fill", (e) => {
        map.getCanvas().style.cursor = "pointer";
        const feat = e.features?.[0];
        const dc = String(feat?.properties?.district_code ?? "");
        const stCode = String(feat?.properties?.state_code ?? "");
        const dn = String(feat?.properties?.district_name ?? dc);
        if (!dc) return;
        if (hoveredDistId !== null && hoveredDistId !== dc) {
          map.setFeatureState({ source: "districts", id: hoveredDistId }, { hover: false });
        }
        hoveredDistId = dc;
        map.setFeatureState({ source: "districts", id: dc }, { hover: true });
        if (hoverTimerRef.current) window.clearTimeout(hoverTimerRef.current);
        hoverTimerRef.current = window.setTimeout(() => {
          onHoverRegion({ level: "district", id: `${stCode}::${dn}` });
        }, 120);
      });

      map.on("mouseleave", "districts-fill", () => {
        map.getCanvas().style.cursor = "";
        if (hoveredDistId !== null) {
          map.setFeatureState({ source: "districts", id: hoveredDistId }, { hover: false });
          hoveredDistId = null;
        }
        if (hoverTimerRef.current) window.clearTimeout(hoverTimerRef.current);
      });

      map.on("click", "districts-fill", (e) => {
        const feat = e.features?.[0];
        if (!feat) return;
        const stCode = String(feat.properties?.state_code ?? "");
        const dn = String(feat.properties?.district_name ?? "");
        if (stCode && dn) {
          onSelectDistrict(`${stCode}::${dn}`);
        }
      });

      map.on("click", "charger-clusters", (e) => {
        const feats = map.queryRenderedFeatures(e.point, { layers: ["charger-clusters"] });
        const cid = feats[0]?.properties?.cluster_id as number | undefined;
        const src = map.getSource("chargers") as maplibregl.GeoJSONSource | undefined;
        if (cid !== undefined && src) {
          void src.getClusterExpansionZoom(cid).then((z) => {
            const coords = (feats[0].geometry as GeoJSON.Point).coordinates as [number, number];
            map.easeTo({ center: coords, zoom: z + 0.5, duration: reduced ? 0 : 450 });
          });
        }
      });

      map.on("click", "charger-points", (e) => {
        const p = e.features?.[0]?.properties;
        const coords = (e.features?.[0]?.geometry as GeoJSON.Point | undefined)?.coordinates as
          | [number, number]
          | undefined;
        if (!p || !coords) return;
        new maplibregl.Popup({ closeButton: true, maxWidth: "240px" })
          .setLngLat(coords)
          .setHTML(
            `<div style="font-size:12px">
              <div style="color:#2DD4BF;font-weight:700">${String(p.station_name || "EV Charger")}</div>
              <div style="color:#8B98A5;font-size:11px;margin-top:2px">${String(p.operator || "Public CPO")}</div>
              <div style="margin-top:4px;font-size:11px">${String(p.charger_summary || p.charger_category)}</div>
              <div style="color:#8B98A5;font-size:10px;margin-top:2px">${Number(p.total_connectors || 1)} connectors · ${Number(p.effective_supply_kwh_day || 0)} kWh/d capacity</div>
            </div>`,
          )
          .addTo(map);
      });

      setMapReady(true);
    });

    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
      setMapReady(false);
    };
  }, []);

  // Push states GeoJSON & apply Central Lens coloring
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady || !enrichedStatesGeo) return;
    const src = map.getSource("states") as maplibregl.GeoJSONSource | undefined;
    src?.setData(enrichedStatesGeo);

    // Switch fill color smoothly based on active lens
    if (lens === "disparity") {
      map.setPaintProperty("states-fill", "fill-color", [
        "interpolate",
        ["linear"],
        ["coalesce", ["get", "g_eff"], 0.45],
        ...DISPARITY_COLOR_STOPS.flat(),
      ]);
      map.setLayoutProperty("states-hatch", "visibility", "visible");
    } else if (lens === "proposals") {
      map.setPaintProperty("states-fill", "fill-color", [
        "match",
        ["get", "proposal_status"],
        "SUBMITTED",
        "#38BDF8",
        "RETURNED",
        "#F43F5E",
        "ALLOCATED",
        "#14B8A6",
        "PLAN_CONFIRMED",
        "#10B981",
        "IN_EXECUTION",
        "#2DD4BF",
        "COMPLETED",
        "#059669",
        "DRAFT",
        "#F59E0B",
        "#1F2937",
      ]);
      map.setLayoutProperty("states-hatch", "visibility", "none");
    } else if (lens === "allocation") {
      map.setPaintProperty("states-fill", "fill-color", [
        "interpolate",
        ["linear"],
        ["coalesce", ["get", "allocated_cr"], 0],
        0,
        "#1E293B",
        25,
        "#0F766E",
        100,
        "#14B8A6",
        250,
        "#2DD4BF",
        500,
        "#6EE7B7",
      ]);
      map.setLayoutProperty("states-hatch", "visibility", "none");
    } else if (lens === "progress") {
      map.setPaintProperty("states-fill", "fill-color", [
        "interpolate",
        ["linear"],
        ["coalesce", ["get", "progress_pct"], 0],
        0,
        "#334155",
        25,
        "#F59E0B",
        60,
        "#38BDF8",
        100,
        "#10B981",
      ]);
      map.setLayoutProperty("states-hatch", "visibility", "none");
    }
  }, [enrichedStatesGeo, lens, mapReady]);

  // Pulse once on top-5 changed states when switching to forecast year
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady || reduced || year <= 2026) return;
    let raf = 0;
    const start = performance.now();
    const animatePulse = (now: number) => {
      const elapsed = now - start;
      if (elapsed > 2400) {
        if (map.getLayer("states-top5-pulse")) {
          map.setPaintProperty("states-top5-pulse", "line-opacity", 0);
        }
        return;
      }
      const wave = 0.35 + 0.65 * Math.abs(Math.sin((elapsed / 1200) * Math.PI));
      if (map.getLayer("states-top5-pulse")) {
        map.setPaintProperty("states-top5-pulse", "line-opacity", wave);
        map.setPaintProperty("states-top5-pulse", "line-width", 1.8 + wave * 2.2);
      }
      raf = requestAnimationFrame(animatePulse);
    };
    raf = requestAnimationFrame(animatePulse);
    return () => cancelAnimationFrame(raf);
  }, [year, mapReady, reduced]);

  // Districts fade-in after state selection
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const src = map.getSource("districts") as maplibregl.GeoJSONSource | undefined;
    if (!selectedStateCode || !districtsGeo) {
      src?.setData({ type: "FeatureCollection", features: [] });
      map.setPaintProperty("states-fill", "fill-opacity", 0.78);
      if (!selectedStateCode) {
        map.fitBounds(INDIA_BOUNDS, { padding: 36, duration: reduced ? 0 : 650 });
      }
      return;
    }
    src?.setData(districtsGeo);
    map.setPaintProperty("states-fill", "fill-opacity", 0.2);

    // Zoom cleanly to selected state bbox if found in statesGeo
    const match = statesGeo?.features.find(
      (f) => String(f.properties?.state_code ?? "") === selectedStateCode,
    );
    const bbox = match ? bboxOfFeature(match) : undefined;
    if (bbox) {
      map.fitBounds(bbox, { padding: 72, duration: reduced ? 0 : 750 });
    }
  }, [selectedStateCode, districtsGeo, mapReady]);

  // Chargers, highways, tolls updates
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    if (chargersGeo) {
      const src = map.getSource("chargers") as maplibregl.GeoJSONSource | undefined;
      src?.setData(chargersGeo);
    }
    const vis = showChargers ? "visible" : "none";
    ["charger-clusters", "charger-points"].forEach((id) => {
      if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", vis);
    });
  }, [chargersGeo, showChargers, mapReady]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    if (highwaysGeo) {
      (map.getSource("highways") as maplibregl.GeoJSONSource | undefined)?.setData(highwaysGeo);
    }
    if (map.getLayer("highways-line")) {
      map.setLayoutProperty("highways-line", "visibility", showHighways ? "visible" : "none");
    }
  }, [highwaysGeo, showHighways, mapReady]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    if (tollPlazas.length > 0) {
      const fc: GeoJSON.FeatureCollection = {
        type: "FeatureCollection",
        features: tollPlazas
          .filter((t) => Number(t.latitude) && Number(t.longitude))
          .map((t) => ({
            type: "Feature",
            geometry: { type: "Point", coordinates: [Number(t.longitude), Number(t.latitude)] },
            properties: { name: String(t.plaza_name_report ?? "Toll Plaza") },
          })),
      };
      (map.getSource("tolls") as maplibregl.GeoJSONSource | undefined)?.setData(fc);
    }
    if (map.getLayer("tolls-circle")) {
      map.setLayoutProperty("tolls-circle", "visibility", showTolls ? "visible" : "none");
    }
  }, [tollPlazas, showTolls, mapReady]);

  // Compare Curtain Overlay Map (Now baseline on left side)
  useEffect(() => {
    if (!compareMode || !compareContainerRef.current) {
      if (compareMapRef.current) {
        compareMapRef.current.remove();
        compareMapRef.current = null;
        setCompareReady(false);
      }
      return;
    }
    const primary = mapRef.current;
    const cMap = new maplibregl.Map({
      container: compareContainerRef.current,
      style: makeBlankStyle(0),
      center: primary ? primary.getCenter() : [79.0, 22.0],
      zoom: primary ? primary.getZoom() : 4.2,
      interactive: false,
      attributionControl: false,
    });
    cMap.on("load", () => {
      registerMapPatternsAndIcons(cMap);
      cMap.addSource("now-states", {
        type: "geojson",
        data: compareNowGeo ?? { type: "FeatureCollection", features: [] },
      });
      cMap.addLayer({
        id: "now-states-fill",
        type: "fill",
        source: "now-states",
        paint: {
          "fill-color": [
            "interpolate",
            ["linear"],
            ["coalesce", ["get", "g_eff"], 0.45],
            ...DISPARITY_COLOR_STOPS.flat(),
          ],
          "fill-opacity": 0.85,
        },
      });
      cMap.addLayer({
        id: "now-states-line",
        type: "line",
        source: "now-states",
        paint: { "line-color": "rgba(230,237,243,0.3)", "line-width": 0.9 },
      });
      setCompareReady(true);
    });
    compareMapRef.current = cMap;

    const syncCamera = () => {
      if (!primary || !compareMapRef.current) return;
      compareMapRef.current.jumpTo({
        center: primary.getCenter(),
        zoom: primary.getZoom(),
        bearing: primary.getBearing(),
        pitch: primary.getPitch(),
      });
    };
    primary?.on("move", syncCamera);
    return () => {
      primary?.off("move", syncCamera);
      cMap.remove();
      compareMapRef.current = null;
      setCompareReady(false);
    };
  }, [compareMode]);

  useEffect(() => {
    if (compareReady && compareMapRef.current && compareNowGeo) {
      (compareMapRef.current.getSource("now-states") as maplibregl.GeoJSONSource | undefined)?.setData(
        compareNowGeo,
      );
    }
  }, [compareNowGeo, compareReady]);

  // Curtain drag pointer handlers
  useEffect(() => {
    if (!draggingCurtain) return;
    const onMove = (ev: MouseEvent) => {
      const pct = (ev.clientX / Math.max(1, window.innerWidth)) * 100;
      setCurtainPct(Math.max(12, Math.min(88, pct)));
    };
    const onUp = () => setDraggingCurtain(false);
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
  }, [draggingCurtain]);

  return (
    <div className="relative h-full w-full overflow-hidden bg-[#0E1217]">
      {/* Primary Interactive Official India Map */}
      <div ref={containerRef} className="absolute inset-0 h-full w-full" />

      {/* Compare Curtain Now-Layer Overlay */}
      {compareMode && (
        <div
          className="pointer-events-none absolute inset-0"
          style={{ clipPath: `inset(0 ${100 - curtainPct}% 0 0)` }}
        >
          <div ref={compareContainerRef} className="h-full w-full" />
          <div className="absolute bottom-24 left-1/4 rounded-md bg-[#0E1217]/90 border border-white/15 px-2.5 py-1 text-[11px] font-semibold text-teal-300">
            Now (2026 Observed)
          </div>
        </div>
      )}

      {/* Draggable Compare Handle */}
      {compareMode && (
        <div
          className="absolute inset-y-0 z-20 flex items-center"
          style={{ left: `${curtainPct}%`, transform: "translateX(-50%)" }}
        >
          <div className="h-full w-0.5 bg-[#2DD4BF] shadow-[0_0_12px_rgba(45,212,191,0.8)]" />
          <button
            type="button"
            aria-label="Drag comparison split"
            onMouseDown={() => setDraggingCurtain(true)}
            className="pointer-events-auto -ml-4 flex h-9 w-9 cursor-ew-resize items-center justify-center rounded-full bg-[#2DD4BF] text-[#0E1217] shadow-xl border-2 border-[#0E1217]"
          >
            <MoveHorizontal className="h-4 w-4" />
          </button>
          <div className="pointer-events-none absolute bottom-24 left-4 whitespace-nowrap rounded-md bg-[#0E1217]/90 border border-sky-400/35 px-2.5 py-1 text-[11px] font-semibold text-sky-300">
            Forecast {year}
          </div>
        </div>
      )}

      {/* Bottom Floating Legend + Layer Switcher */}
      <div className="pointer-events-none absolute bottom-4 left-4 right-14 z-20 flex flex-wrap items-end justify-between gap-3">
        <div className="pointer-events-auto ux-panel rounded-xl px-3.5 py-2.5 flex flex-wrap items-center gap-4 text-[11px]">
          {/* Dynamic Legend per Lens */}
          {lens === "disparity" && (
            <div className="flex items-center gap-2.5">
              <span className="flex items-center gap-1 text-[#8B98A5] font-medium">
                <span>Disparity Index</span>
                <MetricInfoButton
                  align="right"
                  spec={{
                    title: "Disparity Index Scale",
                    summary: "Regional charging stress from teal (well supplied) to crimson (critical shortage).",
                    formula: "0.55 × Capacity Deficit + 0.25 × Coverage Gap + 0.20 × Accessibility",
                  }}
                />
              </span>
              <span className="text-teal-300">Supplied</span>
              <div
                className="h-2.5 w-28 rounded-full"
                style={{
                  background: "linear-gradient(90deg, #14B8A6 0%, #475569 45%, #F59E0B 68%, #DC2626 100%)",
                }}
              />
              <span className="text-rose-400">Deficit</span>
              <span className="flex items-center gap-1.5 border-l border-white/15 pl-2.5 text-[#8B98A5]">
                <span
                  className="inline-block h-2.5 w-2.5 rounded-sm border border-white/30"
                  style={{
                    backgroundImage:
                      "repeating-linear-gradient(-45deg, rgba(255,255,255,0.45) 0 1.5px, transparent 1.5px 4px)",
                  }}
                />
                <span>Top-decile</span>
              </span>
            </div>
          )}
          {lens === "proposals" && (
            <div className="flex items-center gap-3 text-[11px]">
              <span className="text-[#8B98A5]">Proposals:</span>
              <span className="flex items-center gap-1.5 text-sky-300">
                <span className="h-2 w-2 rounded-full bg-sky-400" /> Submitted
              </span>
              <span className="flex items-center gap-1.5 text-emerald-300">
                <span className="h-2 w-2 rounded-full bg-emerald-400" /> Allocated
              </span>
              <span className="flex items-center gap-1.5 text-rose-300">
                <span className="h-2 w-2 rounded-full bg-rose-400" /> Returned
              </span>
            </div>
          )}
          {lens === "allocation" && (
            <div className="flex items-center gap-2">
              <span className="text-[#8B98A5]">Sanctioned Split (₹ Cr):</span>
              <span className="text-slate-400">₹0</span>
              <div className="h-2.5 w-24 rounded-full bg-gradient-to-r from-[#1E293B] via-[#14B8A6] to-[#6EE7B7]" />
              <span className="text-emerald-300">₹500+ Cr</span>
            </div>
          )}
          {lens === "progress" && (
            <div className="flex items-center gap-2">
              <span className="text-[#8B98A5]">Execution Progress:</span>
              <span className="text-amber-300">Installing</span>
              <div className="h-2.5 w-20 rounded-full bg-gradient-to-r from-[#334155] via-[#F59E0B] to-[#10B981]" />
              <span className="text-emerald-300">100%</span>
            </div>
          )}

          {/* Opt-in Map Layers Menu */}
          <div className="relative border-l border-white/15 pl-3">
            <button
              type="button"
              onClick={() => setLayerMenuOpen((o) => !o)}
              className="flex items-center gap-1.5 text-[#E6EDF3] hover:text-[#2DD4BF] font-medium"
            >
              <Layers className="h-3.5 w-3.5 text-[#2DD4BF]" />
              <span>Layers</span>
              <ChevronDown className="h-3.5 w-3.5 text-[#8B98A5]" />
            </button>
            {layerMenuOpen && (
              <div className="ux-fade-up absolute bottom-9 left-0 w-52 rounded-xl bg-[#151B22] border border-white/15 p-2.5 shadow-2xl space-y-2 z-40">
                <label className="flex items-center justify-between text-xs text-[#E6EDF3] cursor-pointer">
                  <span>EV Chargers (Clusters)</span>
                  <input
                    type="checkbox"
                    checked={showChargers}
                    onChange={(e) => setShowChargers(e.target.checked)}
                    className="accent-[#2DD4BF]"
                  />
                </label>
                <label className="flex items-center justify-between text-xs text-[#E6EDF3] cursor-pointer">
                  <span>National Highways</span>
                  <input
                    type="checkbox"
                    checked={showHighways}
                    onChange={(e) => setShowHighways(e.target.checked)}
                    className="accent-[#2DD4BF]"
                  />
                </label>
                <label className="flex items-center justify-between text-xs text-[#E6EDF3] cursor-pointer">
                  <span>FASTag Toll Plazas</span>
                  <input
                    type="checkbox"
                    checked={showTolls}
                    onChange={(e) => setShowTolls(e.target.checked)}
                    className="accent-[#2DD4BF]"
                  />
                </label>
              </div>
            )}
          </div>

          {selectedStateCode && (
            <button
              type="button"
              onClick={onResetNational}
              className="flex items-center gap-1 border-l border-white/15 pl-3 text-[#2DD4BF] hover:underline"
            >
              <Maximize2 className="h-3 w-3" />
              <span>All India</span>
            </button>
          )}
        </div>

        <div className="pointer-events-auto rounded-lg bg-[#0E1217]/80 border border-white/10 px-2.5 py-1 text-[10px] text-[#8B98A5] tabular-nums">
          Official India Boundaries · Data as of {dataAsOf} · {tier}
          {selectedDistrictCode ? " · District Pinned" : ""}
        </div>
      </div>
    </div>
  );
};
