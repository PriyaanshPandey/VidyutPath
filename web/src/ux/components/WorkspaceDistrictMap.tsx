import React, { useEffect, useMemo, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { Crosshair, Layers, Map as MapIcon, Maximize2, Minimize2, Move, Route } from "lucide-react";
import type { RankedSiteOption, TrackedSite } from "../types";
import { DISPARITY_COLOR_STOPS } from "../utils";
import { useTheme } from "../ThemeContext";

export interface WorkspaceSitePoint {
  site_id: string;
  site_name: string;
  city_id: string;
  district_name: string;
  lat: number;
  lon: number;
  is_open: boolean;
  is_checked?: boolean;
  is_relocated?: boolean;
  site_role?: "recommended" | "proposed" | "candidate";
  recommendation_stage?: string;
  confidence?: string;
  reason_codes?: string[];
  priority_rank: number;
  spend_lakh: number;
  marginal_kwh: number;
  status?: string;
}

interface WorkspaceDistrictMapProps {
  districtsGeo: GeoJSON.FeatureCollection | null;
  chargersGeo: GeoJSON.FeatureCollection | null;
  highwaysGeo: GeoJSON.FeatureCollection | null;
  policyGapsGeo?: GeoJSON.FeatureCollection | null;
  focusedDistrict: string | null;
  sites: WorkspaceSitePoint[];
  selectedSiteId: string | null;
  showSites?: boolean;
  proposalView?: boolean;
  onSelectSite?: (siteId: string) => void;
  onSelectDistrict?: (districtName: string | null) => void;
  // Interactive inline pin-relocation mode right on the main state map
  replaceMode?: {
    siteName: string;
    origLat: number;
    origLon: number;
    customLat: number;
    customLon: number;
    onMovePin: (lat: number, lon: number) => void;
  };
  heightClass?: string;
}

function normDistrict(s: string | null | undefined): string {
  return String(s ?? "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]/g, "");
}

function collectCoords(geom: GeoJSON.Geometry | null | undefined, out: [number, number][]) {
  if (!geom) return;
  if (geom.type === "Point") {
    out.push([geom.coordinates[0], geom.coordinates[1]]);
  } else if (geom.type === "MultiPoint" || geom.type === "LineString") {
    for (const c of geom.coordinates) out.push([c[0], c[1]]);
  } else if (geom.type === "MultiLineString" || geom.type === "Polygon") {
    for (const ring of geom.coordinates) for (const c of ring) out.push([c[0], c[1]]);
  } else if (geom.type === "MultiPolygon") {
    for (const poly of geom.coordinates)
      for (const ring of poly) for (const c of ring) out.push([c[0], c[1]]);
  }
}

function bboxFromFeatures(features: GeoJSON.Feature[]): [[number, number], [number, number]] | null {
  const pts: [number, number][] = [];
  for (const f of features) collectCoords(f.geometry, pts);
  if (pts.length === 0) return null;
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const [x, y] of pts) {
    if (x < minX) minX = x;
    if (x > maxX) maxX = x;
    if (y < minY) minY = y;
    if (y > maxY) maxY = y;
  }
  if (!Number.isFinite(minX)) return null;
  return [
    [minX, minY],
    [maxX, maxY],
  ];
}

function centroidOfFeature(feat: GeoJSON.Feature): [number, number] | null {
  const pts: [number, number][] = [];
  collectCoords(feat.geometry, pts);
  if (pts.length === 0) return null;
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const [x, y] of pts) {
    if (x < minX) minX = x;
    if (x > maxX) maxX = x;
    if (y < minY) minY = y;
    if (y > maxY) maxY = y;
  }
  if (!Number.isFinite(minX)) return null;
  return [(minX + maxX) / 2, (minY + maxY) / 2];
}

function addSvgSprite(
  map: maplibregl.Map,
  name: string,
  svgMarkup: string,
  width: number,
  height: number,
): Promise<void> {
  return new Promise((resolve) => {
    if (map.hasImage(name)) {
      resolve();
      return;
    }
    const img = new Image(width * 2, height * 2);
    img.onload = () => {
      if (!map.hasImage(name)) {
        map.addImage(name, img, { pixelRatio: 2 });
      }
      resolve();
    };
    img.onerror = () => resolve();
    img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svgMarkup)}`;
  });
}

const PIN_CANDIDATE_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 16 16">
  <polygon points="8,1.5 14.5,8 8,14.5 1.5,8" fill="#151B20" fill-opacity="0.78" stroke="#F59E0B" stroke-width="2.1" />
  <circle cx="8" cy="8" r="1.8" fill="#F59E0B" />
</svg>`;

const PIN_PROPOSED_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="24" height="30" viewBox="0 0 26 32">
  <path d="M13 1.8C6.9 1.8 2 6.6 2 12.6C2 20 10.6 28 12.4 29.6C12.8 29.9 13.2 29.9 13.6 29.6C15.4 28 24 20 24 12.6C24 6.6 19.1 1.8 13 1.8Z" fill="#6366F1" stroke="#F8FAFC" stroke-width="1.8"/>
  <circle cx="13" cy="12.4" r="4.2" fill="#0F172A"/>
  <circle cx="13" cy="12.4" r="2.0" fill="#C7D2FE"/>
</svg>`;

const PIN_RECOMMENDED_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="24" height="31" viewBox="0 0 30 38">
  <path d="M15 2C7.8 2 2 7.7 2 14.8C2 23.8 12.2 33.4 14.3 35.2C14.7 35.6 15.3 35.6 15.7 35.2C17.8 33.4 28 23.8 28 14.8C28 7.7 22.2 2 15 2Z" fill="#10B981" stroke="#F8FAFC" stroke-width="2.2"/>
  <circle cx="15" cy="14.5" r="7.2" fill="#064E3B"/>
  <path d="M16.1 8.8L11.6 15.2H14.8L13.7 20.6L18.4 14.2H15.2L16.1 8.8Z" fill="#ECFDF5"/>
</svg>`;

const PIN_RELOCATED_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="30" height="38" viewBox="0 0 30 38">
  <path d="M15 2C7.8 2 2 7.7 2 14.8C2 23.8 12.2 33.4 14.3 35.2C14.7 35.6 15.3 35.6 15.7 35.2C17.8 33.4 28 23.8 28 14.8C28 7.7 22.2 2 15 2Z" fill="#14B8A6" stroke="#F8FAFC" stroke-width="2.2"/>
  <circle cx="15" cy="14.5" r="5.0" fill="#0F172A"/>
  <circle cx="15" cy="14.5" r="2.2" fill="#CCFBF1"/>
</svg>`;

const PIN_SELECTED_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="36" height="44" viewBox="0 0 36 44">
  <path d="M18 2C9.2 2 2 9.1 2 18C2 28.6 14.7 39.4 17.3 41.6C17.7 42 18.3 42 18.7 41.6C21.3 39.4 34 28.6 34 18C34 9.1 26.8 2 18 2Z" fill="#F59E0B" stroke="#FFFFFF" stroke-width="2.6"/>
  <circle cx="18" cy="17.5" r="7.5" fill="#151B20" stroke="#FEF3C7" stroke-width="1.6"/>
  <path d="M19 12.2L14.8 17.8H17.6L16.7 22.4L21.1 16.8H18.3L19 12.2Z" fill="#F59E0B"/>
</svg>`;

export const toWorkspacePoints = (
  ranked: RankedSiteOption[],
  tracked?: TrackedSite[],
  checkedSiteIds?: Set<string>,
): WorkspaceSitePoint[] => {
  const trackedById = new Map<string, TrackedSite>();
  for (const t of tracked ?? []) trackedById.set(t.site_id, t);
  return ranked.map((s) => {
    const tr = trackedById.get(s.site_id);
    const isChecked = checkedSiteIds ? checkedSiteIds.has(s.site_id) : s.is_open;
    const role: "recommended" | "proposed" | "candidate" =
      s.site_role ?? (isChecked || s.is_open ? "recommended" : "candidate");
    return {
      site_id: s.site_id,
      site_name: s.site_name,
      city_id: s.city_id,
      district_name: s.district_name,
      lat: tr?.override ? tr.override.new_lat : s.lat,
      lon: tr?.override ? tr.override.new_lon : s.lon,
      is_open: isChecked,
      is_checked: isChecked,
      is_relocated: Boolean(s.is_relocated || tr?.override),
      site_role: role,
      recommendation_stage: s.recommendation_stage,
      confidence: s.confidence,
      reason_codes: s.reason_codes,
      priority_rank: s.state_priority_rank,
      spend_lakh: s.spend_lakh,
      marginal_kwh: s.marginal_sigma_kwh,
      status: tr?.status,
    };
  });
};

export const WorkspaceDistrictMap: React.FC<WorkspaceDistrictMapProps> = ({
  districtsGeo,
  chargersGeo,
  highwaysGeo,
  policyGapsGeo,
  focusedDistrict,
  sites,
  selectedSiteId,
  showSites = true,
  proposalView = false,
  onSelectSite,
  onSelectDistrict,
  replaceMode,
  heightClass = "h-[520px]",
}) => {
  const { isLight } = useTheme();
  const isLightRef = useRef(isLight);
  isLightRef.current = isLight;
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const origMarkerRef = useRef<maplibregl.Marker | null>(null);
  const customMarkerRef = useRef<maplibregl.Marker | null>(null);
  const popupRef = useRef<maplibregl.Popup | null>(null);

  const [mapReady, setMapReady] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [basemap, setBasemap] = useState<"dark" | "street">("dark");
  const [showChargers, setShowChargers] = useState(true);
  const [showHighways, setShowHighways] = useState(true);
  const [showReserveCandidates, setShowReserveCandidates] = useState(true);
  const [showRecommendedSites, setShowRecommendedSites] = useState(true);
  const [showPolicyGaps, setShowPolicyGaps] = useState(false);
  const [hoveredDistrict, setHoveredDistrict] = useState<{
    name: string;
    gapPct: number;
    chargers: number;
  } | null>(null);

  const onSelectSiteRef = useRef(onSelectSite);
  onSelectSiteRef.current = onSelectSite;
  const onSelectDistrictRef = useRef(onSelectDistrict);
  onSelectDistrictRef.current = onSelectDistrict;
  const replaceMoveRef = useRef(replaceMode?.onMovePin);
  replaceMoveRef.current = replaceMode?.onMovePin;

  const isReplacing = Boolean(replaceMode);
  const focusedNorm = normDistrict(focusedDistrict);

  // Automatically enable Street basemap in Relocate mode
  const prevReplacingRef = useRef(false);
  useEffect(() => {
    if (isReplacing && !prevReplacingRef.current) {
      setBasemap("street");
      setShowHighways(true);
    } else if (!isReplacing && prevReplacingRef.current) {
      setBasemap("dark");
    }
    prevReplacingRef.current = isReplacing;
  }, [isReplacing]);

  // Enrich district polygons with is_focused flag + focused bbox for clean station isolation
  const { enrichedDistricts, districtLabels, focusedBbox } = useMemo(() => {
    if (!districtsGeo) {
      return {
        enrichedDistricts: { type: "FeatureCollection", features: [] } as GeoJSON.FeatureCollection,
        districtLabels: { type: "FeatureCollection", features: [] } as GeoJSON.FeatureCollection,
        focusedBbox: null as [[number, number], [number, number]] | null,
      };
    }
    const labelFeats: GeoJSON.Feature[] = [];
    const focusedFeats: GeoJSON.Feature[] = [];
    const feats = districtsGeo.features.map((f) => {
      const dn = String(f.properties?.district_name ?? "");
      const isFocused = focusedNorm ? normDistrict(dn) === focusedNorm : false;
      if (isFocused) focusedFeats.push(f);
      const c = centroidOfFeature(f);
      if (c && dn) {
        labelFeats.push({
          type: "Feature",
          geometry: { type: "Point", coordinates: c },
          properties: { district_name: dn, is_focused: isFocused ? 1 : 0 },
        });
      }
      return {
        ...f,
        properties: {
          ...(f.properties ?? {}),
          is_focused: isFocused ? 1 : 0,
        },
      };
    });
    return {
      enrichedDistricts: { type: "FeatureCollection", features: feats } as GeoJSON.FeatureCollection,
      districtLabels: { type: "FeatureCollection", features: labelFeats } as GeoJSON.FeatureCollection,
      focusedBbox: focusedFeats.length > 0 ? bboxFromFeatures(focusedFeats) : null,
    };
  }, [districtsGeo, focusedNorm]);

  // Filter existing chargers strictly to focused district when isolated
  const scopedChargersGeo = useMemo<GeoJSON.FeatureCollection>(() => {
    if (!chargersGeo) return { type: "FeatureCollection", features: [] };
    if (!focusedNorm) return chargersGeo;
    const feats = chargersGeo.features.filter((f) => {
      if (focusedBbox && f.geometry.type === "Point") {
        const [lon, lat] = f.geometry.coordinates;
        if (
          lon < focusedBbox[0][0] ||
          lon > focusedBbox[1][0] ||
          lat < focusedBbox[0][1] ||
          lat > focusedBbox[1][1]
        ) {
          return false;
        }
      }
      const p = f.properties ?? {};
      const dStr = normDistrict(String(p.d ?? p.district ?? p.district_name ?? ""));
      if (dStr) return dStr === focusedNorm;
      return true;
    });
    return { type: "FeatureCollection", features: feats };
  }, [chargersGeo, focusedNorm, focusedBbox]);

  // Filter policy gaps strictly to focused district when isolated
  const scopedPolicyGapsGeo = useMemo<GeoJSON.FeatureCollection>(() => {
    if (!policyGapsGeo) return { type: "FeatureCollection", features: [] };
    if (!focusedNorm) return policyGapsGeo;
    const feats = policyGapsGeo.features.filter((f) => {
      const dn = normDistrict(String(f.properties?.district_name ?? ""));
      if (dn) return dn === focusedNorm;
      if (focusedBbox) {
        const pts: [number, number][] = [];
        collectCoords(f.geometry, pts);
        return pts.some(
          ([lon, lat]) =>
            lon >= focusedBbox[0][0] &&
            lon <= focusedBbox[1][0] &&
            lat >= focusedBbox[0][1] &&
            lat <= focusedBbox[1][1],
        );
      }
      return true;
    });
    return { type: "FeatureCollection", features: feats };
  }, [policyGapsGeo, focusedNorm, focusedBbox]);

  // Segregate Candidate diamonds vs Hero Recommended/Proposed pins with clean district isolation
  const { candidatesGeo, recommendedGeo, counts } = useMemo(() => {
    if (!showSites) {
      return {
        candidatesGeo: { type: "FeatureCollection", features: [] } as GeoJSON.FeatureCollection,
        recommendedGeo: { type: "FeatureCollection", features: [] } as GeoJSON.FeatureCollection,
        counts: { recommended: 0, candidates: 0 },
      };
    }
    const candFeats: GeoJSON.Feature[] = [];
    const recFeats: GeoJSON.Feature[] = [];
    for (const s of sites) {
      if (focusedNorm && normDistrict(s.district_name) !== focusedNorm && s.site_id !== selectedSiteId) {
        continue;
      }
      const isSelected = s.site_id === selectedSiteId;
      const isProposed = !s.is_open && s.site_role === "proposed";
      const isHero = Boolean(s.is_open || isSelected || s.is_relocated || (proposalView && isProposed));
      const feat: GeoJSON.Feature = {
        type: "Feature",
        geometry: { type: "Point", coordinates: [s.lon, s.lat] },
        properties: {
          site_id: s.site_id,
          site_name: s.site_name,
          district_name: s.district_name,
          is_open: s.is_open ? 1 : 0,
          is_proposed: isProposed ? 1 : 0,
          is_relocated: s.is_relocated ? 1 : 0,
          is_selected: isSelected ? 1 : 0,
          stage_label: s.recommendation_stage ?? (isProposed ? "proposal" : s.is_open ? "recommended" : "candidate"),
          confidence: s.confidence ?? "A",
          reason_text: (s.reason_codes ?? [])[0] ?? "",
          priority_rank: s.priority_rank,
          spend_lakh: s.spend_lakh,
          marginal_kwh: Math.round(s.marginal_kwh),
          status: s.status ?? (s.is_open ? "Planned" : isProposed ? "Proposed (0% Gap)" : "Candidate"),
        },
      };
      if (isHero) {
        if (showRecommendedSites || isSelected) recFeats.push(feat);
      } else if (showReserveCandidates) {
        candFeats.push(feat);
      }
    }
    return {
      candidatesGeo: { type: "FeatureCollection", features: candFeats } as GeoJSON.FeatureCollection,
      recommendedGeo: { type: "FeatureCollection", features: recFeats } as GeoJSON.FeatureCollection,
      counts: { recommended: recFeats.length, candidates: candFeats.length },
    };
  }, [showSites, sites, focusedNorm, selectedSiteId, proposalView, showRecommendedSites, showReserveCandidates]);

  // Fit bounds onto focused district or full state
  const fitFocusBounds = () => {
    const map = mapRef.current;
    if (!map) return;

    window.requestAnimationFrame(() => {
      map.resize();

      if (replaceMode) {
        const dLon = Math.max(0.045, Math.abs(replaceMode.customLon - replaceMode.origLon) * 2.4);
        const dLat = Math.max(0.045, Math.abs(replaceMode.customLat - replaceMode.origLat) * 2.4);
        const midLon = (replaceMode.origLon + replaceMode.customLon) / 2;
        const midLat = (replaceMode.origLat + replaceMode.customLat) / 2;
        map.fitBounds(
          [
            [midLon - dLon, midLat - dLat],
            [midLon + dLon, midLat + dLat],
          ],
          { padding: 70, duration: 550, maxZoom: 13.5 },
        );
        return;
      }

      if (focusedDistrict && districtsGeo) {
        const match = districtsGeo.features.filter(
          (f) => normDistrict(String(f.properties?.district_name ?? "")) === focusedNorm,
        );
        const distBox = bboxFromFeatures(match);
        if (distBox) {
          map.fitBounds(distBox, { padding: 48, duration: 550, maxZoom: 11.8 });
          return;
        }
        const distSites = sites.filter((s) => normDistrict(s.district_name) === focusedNorm);
        if (distSites.length > 0) {
          const pts: GeoJSON.Feature[] = distSites.map((s) => ({
            type: "Feature",
            geometry: { type: "Point", coordinates: [s.lon, s.lat] },
            properties: {},
          }));
          const sBox = bboxFromFeatures(pts);
          if (sBox) {
            map.fitBounds(sBox, { padding: 60, duration: 550, maxZoom: 10.6 });
            return;
          }
        }
      }

      if (districtsGeo && districtsGeo.features.length > 0) {
        const stateBox = bboxFromFeatures(districtsGeo.features);
        if (stateBox) {
          map.fitBounds(stateBox, { padding: 34, duration: 550 });
          return;
        }
      }

      if (sites.length > 0) {
        const pts: GeoJSON.Feature[] = sites.map((s) => ({
          type: "Feature",
          geometry: { type: "Point", coordinates: [s.lon, s.lat] },
          properties: {},
        }));
        const sBox = bboxFromFeatures(pts);
        if (sBox) map.fitBounds(sBox, { padding: 48, duration: 550 });
      }
    });
  };

  // Initialize MapLibre once with Esri Dark Atlas + OSM Street basemaps + Control Room layers
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

    const initialCenter: [number, number] = sites[0]
      ? [sites[0].lon, sites[0].lat]
      : [78.96, 21.5];

    const map = new maplibregl.Map({
      container: containerRef.current,
      style: {
        version: 8,
        glyphs: "https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf",
        sources: {
          "esri-dark-base": {
            type: "raster",
            tiles: [
              "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
            ],
            tileSize: 256,
          },
          "esri-dark-ref": {
            type: "raster",
            tiles: [
              "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
            ],
            tileSize: 256,
          },
          "osm-street": {
            type: "raster",
            tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
            tileSize: 256,
          },
        },
        layers: [
          { id: "bg", type: "background", paint: { "background-color": isLightRef.current ? "#F3F5F7" : "#101519" } },
          {
            id: "ws-basemap-dark",
            type: "raster",
            source: "esri-dark-base",
            layout: { visibility: isLightRef.current ? "none" : "visible" },
            paint: { "raster-opacity": 0.65 },
          },
          {
            id: "ws-basemap-street",
            type: "raster",
            source: "osm-street",
            layout: { visibility: "none" },
            paint: { "raster-opacity": 0.92 },
          },
        ],
      },
      center: initialCenter,
      zoom: 6.2,
      minZoom: 4,
      maxZoom: 17,
      antialias: true,
      attributionControl: false,
    });

    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");

    const popup = new maplibregl.Popup({
      closeButton: false,
      closeOnClick: false,
      offset: 12,
    });
    popupRef.current = popup;

    map.on("error", (ev) => {
      const msg = ev?.error?.message ?? String(ev?.error ?? "");
      if (msg) console.error("[WorkspaceDistrictMap]", msg);
    });

    let layersInitialized = false;
    const initLayers = () => {
      if (layersInitialized) return;
      layersInitialized = true;
      map.addSource("ws-districts", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
        tolerance: 0.06,
        buffer: 256,
        promoteId: "district_code",
      });
      map.addLayer({
        id: "ws-districts-fill",
        type: "fill",
        source: "ws-districts",
        paint: {
          "fill-antialias": true,
          "fill-color": [
            "interpolate",
            ["linear"],
            ["coalesce", ["get", "g_eff"], 0.45],
            ...DISPARITY_COLOR_STOPS.flat(),
          ],
          "fill-opacity": 0.76,
        },
      });
      map.addLayer({
        id: "ws-basemap-dark-ref",
        type: "raster",
        source: "esri-dark-ref",
        minzoom: 6.5,
        paint: { "raster-opacity": 0.55 },
      });
      map.addLayer({
        id: "ws-districts-casing",
        type: "line",
        source: "ws-districts",
        layout: { "line-join": "round", "line-cap": "round" },
        paint: {
          "line-color": "#151B20",
          "line-width": [
            "case",
            ["==", ["get", "is_focused"], 1],
            3.2,
            ["boolean", ["feature-state", "hover"], false],
            2.4,
            1.2,
          ],
          "line-opacity": 0.9,
        },
      });
      map.addLayer({
        id: "ws-districts-line",
        type: "line",
        source: "ws-districts",
        layout: { "line-join": "round", "line-cap": "round" },
        paint: {
          "line-color": [
            "case",
            ["==", ["get", "is_focused"], 1],
            "#A3C9A5",
            ["boolean", ["feature-state", "hover"], false],
            "#EEF2F6",
            "rgba(238, 242, 246, 0.38)",
          ],
          "line-width": [
            "case",
            ["==", ["get", "is_focused"], 1],
            2.4,
            ["boolean", ["feature-state", "hover"], false],
            1.8,
            0.75,
          ],
        },
      });

      // District name labels
      map.addSource("ws-district-labels", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      map.addLayer({
        id: "ws-district-labels-layer",
        type: "symbol",
        source: "ws-district-labels",
        minzoom: 5.5,
        maxzoom: 12.2,
        layout: {
          "text-field": ["get", "district_name"],
          "text-font": ["Noto Sans Regular"],
          "text-size": ["interpolate", ["linear"], ["zoom"], 6, 10, 9, 12],
          "text-allow-overlap": false,
          "text-padding": 4,
        },
        paint: {
          "text-color": isLightRef.current ? "#151B20" : "#EEF2F6",
          "text-halo-color": isLightRef.current ? "#FFFFFF" : "#151B20",
          "text-halo-width": 1.6,
          "text-opacity": 0.9,
        },
      });
      // National Highways overlay
      map.addSource("ws-highways", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      map.addLayer({
        id: "ws-highways-line",
        type: "line",
        source: "ws-highways",
        layout: { "line-join": "round", "line-cap": "round" },
        paint: {
          "line-color": "#E5AD55",
          "line-width": ["interpolate", ["linear"], ["zoom"], 5, 0.8, 10, 1.4, 13, 2.2],
          "line-opacity": 0.48,
        },
      });

      // Policy gaps overlay (uncovered urban 3x3km cells & 25/100km highway gaps)
      map.addSource("ws-policy-gaps", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      map.addLayer({
        id: "ws-policy-gaps-fill",
        type: "fill",
        source: "ws-policy-gaps",
        filter: ["in", ["geometry-type"], ["literal", ["Polygon", "MultiPolygon"]]],
        layout: { visibility: "none" },
        paint: {
          "fill-color": "#EF4444",
          "fill-opacity": 0.14,
          "fill-outline-color": "#EF4444",
        },
      });
      map.addLayer({
        id: "ws-policy-gaps-line",
        type: "line",
        source: "ws-policy-gaps",
        filter: ["in", ["geometry-type"], ["literal", ["LineString", "MultiLineString"]]],
        layout: { "line-join": "round", "line-cap": "round", visibility: "none" },
        paint: {
          "line-color": "#EF4444",
          "line-width": ["interpolate", ["linear"], ["zoom"], 6, 2.2, 10, 3.6],
          "line-dasharray": [2.2, 1.8],
          "line-opacity": 0.88,
        },
      });

      // Existing EV Chargers in state (unclustered high-contrast cyan target dots for guaranteed visibility at all zooms)
      map.addSource("ws-chargers", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      map.addLayer({
        id: "ws-chargers-glow",
        type: "circle",
        source: "ws-chargers",
        paint: {
          "circle-radius": replaceMode
            ? ["interpolate", ["linear"], ["zoom"], 5, 5.2, 9, 7.2, 12, 9.5]
            : ["interpolate", ["linear"], ["zoom"], 5, 4.5, 9, 6.2, 12, 8.2],
          "circle-color": "#0EA5E9",
          "circle-opacity": 0.24,
        },
      });
      map.addLayer({
        id: "ws-chargers-dots",
        type: "circle",
        source: "ws-chargers",
        paint: {
          "circle-radius": replaceMode
            ? ["interpolate", ["linear"], ["zoom"], 5, 3.0, 9, 4.6, 12, 6.0]
            : ["interpolate", ["linear"], ["zoom"], 5, 2.6, 9, 4.0, 12, 5.4],
          "circle-color": "#38BDF8",
          "circle-stroke-color": "#0B1120",
          "circle-stroke-width": 1.6,
          "circle-opacity": 0.96,
        },
      });

      // Replacement dashed line (only populated in replaceMode)
      map.addSource("ws-replace-line", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      map.addLayer({
        id: "ws-replace-line-layer",
        type: "line",
        source: "ws-replace-line",
        paint: {
          "line-color": "#14B8A6",
          "line-width": 2.4,
          "line-dasharray": [2.5, 2.5],
          "line-opacity": 0.95,
        },
      });

      // Segregated GeoJSON sources: Candidates (middle non-overlapping diamonds) & Recommended/Proposed (hero top pins)
      map.addSource("ws-candidates", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      map.addSource("ws-recommended", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });

      map.addLayer({
        id: "ws-sites-rec-halo",
        type: "circle",
        source: "ws-recommended",
        filter: ["any", ["==", ["get", "is_open"], 1], ["==", ["get", "is_proposed"], 1]],
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 7, 10, 11, 13, 15],
          "circle-color": [
            "case",
            ["==", ["get", "is_open"], 1],
            "rgba(16, 185, 129, 0.20)",
            "rgba(99, 102, 241, 0.20)",
          ],
          "circle-stroke-color": [
            "case",
            ["==", ["get", "is_open"], 1],
            "rgba(16, 185, 129, 0.55)",
            "rgba(99, 102, 241, 0.55)",
          ],
          "circle-stroke-width": 1.2,
        },
      });
      map.addLayer({
        id: "ws-sites-ring",
        type: "circle",
        source: "ws-recommended",
        filter: ["==", ["get", "is_selected"], 1],
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 11, 10, 15, 13, 19],
          "circle-color": "rgba(245, 158, 11, 0.24)",
          "circle-stroke-color": "#F59E0B",
          "circle-stroke-width": 2.4,
        },
      });

      void Promise.all([
        addSvgSprite(map, "ws-pin-candidate", PIN_CANDIDATE_SVG, 15, 15),
        addSvgSprite(map, "ws-pin-proposed", PIN_PROPOSED_SVG, 24, 30),
        addSvgSprite(map, "ws-pin-recommended", PIN_RECOMMENDED_SVG, 24, 31),
        addSvgSprite(map, "ws-pin-relocated", PIN_RELOCATED_SVG, 30, 38),
        addSvgSprite(map, "ws-pin-selected", PIN_SELECTED_SVG, 36, 44),
      ]).then(() => {
        if (!map.getLayer("ws-candidates-pins")) {
          map.addLayer({
            id: "ws-candidates-pins",
            type: "symbol",
            source: "ws-candidates",
            layout: {
              "icon-image": "ws-pin-candidate",
              "icon-size": ["interpolate", ["linear"], ["zoom"], 5, 0.72, 9, 0.92, 12, 1.08],
              "icon-anchor": "center",
              "icon-allow-overlap": false,
              "icon-ignore-placement": false,
              "icon-padding": 6,
            },
            paint: {
              "icon-opacity": 0.88,
            },
          });
        }
        if (!map.getLayer("ws-sites-pins")) {
          map.addLayer({
            id: "ws-sites-pins",
            type: "symbol",
            source: "ws-recommended",
            layout: {
              "icon-image": [
                "case",
                ["==", ["get", "is_selected"], 1],
                "ws-pin-selected",
                ["==", ["get", "is_relocated"], 1],
                "ws-pin-relocated",
                ["==", ["get", "is_open"], 1],
                "ws-pin-recommended",
                "ws-pin-proposed",
              ],
              "icon-size": ["interpolate", ["linear"], ["zoom"], 5, 0.70, 8.5, 0.88, 12, 1.05],
              "icon-anchor": "bottom",
              "icon-allow-overlap": true,
              "icon-ignore-placement": true,
              "symbol-sort-key": [
                "case",
                ["==", ["get", "is_selected"], 1],
                100,
                ["==", ["get", "is_relocated"], 1],
                80,
                ["==", ["get", "is_open"], 1],
                60,
                30,
              ],
            },
          });
        }

        const attachSiteHover = (layerId: string) => {
          map.on("mouseenter", layerId, () => {
            if (!replaceMoveRef.current) map.getCanvas().style.cursor = "pointer";
          });
          map.on("mouseleave", layerId, () => {
            map.getCanvas().style.cursor = replaceMoveRef.current ? "crosshair" : "";
            popup.remove();
          });
          map.on("mousemove", layerId, (e) => {
            if (replaceMoveRef.current) return;
            const feat = e.features?.[0];
            if (!feat) return;
            const p = feat.properties ?? {};
            const coords = (feat.geometry as GeoJSON.Point).coordinates as [number, number];
            const isRec = Number(p.is_open) === 1;
            const isProp = Number(p.is_proposed) === 1;
            const isSel = Number(p.is_selected) === 1;
            const isReloc = Number(p.is_relocated) === 1;
            const colorHex = isSel
              ? "#F59E0B"
              : isReloc
                ? "#14B8A6"
                : isRec
                  ? "#10B981"
                  : isProp
                    ? "#818CF8"
                    : "#FBBF24";
            const reasonLine = p.reason_text
              ? `<div style="margin-top:3px;color:var(--ux-muted);font-size:10px">${p.reason_text}</div>`
              : "";
            popup
              .setLngLat(coords)
              .setHTML(
                `<div style="font-size:11.5px;line-height:1.4;max-width:250px">
                  <div style="font-weight:700;color:${colorHex}">${p.priority_rank ? `#${p.priority_rank} · ` : ""}${p.site_name}</div>
                  <div style="color:var(--ux-muted);font-size:10.5px">${p.district_name} · ${p.status}${p.confidence ? ` · Tier ${p.confidence}` : ""}</div>
                  <div style="margin-top:3px;color:var(--ux-text);font-weight:600">+${p.marginal_kwh} kWh/d · ₹${Number(p.spend_lakh).toFixed(1)} L</div>
                  ${reasonLine}
                </div>`,
              )
              .addTo(map);
          });
        };

        attachSiteHover("ws-sites-pins");
        attachSiteHover("ws-candidates-pins");

        setMapReady(true);
      });

      let hoveredDistId: string | number | null = null;
      map.on("mousemove", "ws-districts-fill", (e) => {
        if (!replaceMoveRef.current) map.getCanvas().style.cursor = "pointer";
        const feat = e.features?.[0];
        if (!feat) return;
        const dc = String(feat.properties?.district_code ?? "");
        const dn = String(feat.properties?.district_name ?? "");
        const gapPct = Number(feat.properties?.gap_pct ?? 0);
        const chargers = Number(feat.properties?.existing_chargers ?? 0);
        if (dc) {
          if (hoveredDistId !== null && hoveredDistId !== dc) {
            map.setFeatureState({ source: "ws-districts", id: hoveredDistId }, { hover: false });
          }
          hoveredDistId = dc;
          map.setFeatureState({ source: "ws-districts", id: dc }, { hover: true });
        }
        if (dn) setHoveredDistrict({ name: dn, gapPct, chargers });
      });
      map.on("mouseleave", "ws-districts-fill", () => {
        if (!replaceMoveRef.current) map.getCanvas().style.cursor = "";
        if (hoveredDistId !== null) {
          map.setFeatureState({ source: "ws-districts", id: hoveredDistId }, { hover: false });
          hoveredDistId = null;
        }
        setHoveredDistrict(null);
      });

      map.on("mouseenter", "ws-chargers-dots", () => {
        if (!replaceMoveRef.current) map.getCanvas().style.cursor = "pointer";
      });
      map.on("mouseleave", "ws-chargers-dots", () => {
        map.getCanvas().style.cursor = replaceMoveRef.current ? "crosshair" : "";
        popup.remove();
      });
      map.on("mousemove", "ws-chargers-dots", (e) => {
        if (replaceMoveRef.current) return;
        const feat = e.features?.[0];
        if (!feat) return;
        const p = feat.properties ?? {};
        const coords = (feat.geometry as GeoJSON.Point).coordinates as [number, number];
        popup
          .setLngLat(coords)
          .setHTML(
            `<div style="font-size:11px;line-height:1.35">
              <div style="font-weight:700;color:var(--ux-accent-text)">${p.n || p.cpo || "Existing EV Charger"}</div>
              <div style="color:var(--ux-muted);font-size:10px">${p.o || p.city || p.district || "Public CPO"} · ${p.p ? `${p.p} kWh/d` : p.rating_kw ? `${p.rating_kw} kW` : "Operational"}</div>
            </div>`,
          )
          .addTo(map);
      });

      map.on("click", (e) => {
        if (replaceMoveRef.current) {
          const rLat = Number(e.lngLat.lat.toFixed(5));
          const rLon = Number(e.lngLat.lng.toFixed(5));
          replaceMoveRef.current(rLat, rLon);
          return;
        }
        for (const lyr of ["ws-sites-pins", "ws-candidates-pins"]) {
          if (map.getLayer(lyr)) {
            const siteHits = map.queryRenderedFeatures(e.point, { layers: [lyr] });
            if (siteHits.length > 0) {
              const sid = String(siteHits[0].properties?.site_id ?? "");
              if (sid && onSelectSiteRef.current) {
                onSelectSiteRef.current(sid);
                return;
              }
            }
          }
        }
        const distHits = map.queryRenderedFeatures(e.point, { layers: ["ws-districts-fill"] });
        if (distHits.length > 0 && onSelectDistrictRef.current) {
          const dName = String(distHits[0].properties?.district_name ?? "");
          if (dName) onSelectDistrictRef.current(dName);
        }
      });
    };

    if (map.isStyleLoaded()) {
      initLayers();
    } else {
      map.once("style.load", initLayers);
      map.once("load", initLayers);
    }

    mapRef.current = map;

    const ro = new ResizeObserver(() => {
      map.resize();
    });
    ro.observe(containerRef.current);

    return () => {
      ro.disconnect();
      origMarkerRef.current?.remove();
      customMarkerRef.current?.remove();
      map.remove();
      mapRef.current = null;
      setMapReady(false);
    };
  }, []);

  // Keep MapLibre canvas, basemap, outlines, labels, and charger dots synced with Light/Dark theme & basemap
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const isStreet = basemap === "street";
    map.setPaintProperty("bg", "background-color", isLight ? "#F3F5F7" : "#101519");
    map.setLayoutProperty("ws-basemap-dark", "visibility", isStreet || isLight ? "none" : "visible");
    if (map.getLayer("ws-basemap-dark-ref")) {
      map.setLayoutProperty("ws-basemap-dark-ref", "visibility", isStreet || isLight ? "none" : "visible");
    }
    map.setLayoutProperty("ws-basemap-street", "visibility", isStreet ? "visible" : "none");

    const baseOpacity = isStreet
      ? isReplacing
        ? 0.16
        : 0.34
      : isLight
        ? isReplacing
          ? 0.45
          : 0.90
        : isReplacing
          ? 0.36
          : 0.80;
    const dimOpacity = isStreet ? 0.08 : 0.22;
    map.setPaintProperty("ws-districts-fill", "fill-opacity", [
      "case",
      ["==", ["get", "is_focused"], 1],
      baseOpacity,
      focusedNorm ? dimOpacity : baseOpacity,
    ]);
    map.setPaintProperty("ws-districts-casing", "line-color", isLight ? "#FFFFFF" : "#151B20");
    map.setPaintProperty("ws-districts-line", "line-color", [
      "case",
      ["==", ["get", "is_focused"], 1],
      isLight ? "#2F6B3E" : "#A3C9A5",
      ["boolean", ["feature-state", "hover"], false],
      isLight ? "#151B20" : "#EEF2F6",
      isLight ? "rgba(21, 27, 32, 0.36)" : "rgba(238, 242, 246, 0.38)",
    ]);
    if (map.getLayer("ws-district-labels-layer")) {
      map.setPaintProperty("ws-district-labels-layer", "text-color", isLight && !isStreet ? "#151B20" : "#EEF2F6");
      map.setPaintProperty("ws-district-labels-layer", "text-halo-color", isLight && !isStreet ? "#FFFFFF" : "#151B20");
    }
    map.setPaintProperty("ws-highways-line", "line-color", isLight ? "#A36A14" : "#E5AD55");
    if (map.getLayer("ws-chargers-dots")) {
      map.setPaintProperty("ws-chargers-dots", "circle-color", isLight ? "#0284C7" : "#38BDF8");
      map.setPaintProperty("ws-chargers-dots", "circle-stroke-color", isLight ? "#FFFFFF" : "#0B1120");
    }
    if (map.getLayer("ws-chargers-glow")) {
      map.setPaintProperty("ws-chargers-glow", "circle-color", isLight ? "#0284C7" : "#0EA5E9");
    }
  }, [isLight, basemap, isReplacing, focusedNorm, mapReady]);

  // Push district polygons & labels
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    (map.getSource("ws-districts") as maplibregl.GeoJSONSource | undefined)?.setData(enrichedDistricts);
    (map.getSource("ws-district-labels") as maplibregl.GeoJSONSource | undefined)?.setData(districtLabels);
    fitFocusBounds();
  }, [enrichedDistricts, districtLabels, focusedNorm, mapReady, isReplacing]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    window.requestAnimationFrame(() => map.resize());
  }, [expanded, mapReady]);

  // Push highways
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const src = map.getSource("ws-highways") as maplibregl.GeoJSONSource | undefined;
    src?.setData(highwaysGeo ?? { type: "FeatureCollection", features: [] });
    map.setLayoutProperty("ws-highways-line", "visibility", showHighways ? "visible" : "none");
  }, [highwaysGeo, showHighways, mapReady]);

  // Push existing chargers (strictly isolated to focusedDistrict when selected)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const src = map.getSource("ws-chargers") as maplibregl.GeoJSONSource | undefined;
    src?.setData(scopedChargersGeo);
    const vis = showChargers ? "visible" : "none";
    if (map.getLayer("ws-chargers-glow")) map.setLayoutProperty("ws-chargers-glow", "visibility", vis);
    if (map.getLayer("ws-chargers-dots")) map.setLayoutProperty("ws-chargers-dots", "visibility", vis);
  }, [scopedChargersGeo, showChargers, mapReady]);

  // Push policy gaps overlay
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const src = map.getSource("ws-policy-gaps") as maplibregl.GeoJSONSource | undefined;
    src?.setData(scopedPolicyGapsGeo);
    const vis = showPolicyGaps ? "visible" : "none";
    if (map.getLayer("ws-policy-gaps-fill")) map.setLayoutProperty("ws-policy-gaps-fill", "visibility", vis);
    if (map.getLayer("ws-policy-gaps-line")) map.setLayoutProperty("ws-policy-gaps-line", "visibility", vis);
  }, [scopedPolicyGapsGeo, showPolicyGaps, mapReady]);

  // Push separated candidate & recommended/proposed sources
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    (map.getSource("ws-candidates") as maplibregl.GeoJSONSource | undefined)?.setData(candidatesGeo);
    (map.getSource("ws-recommended") as maplibregl.GeoJSONSource | undefined)?.setData(recommendedGeo);
  }, [candidatesGeo, recommendedGeo, mapReady]);

  // Inline Relocate pins + connector line sync (with clean teardown when exiting replaceMode!)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;

    if (!replaceMode) {
      map.getCanvas().style.cursor = "";
      origMarkerRef.current?.remove();
      origMarkerRef.current = null;
      customMarkerRef.current?.remove();
      customMarkerRef.current = null;
      (map.getSource("ws-replace-line") as maplibregl.GeoJSONSource | undefined)?.setData({
        type: "FeatureCollection",
        features: [],
      });
      return;
    }

    map.getCanvas().style.cursor = "crosshair";

    if (!origMarkerRef.current) {
      const el = document.createElement("div");
      el.className = "flex flex-col items-center pointer-events-none";
      el.innerHTML = `<span style="background:#E47768;color:#0E1418;font-size:9px;font-weight:800;padding:1px 5px;border-radius:99px;margin-bottom:2px;box-shadow:0 2px 6px rgba(0,0,0,0.5)">ORIGINAL</span><span style="width:12px;height:12px;border-radius:99px;background:#E47768;border:2px solid #EEF2F6"></span>`;
      origMarkerRef.current = new maplibregl.Marker({ element: el, anchor: "bottom" })
        .setLngLat([replaceMode.origLon, replaceMode.origLat])
        .addTo(map);
    } else {
      origMarkerRef.current.setLngLat([replaceMode.origLon, replaceMode.origLat]);
    }

    if (!customMarkerRef.current) {
      const el = document.createElement("div");
      el.className = "flex flex-col items-center cursor-grab active:cursor-grabbing";
      el.innerHTML = `<span style="background:#A3C9A5;color:#0E1418;font-size:9px;font-weight:800;padding:1px 6px;border-radius:99px;margin-bottom:2px;box-shadow:0 2px 8px rgba(0,0,0,0.5)">NEW PIN (DRAG)</span><span style="width:16px;height:16px;border-radius:99px;background:#A3C9A5;border:2.5px solid #EEF2F6"></span>`;
      const m = new maplibregl.Marker({ element: el, anchor: "bottom", draggable: true })
        .setLngLat([replaceMode.customLon, replaceMode.customLat])
        .addTo(map);
      m.on("dragend", () => {
        const ll = m.getLngLat();
        replaceMoveRef.current?.(Number(ll.lat.toFixed(5)), Number(ll.lng.toFixed(5)));
      });
      customMarkerRef.current = m;
    } else {
      customMarkerRef.current.setLngLat([replaceMode.customLon, replaceMode.customLat]);
    }

    (map.getSource("ws-replace-line") as maplibregl.GeoJSONSource | undefined)?.setData({
      type: "FeatureCollection",
      features: [
        {
          type: "Feature",
          geometry: {
            type: "LineString",
            coordinates: [
              [replaceMode.origLon, replaceMode.origLat],
              [replaceMode.customLon, replaceMode.customLat],
            ],
          },
          properties: {},
        },
      ],
    });
  }, [
    replaceMode?.origLat,
    replaceMode?.origLon,
    replaceMode?.customLat,
    replaceMode?.customLon,
    isReplacing,
    mapReady,
  ]);

  return (
    <div
      className={
        expanded
          ? "fixed inset-3 z-30 rounded-md border border-ash bg-canvas overflow-hidden shadow-2xl"
          : `relative w-full ${heightClass} rounded-md border border-ash bg-canvas overflow-hidden`
      }
    >
      <div ref={containerRef} className="absolute inset-0 h-full w-full" />

      {/* Top-Left District & Relocate Guidance HUD */}
      <div className="pointer-events-none absolute top-3 left-3 z-10 flex flex-wrap items-center gap-2">
        <div className="pointer-events-auto inline-flex items-center rounded bg-rail/50 border border-ash divide-x divide-ash overflow-hidden backdrop-blur-lg shadow-lg text-xs">
          <div className="flex h-8 items-center gap-2 px-3 font-semibold text-ivory whitespace-nowrap leading-none">
            <span>{focusedDistrict ? `District: ${focusedDistrict}` : "Statewide District View"}</span>
            {focusedDistrict && !replaceMode && onSelectDistrict && (
              <button
                type="button"
                onClick={() => onSelectDistrict(null)}
                className="text-[10px] font-bold text-gold-text hover:underline"
              >
                Reset
              </button>
            )}
          </div>
          {hoveredDistrict && !replaceMode && (
            <div className="flex h-8 items-center px-3 text-[11px] text-ivory-soft whitespace-nowrap leading-none tabular-nums">
              {hoveredDistrict.name} · <span className="ml-1 text-muted-amber font-semibold">{hoveredDistrict.gapPct.toFixed(0)}% gap</span> ·{" "}
              <span className="ml-1 text-gold-text font-semibold">{hoveredDistrict.chargers} existing</span>
            </div>
          )}
          {replaceMode && (
            <div className="flex h-8 items-center gap-1.5 px-3 font-medium text-gold-text whitespace-nowrap leading-none">
              <Move className="h-3.5 w-3.5 shrink-0" />
              <span>Moving "{replaceMode.siteName}" — Click map or drag pin</span>
            </div>
          )}
        </div>
      </div>

      {/* Top-Right Basemap + Fit District + Fullscreen Controls */}
      <div className="absolute top-3 right-3 z-10 inline-flex items-center rounded bg-rail/50 border border-ash divide-x divide-ash overflow-hidden backdrop-blur-lg shadow-lg text-xs">
        <div className="flex items-center p-0.5 gap-0.5">
          <button
            type="button"
            onClick={() => setBasemap("dark")}
            className={`flex h-7 items-center gap-1 rounded-sm px-2.5 text-[11px] font-semibold transition-colors ${
              basemap === "dark" ? "bg-champagne text-[#0E1418]" : "text-ivory hover:text-gold-text"
            }`}
          >
            <Layers className="h-3 w-3" />
            <span>Disparity</span>
          </button>
          <button
            type="button"
            onClick={() => setBasemap("street")}
            className={`flex h-7 items-center gap-1 rounded-sm px-2.5 text-[11px] font-semibold transition-colors ${
              basemap === "street" ? "bg-champagne text-[#0E1418]" : "text-ivory hover:text-gold-text"
            }`}
          >
            <MapIcon className="h-3 w-3" />
            <span>Streets</span>
          </button>
        </div>

        <button
          type="button"
          onClick={fitFocusBounds}
          title="Zoom to fit selected district or state"
          className="flex h-8 items-center gap-1.5 px-3 font-medium text-ivory hover:text-gold-text hover:bg-charcoal whitespace-nowrap leading-none transition-colors"
        >
          <Crosshair className="h-3.5 w-3.5 shrink-0" />
          <span>Fit District</span>
        </button>

        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          title={expanded ? "Exit full map" : "Expand map to full view"}
          className="flex h-8 items-center gap-1.5 px-3 font-medium text-ivory hover:text-gold-text hover:bg-charcoal whitespace-nowrap leading-none transition-colors"
        >
          {expanded ? <Minimize2 className="h-3.5 w-3.5 shrink-0" /> : <Maximize2 className="h-3.5 w-3.5 shrink-0" />}
          <span>{expanded ? "Collapse" : "Full Map"}</span>
        </button>
      </div>

      {/* Bottom-Left Clean Segregated Legend + Live Count Layer Toggles */}
      <div className="absolute bottom-3 left-3 z-10 inline-flex flex-wrap items-center rounded bg-rail/70 border border-ash divide-x divide-ash overflow-hidden text-[11px] text-ivory backdrop-blur-lg shadow-xl">
        <span className="flex items-center gap-1.5 px-2.5 py-1.5">
          <span className="text-sage font-medium">Supplied</span>
          <span
            className="h-2 w-10 rounded-full"
            style={{
              background:
                "linear-gradient(90deg, #3A7A63 0%, #78B99A 25%, #A8BC88 45%, #E5AD55 62%, #E5905E 80%, #E47768 100%)",
            }}
          />
          <span className="text-dusty-coral font-medium">Deficit</span>
        </span>
        {showSites && (
          <div className="flex items-center gap-2.5 px-2.5 py-1.5">
            <button
              type="button"
              onClick={() => setShowRecommendedSites((v) => !v)}
              className={`flex items-center gap-1.5 transition-opacity ${showRecommendedSites ? "opacity-100" : "opacity-40"}`}
            >
              <span
                className={`h-3 w-3 rounded-full border border-white inline-block ${
                  proposalView ? "bg-[#6366F1]" : "bg-[#10B981]"
                }`}
              />
              <span>
                {proposalView ? "0%-Gap Proposal" : "Recommended"} ({counts.recommended})
              </span>
            </button>
            <button
              type="button"
              onClick={() => setShowReserveCandidates((v) => !v)}
              className={`flex items-center gap-1.5 transition-opacity ${showReserveCandidates ? "opacity-100" : "opacity-40"}`}
            >
              <span className="h-2.5 w-2.5 rotate-45 bg-[#151B20] border-[1.8px] border-[#F59E0B] inline-block" />
              <span>Candidates ({counts.candidates})</span>
            </button>
          </div>
        )}
        <div className="flex items-center gap-2.5 px-2.5 py-1.5">
          <button
            type="button"
            onClick={() => setShowChargers((v) => !v)}
            className={`flex items-center gap-1.5 transition-opacity ${showChargers ? "opacity-100" : "opacity-40"}`}
          >
            <span className="h-2.5 w-2.5 rounded-full bg-[#0F172A] border-[2px] border-[#38BDF8] inline-block" />
            <span>Existing ({scopedChargersGeo.features.length})</span>
          </button>
          {scopedPolicyGapsGeo.features.length > 0 && (
            <button
              type="button"
              onClick={() => setShowPolicyGaps((v) => !v)}
              className={`flex items-center gap-1.5 transition-opacity ${showPolicyGaps ? "opacity-100" : "opacity-40"}`}
            >
              <span className="h-0.5 w-3 border-t-2 border-dashed border-[#EF4444] inline-block" />
              <span>Policy Gaps ({scopedPolicyGapsGeo.features.length})</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => setShowHighways((v) => !v)}
            className={`flex items-center gap-1.5 transition-opacity ${showHighways ? "opacity-100" : "opacity-40"}`}
          >
            <Route className="h-3 w-3 text-muted-amber" />
            <span>Highways</span>
          </button>
        </div>
      </div>
    </div>
  );
};
