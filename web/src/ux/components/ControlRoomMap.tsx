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
import { useTheme } from "../ThemeContext";
import { MetricInfoButton } from "./MetricInfoButton";

interface ControlRoomMapProps {
  statesGeo: GeoJSON.FeatureCollection | null;
  compareNowGeo: GeoJSON.FeatureCollection | null;
  districtsGeo: GeoJSON.FeatureCollection | null;
  chargersGeo: GeoJSON.FeatureCollection | null;
  highwaysGeo: GeoJSON.FeatureCollection | null;
  tollPlazas: Record<string, unknown>[];
  demandHexesGeo?: GeoJSON.FeatureCollection | null;
  gapHexesGeo?: GeoJSON.FeatureCollection | null;
  policyGapsGeo?: GeoJSON.FeatureCollection | null;
  recommendedSitesGeo?: GeoJSON.FeatureCollection | null;
  selectedStateCode: string | null;
  selectedDistrictCode: string | null;
  highlightedStateCode: string | null;
  lens: MapLens;
  proposals: Proposal[];
  allocationPreview: AllocationPreview | null;
  monitorProgress: MonitorProgress | null;
  compareMode: boolean;
  year: number;
  leftInsetPx?: number;
  rightInsetPx?: number;
  onHoverRegion: (info: { level: "state" | "district"; id: string } | null) => void;
  onSelectState: (stateCode: string, bounds?: [[number, number], [number, number]]) => void;
  onSelectDistrict: (districtCode: string) => void;
  onResetNational: () => void;
}

const INDIA_BOUNDS: [[number, number], [number, number]] = [
  [67.2, 6.2],
  [97.8, 37.6],
];

function makeBlankStyle(durationMs: number, isLight: boolean): maplibregl.StyleSpecification {
  return {
    version: 8,
    transition: { duration: durationMs, delay: 0 },
    sources: {},
    layers: [
      {
        id: "ocean-bg",
        type: "background",
        paint: { "background-color": isLight ? "#F3F5F7" : "#101519" },
      },
    ],
  };
}

function getControlRoomMapPalette(isLight: boolean) {
  return {
    ocean: isLight ? "#F3F5F7" : "#101519",
    casing: isLight ? "#FFFFFF" : "#151B20",
    stateDefaultOutline: isLight ? "rgba(21, 27, 32, 0.36)" : "rgba(238, 242, 246, 0.38)",
    distDefaultOutline: isLight ? "rgba(21, 27, 32, 0.34)" : "rgba(238, 242, 246, 0.36)",
    hoverOutline: isLight ? "#151B20" : "#EEF2F6",
    selectedOutline: isLight ? "#2F6B3E" : "#A3C9A5",
    highlightOutline: isLight ? "#A36A14" : "#E5AD55",
    highway: isLight ? "#2F6B3E" : "#A3C9A5",
    strokeContrast: isLight ? "#FFFFFF" : "#101519",
    tollStroke: isLight ? "#FFFFFF" : "#151B20",
    slowCharger: isLight ? "#2B3640" : "#EEF2F6",
    fastCharger: isLight ? "#266E4F" : "#78B99A",
    dcFastCharger: isLight ? "#A36A14" : "#E5AD55",
    dcUltraCharger: isLight ? "#B83E30" : "#E47768",
    otherCharger: isLight ? "#2F6B3E" : "#A3C9A5",
    inactiveFill: isLight ? "#E4EAEF" : "#232C34",
    nowLine: isLight ? "rgba(21, 27, 32, 0.30)" : "rgba(238, 242, 246, 0.28)",
  };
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

export const ControlRoomMap: React.FC<ControlRoomMapProps> = ({
  statesGeo,
  compareNowGeo,
  districtsGeo,
  chargersGeo,
  highwaysGeo,
  tollPlazas,
  demandHexesGeo = null,
  gapHexesGeo = null,
  policyGapsGeo = null,
  recommendedSitesGeo = null,
  selectedStateCode,
  selectedDistrictCode,
  highlightedStateCode,
  lens,
  proposals,
  allocationPreview,
  monitorProgress,
  compareMode,
  year,
  leftInsetPx = 0,
  rightInsetPx = 0,
  onHoverRegion,
  onSelectState,
  onSelectDistrict,
  onResetNational,
}) => {
  const reduced = usePrefersReducedMotion();
  const { isLight } = useTheme();
  const isLightRef = useRef(isLight);
  isLightRef.current = isLight;
  const containerRef = useRef<HTMLDivElement | null>(null);
  const compareContainerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const compareMapRef = useRef<maplibregl.Map | null>(null);
  const hoverTimerRef = useRef<number | null>(null);
  const [mapReady, setMapReady] = useState(false);
  const [compareReady, setCompareReady] = useState(false);

  const [layerMenuOpen, setLayerMenuOpen] = useState(false);
  const [showChargers, setShowChargers] = useState(true);
  const [showHighways, setShowHighways] = useState(false);
  const [showTolls, setShowTolls] = useState(false);
  const [showDemandHexes, setShowDemandHexes] = useState(false);
  const [showGapHexes, setShowGapHexes] = useState(false);
  const [showPolicyGaps, setShowPolicyGaps] = useState(true);
  const [showRecommendedSites, setShowRecommendedSites] = useState(true);
  const [curtainPct, setCurtainPct] = useState(50);
  const [draggingCurtain, setDraggingCurtain] = useState(false);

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
        props.is_selected = selectedStateCode === sc ? 1 : 0;
        props.is_highlighted = highlightedStateCode === sc ? 1 : 0;
        return { ...f, properties: props };
      }),
    };
  }, [statesGeo, proposals, allocationPreview, monitorProgress, selectedStateCode, highlightedStateCode]);

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const map = new maplibregl.Map({
      container: containerRef.current,
      style: makeBlankStyle(reduced ? 0 : 850, isLightRef.current),
      bounds: INDIA_BOUNDS,
      fitBoundsOptions: { padding: 36 },
      minZoom: 3.4,
      maxZoom: 15,
      antialias: true,
      attributionControl: false,
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");

    map.on("load", () => {
      map.addSource("states", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
        promoteId: "state_code",
        tolerance: 0.06,
        buffer: 256,
      });
      map.addLayer({
        id: "states-fill",
        type: "fill",
        source: "states",
        paint: {
          "fill-antialias": true,
          "fill-color": [
            "interpolate",
            ["linear"],
            ["coalesce", ["get", "g_eff"], 0.45],
            ...DISPARITY_COLOR_STOPS.flat(),
          ],
          "fill-opacity": 0.92,
        },
      });
      map.addLayer({
        id: "states-casing",
        type: "line",
        source: "states",
        layout: { "line-join": "round", "line-cap": "round" },
        paint: {
          "line-color": "#151B20",
          "line-width": [
            "case",
            ["boolean", ["feature-state", "hover"], false],
            1.75,
            ["==", ["get", "is_selected"], 1],
            3.0,
            ["==", ["get", "is_highlighted"], 1],
            3.0,
            1.3,
          ],
          "line-opacity": 0.85,
          "line-blur": 0.2,
        },
      });
      map.addLayer({
        id: "states-outline",
        type: "line",
        source: "states",
        layout: { "line-join": "round", "line-cap": "round" },
        paint: {
          "line-color": [
            "case",
            ["==", ["get", "is_selected"], 1],
            "#A3C9A5",
            ["==", ["get", "is_highlighted"], 1],
            "#E5AD55",
            ["boolean", ["feature-state", "hover"], false],
            "#EEF2F6",
            "rgba(238, 242, 246, 0.38)",
          ],
          "line-width": [
            "case",
            ["==", ["get", "is_selected"], 1],
            2.2,
            ["==", ["get", "is_highlighted"], 1],
            2.2,
            ["boolean", ["feature-state", "hover"], false],
            1.15,
            0.65,
          ],
          "line-opacity": 1,
          "line-blur": 0.15,
        },
      });
      map.addLayer({
        id: "states-top5-pulse",
        type: "line",
        source: "states",
        filter: ["==", ["get", "top_5_changed"], true],
        paint: {
          "line-color": "#A3C9A5",
          "line-width": 2.2,
          "line-opacity": 0,
        },
      });

      // Districts layer (fades in when state is selected)
      map.addSource("districts", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
        promoteId: "district_code",
        tolerance: 0.06,
        buffer: 256,
      });
      map.addLayer({
        id: "districts-fill",
        type: "fill",
        source: "districts",
        paint: {
          "fill-antialias": true,
          "fill-color": [
            "interpolate",
            ["linear"],
            ["coalesce", ["get", "g_eff"], 0.45],
            ...DISPARITY_COLOR_STOPS.flat(),
          ],
          "fill-opacity": 0.90,
        },
      });
      map.addLayer({
        id: "districts-casing",
        type: "line",
        source: "districts",
        layout: { "line-join": "round", "line-cap": "round" },
        paint: {
          "line-color": "#151B20",
          "line-width": [
            "case",
            ["boolean", ["feature-state", "hover"], false],
            1.6,
            ["==", ["get", "is_selected"], 1],
            2.6,
            1.1,
          ],
          "line-opacity": 0.85,
          "line-blur": 0.15,
        },
      });
      map.addLayer({
        id: "districts-outline",
        type: "line",
        source: "districts",
        layout: { "line-join": "round", "line-cap": "round" },
        paint: {
          "line-color": [
            "case",
            ["==", ["get", "is_selected"], 1],
            "#A3C9A5",
            ["boolean", ["feature-state", "hover"], false],
            "#EEF2F6",
            "rgba(238, 242, 246, 0.36)",
          ],
          "line-width": [
            "case",
            ["==", ["get", "is_selected"], 1],
            2.2,
            ["boolean", ["feature-state", "hover"], false],
            1.05,
            0.55,
          ],
          "line-opacity": 1,
        },
      });

      // Opt-in Highways layer
      map.addSource("highways", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addLayer({
        id: "highways-line",
        type: "line",
        source: "highways",
        layout: { visibility: "none" },
        paint: { "line-color": "#A3C9A5", "line-width": 1.3, "line-opacity": 0.55 },
      });

      // Opt-in FASTag Toll Plazas
      map.addSource("tolls", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addLayer({
        id: "tolls-circle",
        type: "circle",
        source: "tolls",
        layout: { visibility: "none" },
        paint: {
          "circle-radius": 3.5,
          "circle-color": "#E5AD55",
          "circle-stroke-color": "#151B20",
          "circle-stroke-width": 1,
        },
      });

      // Direct, crisp, individual EV Charger pinpoints across the entire map
      map.addSource("chargers", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      map.addLayer({
        id: "charger-points",
        type: "circle",
        source: "chargers",
        paint: {
          "circle-radius": [
            "interpolate",
            ["linear"],
            ["zoom"],
            3.5,
            1.1,
            6.5,
            1.8,
            10,
            3.0,
            14,
            4.5,
          ],
          "circle-color": [
            "match",
            ["coalesce", ["get", "c"], ["get", "charger_category"], "other"],
            "ac_slow",
            "#EEF2F6",
            "ac_fast",
            "#78B99A",
            "dc_fast",
            "#E5AD55",
            "dc_ultra",
            "#E47768",
            "#A3C9A5",
          ],
          "circle-opacity": 0.94,
          "circle-stroke-color": "#141517",
          "circle-stroke-width": [
            "interpolate",
            ["linear"],
            ["zoom"],
            4,
            0,
            8,
            0.5,
          ],
        },
      });

      // RecSys v2 Layer 1: Demand Hexes (H3 res-8 centroids scaled by kWh/day)
      map.addSource("demand-hexes", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addLayer({
        id: "demand-hexes-circle",
        type: "circle",
        source: "demand-hexes",
        layout: { visibility: "none" },
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 2.0, 9, 5.0, 12, 8.0],
          "circle-color": "#F59E0B",
          "circle-opacity": 0.48,
        },
      });

      // RecSys v2 Layer 2: Gap Hexes (E2SFCA gap_score in [0,1])
      map.addSource("gap-hexes", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addLayer({
        id: "gap-hexes-circle",
        type: "circle",
        source: "gap-hexes",
        layout: { visibility: "none" },
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 2.5, 9, 5.5, 12, 8.5],
          "circle-color": [
            "interpolate",
            ["linear"],
            ["coalesce", ["get", "gap_score"], 0.5],
            0.0,
            "#38BDF8",
            0.5,
            "#A855F7",
            1.0,
            "#F43F5E",
          ],
          "circle-opacity": 0.58,
        },
      });

      // RecSys v2 Layer 3: Policy Gaps (RED uncovered urban grids & highway/HDV spacing)
      map.addSource("policy-gaps", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addLayer({
        id: "policy-gaps-fill",
        type: "fill",
        source: "policy-gaps",
        filter: ["==", ["geometry-type"], "Polygon"],
        paint: {
          "fill-color": "#EF4444",
          "fill-opacity": 0.34,
        },
      });
      map.addLayer({
        id: "policy-gaps-line",
        type: "line",
        source: "policy-gaps",
        paint: {
          "line-color": "#EF4444",
          "line-width": 2.4,
          "line-opacity": 0.9,
        },
      });

      // RecSys v2 Layer 4: Recommended Sites with popup
      map.addSource("recommended-sites", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addLayer({
        id: "recommended-sites-circle",
        type: "circle",
        source: "recommended-sites",
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, 4.0, 8, 6.5, 12, 9.5],
          "circle-color": "#10B981",
          "circle-stroke-color": [
            "case",
            ["==", ["get", "needs_manual_check"], true],
            "#F59E0B",
            "#FFFFFF",
          ],
          "circle-stroke-width": 2.0,
          "circle-opacity": 0.95,
        },
      });

      // Interactions
      let hoveredStateId: string | number | null = null;
      let hoveredDistId: string | number | null = null;

      map.on("mousemove", "states-fill", (e) => {
        if (map.queryRenderedFeatures(e.point, { layers: ["districts-fill"] }).length > 0) {
          return;
        }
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
        if (
          map.queryRenderedFeatures(e.point, {
            layers: ["districts-fill", "charger-points", "recommended-sites-circle"],
          }).length > 0
        ) {
          return;
        }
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
        if (
          map.queryRenderedFeatures(e.point, {
            layers: ["charger-points", "recommended-sites-circle"],
          }).length > 0
        ) {
          return;
        }
        const feat = e.features?.[0];
        if (!feat) return;
        const stCode = String(feat.properties?.state_code ?? "");
        const dn = String(feat.properties?.district_name ?? "");
        if (stCode && dn) {
          onSelectDistrict(`${stCode}::${dn}`);
        }
      });

      map.on("mouseenter", "charger-points", () => {
        map.getCanvas().style.cursor = "pointer";
      });

      map.on("mouseenter", "recommended-sites-circle", () => {
        map.getCanvas().style.cursor = "pointer";
      });
      map.on("mouseleave", "recommended-sites-circle", () => {
        map.getCanvas().style.cursor = "";
      });
      map.on("click", "recommended-sites-circle", (e) => {
        const p = e.features?.[0]?.properties;
        const coords = (e.features?.[0]?.geometry as GeoJSON.Point | undefined)?.coordinates as
          | [number, number]
          | undefined;
        if (!p || !coords) return;
        let reasons: string[] = [];
        try {
          reasons =
            typeof p.reason_codes === "string"
              ? (JSON.parse(p.reason_codes) as string[])
              : ((p.reason_codes as string[]) ?? []);
        } catch {
          reasons = [];
        }
        let mixObj: Record<string, number> = {};
        try {
          mixObj =
            typeof p.charger_mix === "string"
              ? (JSON.parse(p.charger_mix) as Record<string, number>)
              : ((p.charger_mix as Record<string, number>) ?? {});
        } catch {
          mixObj = {};
        }
        const mixTxt = Object.entries(mixObj)
          .map(([k, v]) => `${v}×${k}`)
          .join(", ");
        const needsCheck = p.needs_manual_check === true || p.needs_manual_check === "true";
        const badge = needsCheck
          ? `<span style="background:#78350F;color:#FDE68A;padding:2px 6px;border-radius:4px;font-size:10px;font-weight:700">NEEDS MANUAL CHECK</span>`
          : `<span style="background:#064E3B;color:#6EE7B7;padding:2px 6px;border-radius:4px;font-size:10px;font-weight:700">VERIFIED READY</span>`;
        const costLakh = (Number(p.total_cost_inr ?? p.estimated_capex_inr ?? 0) / 100000).toFixed(2);
        const reasonsHtml = reasons.slice(0, 3).map((r) => `<li>${r}</li>`).join("");

        new maplibregl.Popup({ closeButton: true, maxWidth: "300px" })
          .setLngLat(coords)
          .setHTML(
            `<div style="font-size:12px;color:#E2E8F0;line-height:1.4">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
                <strong style="color:#34D399">#${Number(p.rank ?? 1)} · ${String(p.poi_name || "Recommended Site")}</strong>
              </div>
              <div style="margin-top:4px">${badge}</div>
              <div style="margin-top:6px;font-size:11px">
                <div><strong>Score:</strong> ${(Number(p.score ?? 0) * 100).toFixed(1)}% · <strong>Confidence:</strong> ${String(p.confidence || "B")}</div>
                <div><strong>Charger Mix:</strong> ${mixTxt || "N/A"} (${Number(p.kw_total ?? 0).toFixed(1)} kW)</div>
                <div><strong>Est. Cost:</strong> ₹${costLakh} L · <strong>Grid Tier:</strong> ${String(p.grid_tier || "N/A")}</div>
              </div>
              <ul style="margin:6px 0 0 14px;padding:0;font-size:10.5px;color:#CBD5E1">${reasonsHtml}</ul>
            </div>`,
          )
          .addTo(map);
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
              <div style="color:var(--ux-accent-text);font-weight:700">${String(p.n || p.station_name || "EV Charger")}</div>
              <div style="color:var(--ux-muted);font-size:11px;margin-top:2px">${String(p.o || p.operator || "Public CPO")}</div>
              <div style="margin-top:4px;font-size:11px;text-transform:uppercase;color:var(--ux-text)">${String(p.c || p.charger_category || "charger").replace("_", " ")}</div>
              <div style="color:var(--ux-muted);font-size:10px;margin-top:2px">${Number(p.k || p.total_connectors || 1)} connectors · ${Number(p.p || p.effective_supply_kwh_day || 0)} kWh/d capacity</div>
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
    const pal = getControlRoomMapPalette(isLight);

    if (lens === "disparity") {
      map.setPaintProperty("states-fill", "fill-color", [
        "interpolate",
        ["linear"],
        ["coalesce", ["get", "g_eff"], 0.45],
        ...DISPARITY_COLOR_STOPS.flat(),
      ]);
    } else if (lens === "proposals") {
      map.setPaintProperty("states-fill", "fill-color", [
        "match",
        ["get", "proposal_status"],
        "SUBMITTED",
        "#A3C9A5",
        "RETURNED",
        "#E47768",
        "ALLOCATED",
        "#78B99A",
        "PLAN_CONFIRMED",
        "#5D9E80",
        "IN_EXECUTION",
        "#A3C9A5",
        "COMPLETED",
        "#3A7A63",
        "DRAFT",
        "#E5AD55",
        pal.inactiveFill,
      ]);
    } else if (lens === "allocation") {
      map.setPaintProperty("states-fill", "fill-color", [
        "interpolate",
        ["linear"],
        ["coalesce", ["get", "allocated_cr"], 0],
        0,
        pal.inactiveFill,
        5,
        "#3A7A63",
        20,
        "#5D9E80",
        50,
        "#78B99A",
        120,
        "#A3C9A5",
      ]);
    } else if (lens === "progress") {
      map.setPaintProperty("states-fill", "fill-color", [
        "interpolate",
        ["linear"],
        ["coalesce", ["get", "progress_pct"], 0],
        0,
        pal.inactiveFill,
        25,
        "#E5AD55",
        60,
        "#A3C9A5",
        100,
        "#78B99A",
      ]);
    }
  }, [enrichedStatesGeo, lens, mapReady, isLight]);

  // Keep MapLibre canvas, outlines, and charger points synced with Light / Dark theme
  useEffect(() => {
    const map = mapRef.current;
    const pal = getControlRoomMapPalette(isLight);
    if (map && mapReady) {
      map.setPaintProperty("ocean-bg", "background-color", pal.ocean);
      map.setPaintProperty("states-casing", "line-color", pal.casing);
      map.setPaintProperty("states-outline", "line-color", [
        "case",
        ["==", ["get", "is_selected"], 1],
        pal.selectedOutline,
        ["==", ["get", "is_highlighted"], 1],
        pal.highlightOutline,
        ["boolean", ["feature-state", "hover"], false],
        pal.hoverOutline,
        pal.stateDefaultOutline,
      ]);
      map.setPaintProperty("districts-casing", "line-color", pal.casing);
      map.setPaintProperty("districts-outline", "line-color", [
        "case",
        ["==", ["get", "is_selected"], 1],
        pal.selectedOutline,
        ["boolean", ["feature-state", "hover"], false],
        pal.hoverOutline,
        pal.distDefaultOutline,
      ]);
      map.setPaintProperty("highways-line", "line-color", pal.highway);
      map.setPaintProperty("tolls-circle", "circle-stroke-color", pal.tollStroke);
      map.setPaintProperty("charger-points", "circle-stroke-color", pal.strokeContrast);
      map.setPaintProperty("charger-points", "circle-color", [
        "match",
        ["coalesce", ["get", "c"], ["get", "charger_category"], "other"],
        "ac_slow",
        pal.slowCharger,
        "ac_fast",
        pal.fastCharger,
        "dc_fast",
        pal.dcFastCharger,
        "dc_ultra",
        pal.dcUltraCharger,
        pal.otherCharger,
      ]);
    }
    const cMap = compareMapRef.current;
    if (cMap && compareReady) {
      cMap.setPaintProperty("ocean-bg", "background-color", pal.ocean);
      cMap.setPaintProperty("now-states-line", "line-color", pal.nowLine);
    }
  }, [isLight, mapReady, compareReady]);

  // Subtle pulse on top-5 changed regions when switching to forecast year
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
    if (!selectedStateCode || !districtsGeo || districtsGeo.features.length === 0) {
      src?.setData({ type: "FeatureCollection", features: [] });
      map.setFilter("states-fill", null);
      map.setFilter("states-casing", null);
      map.setFilter("states-outline", null);
      map.setPaintProperty("states-fill", "fill-opacity", 0.92);
      if (!selectedStateCode) {
        map.fitBounds(INDIA_BOUNDS, { padding: 36, duration: reduced ? 0 : 650 });
      }
      return;
    }
    const enrichedDistricts: GeoJSON.FeatureCollection = {
      type: "FeatureCollection",
      features: districtsGeo.features.map((f) => {
        const props = { ...(f.properties ?? {}) };
        const stCode = String(props.state_code ?? "");
        const dn = String(props.district_name ?? "");
        const key = `${stCode}::${dn}`;
        props.is_selected = selectedDistrictCode === key ? 1 : 0;
        return { ...f, properties: props };
      }),
    };
    src?.setData(enrichedDistricts);

    // Hide the simplified state boundary for the selected state once its districts are rendered
    // so mismatched state vs district coastline/border vertices never create double-line gaps.
    const hideSelectedState: maplibregl.FilterSpecification = [
      "!=",
      ["get", "state_code"],
      selectedStateCode,
    ];
    map.setFilter("states-fill", hideSelectedState);
    map.setFilter("states-casing", hideSelectedState);
    map.setFilter("states-outline", hideSelectedState);

    if (selectedDistrictCode) {
      map.setPaintProperty("states-fill", "fill-opacity", 0.12);
      map.setPaintProperty("districts-fill", "fill-opacity", [
        "case",
        ["==", ["get", "is_selected"], 1],
        0.94,
        0.28,
      ]);
      const dMatch = enrichedDistricts.features.find((f) => f.properties?.is_selected === 1);
      const dBbox = dMatch ? bboxOfFeature(dMatch) : undefined;
      if (dBbox) {
        map.fitBounds(dBbox, { padding: 110, duration: reduced ? 0 : 750, maxZoom: 11.2 });
        return;
      }
    }

    map.setPaintProperty("states-fill", "fill-opacity", 0.22);
    map.setPaintProperty("districts-fill", "fill-opacity", 0.90);

    const match = statesGeo?.features.find(
      (f) => String(f.properties?.state_code ?? "") === selectedStateCode,
    );
    const bbox = match ? bboxOfFeature(match) : undefined;
    if (bbox) {
      map.fitBounds(bbox, { padding: 72, duration: reduced ? 0 : 750 });
    }
  }, [selectedStateCode, selectedDistrictCode, districtsGeo, mapReady]);

  // Chargers, highways, tolls updates
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    if (chargersGeo) {
      const src = map.getSource("chargers") as maplibregl.GeoJSONSource | undefined;
      src?.setData(chargersGeo);
    }
    if (map.getLayer("charger-points")) {
      map.setLayoutProperty("charger-points", "visibility", showChargers ? "visible" : "none");
    }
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

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const emptyFc: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };
    (map.getSource("demand-hexes") as maplibregl.GeoJSONSource | undefined)?.setData(
      demandHexesGeo ?? emptyFc,
    );
    if (map.getLayer("demand-hexes-circle")) {
      map.setLayoutProperty(
        "demand-hexes-circle",
        "visibility",
        showDemandHexes && demandHexesGeo ? "visible" : "none",
      );
    }
    (map.getSource("gap-hexes") as maplibregl.GeoJSONSource | undefined)?.setData(
      gapHexesGeo ?? emptyFc,
    );
    if (map.getLayer("gap-hexes-circle")) {
      map.setLayoutProperty(
        "gap-hexes-circle",
        "visibility",
        showGapHexes && gapHexesGeo ? "visible" : "none",
      );
    }
    (map.getSource("policy-gaps") as maplibregl.GeoJSONSource | undefined)?.setData(
      policyGapsGeo ?? emptyFc,
    );
    const pgVis = showPolicyGaps && policyGapsGeo ? "visible" : "none";
    if (map.getLayer("policy-gaps-fill")) map.setLayoutProperty("policy-gaps-fill", "visibility", pgVis);
    if (map.getLayer("policy-gaps-line")) map.setLayoutProperty("policy-gaps-line", "visibility", pgVis);

    (map.getSource("recommended-sites") as maplibregl.GeoJSONSource | undefined)?.setData(
      recommendedSitesGeo ?? emptyFc,
    );
    if (map.getLayer("recommended-sites-circle")) {
      map.setLayoutProperty(
        "recommended-sites-circle",
        "visibility",
        showRecommendedSites && recommendedSitesGeo ? "visible" : "none",
      );
    }
  }, [
    demandHexesGeo,
    gapHexesGeo,
    policyGapsGeo,
    recommendedSitesGeo,
    showDemandHexes,
    showGapHexes,
    showPolicyGaps,
    showRecommendedSites,
    mapReady,
  ]);

  // Compare Curtain Overlay Map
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
      style: makeBlankStyle(0, isLightRef.current),
      center: primary ? primary.getCenter() : [79.0, 22.0],
      zoom: primary ? primary.getZoom() : 4.2,
      interactive: false,
      attributionControl: false,
    });
    cMap.on("load", () => {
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
          "fill-opacity": 0.86,
        },
      });
      cMap.addLayer({
        id: "now-states-line",
        type: "line",
        source: "now-states",
        paint: { "line-color": "rgba(229, 224, 214, 0.30)", "line-width": 1.0 },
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
    <div
      className="relative h-full w-full overflow-hidden bg-canvas"
      style={
        {
          "--map-right-inset": `${rightInsetPx + 12}px`,
        } as React.CSSProperties
      }
    >
      {/* Primary Interactive Official India Map */}
      <div ref={containerRef} className="absolute inset-0 h-full w-full" />

      {/* Compare Curtain Now-Layer Overlay */}
      {compareMode && (
        <div
          className="pointer-events-none absolute inset-0"
          style={{ clipPath: `inset(0 ${100 - curtainPct}% 0 0)` }}
        >
          <div ref={compareContainerRef} className="h-full w-full" />
          <div className="absolute bottom-24 left-1/4 rounded-sm bg-rail/95 border border-ash px-2.5 py-1 text-[11px] font-semibold text-sage shadow">
            Now (Present Baseline)
          </div>
        </div>
      )}

      {/* Draggable Compare Handle */}
      {compareMode && (
        <div
          className="absolute inset-y-0 z-20 flex items-center"
          style={{ left: `${curtainPct}%`, transform: "translateX(-50%)" }}
        >
          <div className="h-full w-0.5 bg-champagne" />
          <button
            type="button"
            aria-label="Drag comparison split"
            onMouseDown={() => setDraggingCurtain(true)}
            className="pointer-events-auto -ml-4 flex h-9 w-9 cursor-ew-resize items-center justify-center rounded-full bg-champagne text-[#0E1418] shadow-lg border-2 border-rail"
          >
            <MoveHorizontal className="h-4 w-4" />
          </button>
          <div className="pointer-events-none absolute bottom-24 left-4 whitespace-nowrap rounded-sm bg-rail/95 border border-ash px-2.5 py-1 text-[11px] font-semibold text-gold-text shadow">
            Forecast {year}
          </div>
        </div>
      )}

      {/* Bottom Floating Legend + Layer Switcher */}
      <div
        className="pointer-events-none absolute bottom-3 z-20 flex flex-wrap items-end justify-between gap-3 transition-[left,right] duration-200"
        style={{
          left: `${leftInsetPx + 14}px`,
          right: `${rightInsetPx + 58}px`,
        }}
      >
        <div className="pointer-events-auto rounded bg-rail/50 backdrop-blur-lg border border-ash divide-x divide-ash flex flex-wrap items-center text-xs shadow-2xl">
          <div className="px-3.5 py-2 flex items-center">
            {lens === "disparity" && (
              <div className="flex items-center gap-2.5">
                <span className="flex items-center gap-1 text-stone font-medium">
                  <span>Disparity Index</span>
                  <MetricInfoButton
                    align="right"
                    spec={{
                      title: "Disparity Index Scale",
                      summary: "Regional charging stress from supply green (well supplied) to deficit coral (severe deficit).",
                      formula: "0.55 × Capacity Deficit + 0.25 × Coverage Gap + 0.20 × Accessibility",
                    }}
                  />
                </span>
                <span className="text-sage font-medium">Supplied</span>
                <div
                  className="h-2.5 w-32 rounded-full"
                  style={{
                    background:
                      "linear-gradient(90deg, #3A7A63 0%, #78B99A 25%, #A8BC88 45%, #E5AD55 62%, #E5905E 80%, #E47768 100%)",
                  }}
                />
                <span className="text-dusty-coral font-medium">Deficit</span>
                <span className="flex items-center gap-1.5 border-l border-ash pl-2.5 text-stone">
                  <span className="h-2 w-2 rounded-full bg-gold-text" />
                  <span>Chargers</span>
                </span>
              </div>
            )}
            {lens === "proposals" && (
              <div className="flex items-center gap-3 text-[11px]">
                <span className="text-stone">Proposals:</span>
                <span className="flex items-center gap-1.5 text-gold-text">
                  <span className="h-2 w-2 rounded-full bg-champagne" /> Submitted
                </span>
                <span className="flex items-center gap-1.5 text-sage">
                  <span className="h-2 w-2 rounded-full bg-sage" /> Allocated
                </span>
                <span className="flex items-center gap-1.5 text-dusty-coral">
                  <span className="h-2 w-2 rounded-full bg-dusty-coral" /> Returned
                </span>
              </div>
            )}
            {lens === "allocation" && (
              <div className="flex items-center gap-2">
                <span className="text-stone">Sanctioned Split (₹ Cr):</span>
                <span className="text-stone">₹0</span>
                <div className="h-2.5 w-24 rounded-full bg-gradient-to-r from-[#232C34] via-[#78B99A] to-[#A3C9A5]" />
                <span className="text-gold-text">₹500+ Cr</span>
              </div>
            )}
            {lens === "progress" && (
              <div className="flex items-center gap-2">
                <span className="text-stone">Execution Progress:</span>
                <span className="text-muted-amber">Installing</span>
                <div className="h-2.5 w-20 rounded-full bg-gradient-to-r from-[#232C34] via-[#E5AD55] to-[#78B99A]" />
                <span className="text-sage">100%</span>
              </div>
            )}
          </div>

          {/* Opt-in Map Layers Menu */}
          <div className="relative flex items-center">
            <button
              type="button"
              onClick={() => setLayerMenuOpen((o) => !o)}
              className="flex items-center gap-1.5 px-3.5 py-2 text-ivory hover:bg-charcoal hover:text-gold-text font-medium transition-colors"
            >
              <Layers className="h-3.5 w-3.5 text-gold-text" />
              <span>Layers</span>
              <ChevronDown className="h-3.5 w-3.5 text-stone" />
            </button>
            {layerMenuOpen && (
              <div className="ux-fade-up absolute bottom-10 left-0 w-52 rounded bg-rail border border-ash divide-y divide-ash/60 overflow-hidden shadow-2xl z-40">
                <label className="flex items-center justify-between px-3 py-2 text-xs text-ivory hover:bg-charcoal cursor-pointer">
                  <span>EV Chargers (All Points)</span>
                  <input
                    type="checkbox"
                    checked={showChargers}
                    onChange={(e) => setShowChargers(e.target.checked)}
                    className="accent-champagne"
                  />
                </label>
                <label className="flex items-center justify-between px-3 py-2 text-xs text-ivory hover:bg-charcoal cursor-pointer">
                  <span>National Highways</span>
                  <input
                    type="checkbox"
                    checked={showHighways}
                    onChange={(e) => setShowHighways(e.target.checked)}
                    className="accent-champagne"
                  />
                </label>
                <label className="flex items-center justify-between px-3 py-2 text-xs text-ivory hover:bg-charcoal cursor-pointer">
                  <span>FASTag Toll Plazas</span>
                  <input
                    type="checkbox"
                    checked={showTolls}
                    onChange={(e) => setShowTolls(e.target.checked)}
                    className="accent-champagne"
                  />
                </label>
                <div className="border-t border-white/10 pt-1.5 mt-1.5 text-[10px] uppercase tracking-wide text-[#A69FA8]">
                  RecSys v2 Layers
                </div>
                <label className="flex items-center justify-between text-xs text-amber-300 cursor-pointer">
                  <span>Demand Hexes (H3-8)</span>
                  <input
                    type="checkbox"
                    checked={showDemandHexes}
                    onChange={(e) => setShowDemandHexes(e.target.checked)}
                    className="accent-[#F59E0B]"
                  />
                </label>
                <label className="flex items-center justify-between text-xs text-purple-300 cursor-pointer">
                  <span>Gap Hexes (E2SFCA)</span>
                  <input
                    type="checkbox"
                    checked={showGapHexes}
                    onChange={(e) => setShowGapHexes(e.target.checked)}
                    className="accent-[#A855F7]"
                  />
                </label>
                <label className="flex items-center justify-between text-xs text-rose-400 cursor-pointer">
                  <span>Policy Gaps (Red)</span>
                  <input
                    type="checkbox"
                    checked={showPolicyGaps}
                    onChange={(e) => setShowPolicyGaps(e.target.checked)}
                    className="accent-[#EF4444]"
                  />
                </label>
                <label className="flex items-center justify-between text-xs text-emerald-300 cursor-pointer">
                  <span>Recommended Sites v2</span>
                  <input
                    type="checkbox"
                    checked={showRecommendedSites}
                    onChange={(e) => setShowRecommendedSites(e.target.checked)}
                    className="accent-[#10B981]"
                  />
                </label>
              </div>
            )}
          </div>

          {selectedStateCode && (
            <button
              type="button"
              onClick={onResetNational}
              className="flex items-center gap-1 px-3.5 py-2 text-gold-text hover:bg-charcoal font-semibold transition-colors"
            >
              <Maximize2 className="h-3 w-3" />
              <span>All India</span>
            </button>
          )}
        </div>

        <div className="pointer-events-auto rounded bg-rail/50 backdrop-blur-lg border border-ash px-3 py-1 text-[10.5px] font-medium text-stone shadow">
          Official India Boundaries{selectedDistrictCode ? " · District View" : ""}
        </div>
      </div>
    </div>
  );
};
