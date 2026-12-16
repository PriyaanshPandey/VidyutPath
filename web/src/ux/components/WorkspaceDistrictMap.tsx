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
  priority_rank: number;
  spend_lakh: number;
  marginal_kwh: number;
  status?: string;
}

interface WorkspaceDistrictMapProps {
  districtsGeo: GeoJSON.FeatureCollection | null;
  chargersGeo: GeoJSON.FeatureCollection | null;
  highwaysGeo: GeoJSON.FeatureCollection | null;
  focusedDistrict: string | null;
  sites: WorkspaceSitePoint[];
  selectedSiteId: string | null;
  showSites?: boolean;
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

const PIN_CANDIDATE_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="0 0 22 22">
  <polygon points="11,2 20,11 11,20 2,11" fill="#E5AD55" stroke="#151B20" stroke-width="2.0" />
  <circle cx="11" cy="11" r="2.2" fill="#151B20" />
</svg>`;

const PIN_RECOMMENDED_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="28" height="34" viewBox="0 0 28 34">
  <path d="M14 2C7.4 2 2 7.3 2 13.8C2 21.8 11.4 30.2 13.4 31.9C13.8 32.2 14.2 32.2 14.6 31.9C16.6 30.2 26 21.8 26 13.8C26 7.3 20.6 2 14 2Z" fill="#6ED484" stroke="#151B20" stroke-width="2.0"/>
  <path d="M15.2 7.5L10.3 14.6H13.9L12.7 20.5L17.7 13.4H14.1L15.2 7.5Z" fill="#151B20"/>
</svg>`;

const PIN_RELOCATED_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="28" height="34" viewBox="0 0 28 34">
  <path d="M14 2C7.4 2 2 7.3 2 13.8C2 21.8 11.4 30.2 13.4 31.9C13.8 32.2 14.2 32.2 14.6 31.9C16.6 30.2 26 21.8 26 13.8C26 7.3 20.6 2 14 2Z" fill="#8CE07A" stroke="#151B20" stroke-width="2.2"/>
  <circle cx="14" cy="13.5" r="4.2" fill="#151B20"/>
</svg>`;

const PIN_SELECTED_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="34" height="42" viewBox="0 0 34 42">
  <path d="M17 2C8.7 2 2 8.7 2 17C2 27 13.8 37.3 16.3 39.4C16.7 39.8 17.3 39.8 17.7 39.4C20.2 37.3 32 27 32 17C32 8.7 25.3 2 17 2Z" fill="#E5AD55" stroke="#151B20" stroke-width="2.6"/>
  <circle cx="17" cy="16.5" r="7.2" fill="#151B20" stroke="#EEF2F6" stroke-width="1.6"/>
  <path d="M18 11.8L14.2 17H16.8L16 21.2L19.8 16H17.2L18 11.8Z" fill="#E5AD55"/>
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
  focusedDistrict,
  sites,
  selectedSiteId,
  showSites = true,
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

  // Automatically switch to Street Map + Highways when entering Relocate Mode so roads & parcels are clear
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

  // Enrich district polygons with is_focused flag + generate label centroids
  const { enrichedDistricts, districtLabels } = useMemo(() => {
    if (!districtsGeo) {
      return {
        enrichedDistricts: { type: "FeatureCollection", features: [] } as GeoJSON.FeatureCollection,
        districtLabels: { type: "FeatureCollection", features: [] } as GeoJSON.FeatureCollection,
      };
    }
    const labelFeats: GeoJSON.Feature[] = [];
    const feats = districtsGeo.features.map((f) => {
      const dn = String(f.properties?.district_name ?? "");
      const isFocused = focusedNorm ? normDistrict(dn) === focusedNorm : false;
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
    };
  }, [districtsGeo, focusedNorm]);

  // Build sites GeoJSON
  const sitesGeo = useMemo<GeoJSON.FeatureCollection>(() => {
    if (!showSites) return { type: "FeatureCollection", features: [] };
    const visibleSites = sites.filter(
      (s) => showReserveCandidates || s.is_open || s.site_id === selectedSiteId,
    );
    return {
      type: "FeatureCollection",
      features: visibleSites.map((s) => ({
        type: "Feature",
        geometry: { type: "Point", coordinates: [s.lon, s.lat] },
        properties: {
          site_id: s.site_id,
          site_name: s.site_name,
          district_name: s.district_name,
          is_open: s.is_open ? 1 : 0,
          is_relocated: s.is_relocated ? 1 : 0,
          is_selected: s.site_id === selectedSiteId ? 1 : 0,
          is_focused_dist: !focusedNorm || normDistrict(s.district_name) === focusedNorm ? 1 : 0,
          priority_rank: s.priority_rank,
          spend_lakh: s.spend_lakh,
          marginal_kwh: Math.round(s.marginal_kwh),
          status: s.status ?? (s.is_open ? "Planned" : "Reserve"),
        },
      })),
    };
  }, [showSites, sites, showReserveCandidates, selectedSiteId, focusedNorm]);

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

    map.on("load", () => {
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
            "#8CE07A",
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

      // Existing EV Chargers in state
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
            ? ["interpolate", ["linear"], ["zoom"], 5, 1.8, 10, 3.0, 13, 4.2]
            : ["interpolate", ["linear"], ["zoom"], 5, 1.35, 10, 2.25, 13, 3.35],
          "circle-color": "#8CE07A",
          "circle-opacity": replaceMode ? 0.14 : 0.11,
        },
      });
      map.addLayer({
        id: "ws-chargers-dots",
        type: "circle",
        source: "ws-chargers",
        paint: {
          "circle-radius": replaceMode
            ? ["interpolate", ["linear"], ["zoom"], 5, 1.3, 10, 2.2, 13, 3.2]
            : ["interpolate", ["linear"], ["zoom"], 5, 1.0, 10, 1.75, 13, 2.7],
          "circle-color": isLightRef.current ? "#2B3640" : "#EEF2F6",
          "circle-stroke-color": isLightRef.current ? "#FFFFFF" : "#151B20",
          "circle-stroke-width": replaceMode ? 0.6 : 0.45,
          "circle-opacity": replaceMode ? 0.92 : 0.90,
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
          "line-color": "#8CE07A",
          "line-width": 2.2,
          "line-dasharray": [2.5, 2.5],
          "line-opacity": 0.95,
        },
      });

      // Candidate, Recommended, Relocated & Selected Site pins
      map.addSource("ws-sites", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      map.addLayer({
        id: "ws-sites-rec-halo",
        type: "circle",
        source: "ws-sites",
        filter: ["==", ["get", "is_open"], 1],
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 6, 10, 9.5, 13, 13],
          "circle-color": "rgba(120, 185, 154, 0.22)",
          "circle-stroke-color": "rgba(120, 185, 154, 0.6)",
          "circle-stroke-width": 1.1,
          "circle-opacity": [
            "case",
            ["==", ["get", "is_focused_dist"], 1],
            0.85,
            0.22,
          ],
        },
      });
      map.addLayer({
        id: "ws-sites-ring",
        type: "circle",
        source: "ws-sites",
        filter: ["==", ["get", "is_selected"], 1],
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 10, 10, 14, 13, 18],
          "circle-color": "rgba(229, 173, 85, 0.24)",
          "circle-stroke-color": "#E5AD55",
          "circle-stroke-width": 2.2,
        },
      });

      void Promise.all([
        addSvgSprite(map, "ws-pin-candidate", PIN_CANDIDATE_SVG, 22, 22),
        addSvgSprite(map, "ws-pin-recommended", PIN_RECOMMENDED_SVG, 28, 34),
        addSvgSprite(map, "ws-pin-relocated", PIN_RELOCATED_SVG, 28, 34),
        addSvgSprite(map, "ws-pin-selected", PIN_SELECTED_SVG, 34, 42),
      ]).then(() => {
        if (!map.getLayer("ws-sites-pins")) {
          map.addLayer({
            id: "ws-sites-pins",
            type: "symbol",
            source: "ws-sites",
            layout: {
              "icon-image": [
                "case",
                ["==", ["get", "is_selected"], 1],
                "ws-pin-selected",
                ["==", ["get", "is_relocated"], 1],
                "ws-pin-relocated",
                ["==", ["get", "is_open"], 1],
                "ws-pin-recommended",
                "ws-pin-candidate",
              ],
              "icon-size": ["interpolate", ["linear"], ["zoom"], 5, 0.64, 8.5, 0.85, 12, 1.05],
              "icon-anchor": [
                "case",
                [
                  "any",
                  ["==", ["get", "is_selected"], 1],
                  ["==", ["get", "is_open"], 1],
                  ["==", ["get", "is_relocated"], 1],
                ],
                "bottom",
                "center",
              ],
              "icon-allow-overlap": true,
              "icon-ignore-placement": true,
              "symbol-sort-key": [
                "case",
                ["==", ["get", "is_selected"], 1],
                100,
                ["==", ["get", "is_relocated"], 1],
                75,
                ["==", ["get", "is_open"], 1],
                50,
                10,
              ],
            },
            paint: {
              "icon-opacity": [
                "case",
                ["==", ["get", "is_focused_dist"], 1],
                1,
                0.38,
              ],
            },
          });
        }

        map.on("mouseenter", "ws-sites-pins", () => {
          if (!replaceMoveRef.current) map.getCanvas().style.cursor = "pointer";
        });
        map.on("mouseleave", "ws-sites-pins", () => {
          map.getCanvas().style.cursor = replaceMoveRef.current ? "crosshair" : "";
          popup.remove();
        });
        map.on("mousemove", "ws-sites-pins", (e) => {
          if (replaceMoveRef.current) return;
          const feat = e.features?.[0];
          if (!feat) return;
          const p = feat.properties ?? {};
          const coords = (feat.geometry as GeoJSON.Point).coordinates as [number, number];
          const isRec = Number(p.is_open) === 1;
          const isSel = Number(p.is_selected) === 1;
          const isReloc = Number(p.is_relocated) === 1;
          const statusTxt = isSel
            ? "Selected"
            : isReloc
              ? "Relocated Location"
              : isRec
                ? "Included in Plan"
                : "Reserve Candidate";
          popup
            .setLngLat(coords)
            .setHTML(
              `<div style="font-size:11.5px;line-height:1.4">
                <div style="font-weight:700;color:${isSel ? "var(--ux-warning)" : isReloc ? "var(--ux-accent-text)" : isRec ? "var(--ux-success)" : "var(--ux-text)"}">#${p.priority_rank} · ${p.site_name}</div>
                <div style="color:var(--ux-muted);font-size:10.5px">${p.district_name} · ${statusTxt}</div>
                <div style="margin-top:3px;color:var(--ux-text);font-weight:600">+${p.marginal_kwh} kWh/d · ₹${Number(p.spend_lakh).toFixed(1)} L</div>
              </div>`,
            )
            .addTo(map);
        });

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
        if (map.getLayer("ws-sites-pins")) {
          const siteHits = map.queryRenderedFeatures(e.point, { layers: ["ws-sites-pins"] });
          if (siteHits.length > 0) {
            const sid = String(siteHits[0].properties?.site_id ?? "");
            if (sid && onSelectSiteRef.current) {
              onSelectSiteRef.current(sid);
              return;
            }
          }
        }
        const distHits = map.queryRenderedFeatures(e.point, { layers: ["ws-districts-fill"] });
        if (distHits.length > 0 && onSelectDistrictRef.current) {
          const dName = String(distHits[0].properties?.district_name ?? "");
          if (dName) onSelectDistrictRef.current(dName);
        }
      });
    });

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
      isLight ? "#2D8020" : "#8CE07A",
      ["boolean", ["feature-state", "hover"], false],
      isLight ? "#151B20" : "#EEF2F6",
      isLight ? "rgba(21, 27, 32, 0.36)" : "rgba(238, 242, 246, 0.38)",
    ]);
    if (map.getLayer("ws-district-labels-layer")) {
      map.setPaintProperty("ws-district-labels-layer", "text-color", isLight && !isStreet ? "#151B20" : "#EEF2F6");
      map.setPaintProperty("ws-district-labels-layer", "text-halo-color", isLight && !isStreet ? "#FFFFFF" : "#151B20");
    }
    map.setPaintProperty("ws-highways-line", "line-color", isLight ? "#A36A14" : "#E5AD55");
    map.setPaintProperty("ws-chargers-glow", "circle-color", isLight ? "#2D8020" : "#8CE07A");
    map.setPaintProperty("ws-chargers-dots", "circle-color", isLight ? "#2B3640" : "#EEF2F6");
    map.setPaintProperty("ws-chargers-dots", "circle-stroke-color", isLight ? "#FFFFFF" : "#151B20");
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

  // Push existing chargers
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const src = map.getSource("ws-chargers") as maplibregl.GeoJSONSource | undefined;
    src?.setData(chargersGeo ?? { type: "FeatureCollection", features: [] });
    const vis = showChargers ? "visible" : "none";
    map.setLayoutProperty("ws-chargers-glow", "visibility", vis);
    map.setLayoutProperty("ws-chargers-dots", "visibility", vis);
  }, [chargersGeo, showChargers, mapReady]);

  // Push candidate & recommended sites without fighting fitBounds
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    (map.getSource("ws-sites") as maplibregl.GeoJSONSource | undefined)?.setData(sitesGeo);
  }, [sitesGeo, mapReady]);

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
      el.innerHTML = `<span style="background:#8CE07A;color:#0E1418;font-size:9px;font-weight:800;padding:1px 6px;border-radius:99px;margin-bottom:2px;box-shadow:0 2px 8px rgba(0,0,0,0.5)">NEW PIN (DRAG)</span><span style="width:16px;height:16px;border-radius:99px;background:#8CE07A;border:2.5px solid #EEF2F6"></span>`;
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

      {/* Bottom-Left Compact Legend + Disparity Bar + Layer Toggles */}
      <div className="absolute bottom-3 left-3 z-10 inline-flex flex-wrap items-center rounded bg-rail/50 border border-ash divide-x divide-ash overflow-hidden text-[11px] text-ivory backdrop-blur-lg shadow-xl">
        <span className="flex items-center gap-1.5 px-3 py-1.5">
          <span className="text-sage font-medium">Supplied</span>
          <span
            className="h-2 w-12 rounded-full"
            style={{
              background:
                "linear-gradient(90deg, #3A7A63 0%, #6ED484 25%, #A8BC88 45%, #E5AD55 62%, #E5905E 80%, #E47768 100%)",
            }}
          />
          <span className="text-dusty-coral font-medium">Deficit</span>
        </span>
        {showSites && (
          <div className="flex items-center gap-3 px-3 py-1.5">
            <span className="flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-[#6ED484] border border-ivory inline-block" />
              <span>Funded Site</span>
            </span>
            <span className="flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-[#8CE07A] border border-ivory inline-block" />
              <span>Relocated</span>
            </span>
            <span className="flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-[#E5AD55] border border-graphite ring-1 ring-[#E5AD55] inline-block" />
              <span>Selected</span>
            </span>
            <button
              type="button"
              onClick={() => setShowReserveCandidates((v) => !v)}
              className={`flex items-center gap-1.5 transition-opacity ${showReserveCandidates ? "opacity-100" : "opacity-45"}`}
            >
              <span className="h-2 w-2 rotate-45 bg-[#E5AD55] border border-graphite inline-block" />
              <span>Reserve</span>
            </button>
          </div>
        )}
        <div className="flex items-center gap-3 px-3 py-1.5">
          <button
            type="button"
            onClick={() => setShowChargers((v) => !v)}
            className={`flex items-center gap-1.5 transition-opacity ${showChargers ? "opacity-100" : "opacity-45"}`}
          >
            <span className="h-2 w-2 rounded-full bg-ivory inline-block" />
            <span>Existing Chargers</span>
          </button>
          <button
            type="button"
            onClick={() => setShowHighways((v) => !v)}
            className={`flex items-center gap-1.5 transition-opacity ${showHighways ? "opacity-100" : "opacity-45"}`}
          >
            <Route className="h-3 w-3 text-muted-amber" />
            <span>Highways</span>
          </button>
        </div>
      </div>
    </div>
  );
};
