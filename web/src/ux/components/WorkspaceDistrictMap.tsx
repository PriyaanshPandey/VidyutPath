import React, { useEffect, useMemo, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { Crosshair, Layers, Maximize2, Minimize2, Move } from "lucide-react";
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
  onSelectSite?: (siteId: string) => void;
  onSelectDistrict?: (districtName: string) => void;
  // Interactive pin-replacement mode (used inside PinReplaceModal)
  replaceMode?: {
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

export const toWorkspacePoints = (
  ranked: RankedSiteOption[],
  tracked?: TrackedSite[],
): WorkspaceSitePoint[] => {
  const trackedById = new Map<string, TrackedSite>();
  for (const t of tracked ?? []) trackedById.set(t.site_id, t);
  return ranked.map((s) => {
    const tr = trackedById.get(s.site_id);
    return {
      site_id: s.site_id,
      site_name: s.site_name,
      city_id: s.city_id,
      district_name: s.district_name,
      lat: tr?.override ? tr.override.new_lat : s.lat,
      lon: tr?.override ? tr.override.new_lon : s.lon,
      is_open: s.is_open,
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
  onSelectSite,
  onSelectDistrict,
  replaceMode,
  heightClass = "h-[460px]",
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
  const [showChargers, setShowChargers] = useState(true);
  const [showHighways, setShowHighways] = useState(Boolean(replaceMode));
  const [showReserveCandidates, setShowReserveCandidates] = useState(true);

  const onSelectSiteRef = useRef(onSelectSite);
  onSelectSiteRef.current = onSelectSite;
  const onSelectDistrictRef = useRef(onSelectDistrict);
  onSelectDistrictRef.current = onSelectDistrict;
  const replaceMoveRef = useRef(replaceMode?.onMovePin);
  replaceMoveRef.current = replaceMode?.onMovePin;

  const focusedNorm = normDistrict(focusedDistrict);

  // Enrich district polygons with is_focused flag
  const enrichedDistricts = useMemo<GeoJSON.FeatureCollection>(() => {
    if (!districtsGeo) return { type: "FeatureCollection", features: [] };
    return {
      type: "FeatureCollection",
      features: districtsGeo.features.map((f) => {
        const dn = String(f.properties?.district_name ?? "");
        const isFocused = focusedNorm ? normDistrict(dn) === focusedNorm : false;
        return {
          ...f,
          properties: {
            ...(f.properties ?? {}),
            is_focused: isFocused ? 1 : 0,
          },
        };
      }),
    };
  }, [districtsGeo, focusedNorm]);

  // Build sites GeoJSON
  const sitesGeo = useMemo<GeoJSON.FeatureCollection>(() => {
    const visibleSites = sites.filter((s) => showReserveCandidates || s.is_open || s.site_id === selectedSiteId);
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
          is_selected: s.site_id === selectedSiteId ? 1 : 0,
          is_focused_dist: !focusedNorm || normDistrict(s.district_name) === focusedNorm ? 1 : 0,
          priority_rank: s.priority_rank,
          spend_lakh: s.spend_lakh,
          marginal_kwh: Math.round(s.marginal_kwh),
          status: s.status ?? (s.is_open ? "Recommended" : "Candidate"),
        },
      })),
    };
  }, [sites, showReserveCandidates, selectedSiteId, focusedNorm]);

  // Helper to zoom smoothly onto the focused district, sites, or full state
  const fitFocusBounds = () => {
    const map = mapRef.current;
    if (!map) return;

    window.requestAnimationFrame(() => {
      map.resize();

      if (replaceMode) {
        const matchingDist = districtsGeo?.features.filter(
          (f) => normDistrict(String(f.properties?.district_name ?? "")) === focusedNorm,
        );
        const distBox = matchingDist && matchingDist.length > 0 ? bboxFromFeatures(matchingDist) : null;
        if (distBox) {
          map.fitBounds(distBox, { padding: 36, duration: 550, maxZoom: 12.2 });
          return;
        }
        const dLon = Math.max(0.08, Math.abs(replaceMode.customLon - replaceMode.origLon) * 2.2);
        const dLat = Math.max(0.08, Math.abs(replaceMode.customLat - replaceMode.origLat) * 2.2);
        const midLon = (replaceMode.origLon + replaceMode.customLon) / 2;
        const midLat = (replaceMode.origLat + replaceMode.customLat) / 2;
        map.fitBounds(
          [
            [midLon - dLon, midLat - dLat],
            [midLon + dLon, midLat + dLat],
          ],
          { padding: 48, duration: 550, maxZoom: 12.5 },
        );
        return;
      }

      if (focusedDistrict && districtsGeo) {
        const match = districtsGeo.features.filter(
          (f) => normDistrict(String(f.properties?.district_name ?? "")) === focusedNorm,
        );
        const distBox = bboxFromFeatures(match);
        if (distBox) {
          map.fitBounds(distBox, { padding: 40, duration: 600, maxZoom: 11.8 });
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
            map.fitBounds(sBox, { padding: 60, duration: 600, maxZoom: 10.6 });
            return;
          }
        }
      }

      if (districtsGeo && districtsGeo.features.length > 0) {
        const stateBox = bboxFromFeatures(districtsGeo.features);
        if (stateBox) {
          map.fitBounds(stateBox, { padding: 28, duration: 600 });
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
        if (sBox) map.fitBounds(sBox, { padding: 44, duration: 600 });
      }
    });
  };

  // Initialize MapLibre once
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

    const initialCenter: [number, number] = replaceMode
      ? [replaceMode.origLon, replaceMode.origLat]
      : sites[0]
        ? [sites[0].lon, sites[0].lat]
        : [78.96, 21.5];

    const map = new maplibregl.Map({
      container: containerRef.current,
      style: {
        version: 8,
        sources: {},
        layers: [{ id: "bg", type: "background", paint: { "background-color": isLightRef.current ? "#F3F5F7" : "#101519" } }],
      },
      center: initialCenter,
      zoom: replaceMode ? 11 : 6.2,
      minZoom: 4,
      maxZoom: 16,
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
          "fill-opacity": [
            "case",
            ["==", ["get", "is_focused"], 1],
            0.94,
            focusedNorm ? 0.24 : 0.88,
          ],
        },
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
            3.0,
            1.2,
          ],
          "line-opacity": 0.85,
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
            "rgba(238, 242, 246, 0.38)",
          ],
          "line-width": [
            "case",
            ["==", ["get", "is_focused"], 1],
            2.2,
            0.7,
          ],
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
          "line-opacity": 0.42,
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
          "circle-color": "#A3C9A5",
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
          "circle-color": "#EEF2F6",
          "circle-stroke-color": "#151B20",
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
          "line-color": "#A3C9A5",
          "line-width": 2,
          "line-dasharray": [2.5, 2.5],
          "line-opacity": 0.9,
        },
      });

      // Candidate & Recommended Site pins (crisp un-smeared pins)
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
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 6.0, 10, 8.8, 13, 11],
          "circle-color": "rgba(120, 185, 154, 0.20)",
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
          "circle-radius": 12,
          "circle-color": "rgba(163, 201, 165, 0.22)",
          "circle-stroke-color": "#A3C9A5",
          "circle-stroke-width": 2.0,
        },
      });
      map.addLayer({
        id: "ws-sites-circles",
        type: "circle",
        source: "ws-sites",
        paint: {
          "circle-radius": [
            "case",
            ["==", ["get", "is_selected"], 1],
            ["interpolate", ["linear"], ["zoom"], 5, 5.5, 10, 7.2, 13, 8.8],
            ["==", ["get", "is_open"], 1],
            ["interpolate", ["linear"], ["zoom"], 5, 3.8, 10, 5.0, 13, 6.4],
            ["interpolate", ["linear"], ["zoom"], 5, 2.2, 10, 3.0, 13, 3.8],
          ],
          "circle-color": [
            "case",
            ["==", ["get", "is_selected"], 1],
            "#A3C9A5",
            ["==", ["get", "is_open"], 1],
            "#78B99A",
            "#E5AD55",
          ],
          "circle-stroke-color": [
            "case",
            ["==", ["get", "is_open"], 1],
            "#EEF2F6",
            "#151B20",
          ],
          "circle-stroke-width": [
            "case",
            ["==", ["get", "is_selected"], 1],
            2.2,
            ["==", ["get", "is_open"], 1],
            1.6,
            0.9,
          ],
          "circle-opacity": [
            "case",
            ["==", ["get", "is_focused_dist"], 1],
            0.98,
            0.30,
          ],
        },
      });

      // Site hover & click
      map.on("mouseenter", "ws-sites-circles", () => {
        if (!replaceMoveRef.current) map.getCanvas().style.cursor = "pointer";
      });
      map.on("mouseleave", "ws-sites-circles", () => {
        map.getCanvas().style.cursor = replaceMoveRef.current ? "crosshair" : "";
        popup.remove();
      });
      map.on("mousemove", "ws-sites-circles", (e) => {
        const feat = e.features?.[0];
        if (!feat) return;
        const p = feat.properties ?? {};
        const coords = (feat.geometry as GeoJSON.Point).coordinates as [number, number];
        const isRec = Number(p.is_open) === 1;
        popup
          .setLngLat(coords)
          .setHTML(
            `<div style="font-size:11.5px;line-height:1.4">
              <div style="font-weight:700;color:${isRec ? "var(--ux-success)" : "var(--ux-text)"}">#${p.priority_rank} · ${p.site_name}</div>
              <div style="color:var(--ux-muted);font-size:10.5px">${p.district_name} · ${isRec ? "Recommended" : "Reserve Candidate"}</div>
              <div style="margin-top:3px;color:var(--ux-text);font-weight:600">+${p.marginal_kwh} kWh/d · ₹${Number(p.spend_lakh).toFixed(1)} L</div>
            </div>`,
          )
          .addTo(map);
      });

      map.on("mouseenter", "ws-chargers-dots", () => {
        if (!replaceMoveRef.current) map.getCanvas().style.cursor = "pointer";
      });
      map.on("mouseleave", "ws-chargers-dots", () => {
        map.getCanvas().style.cursor = replaceMoveRef.current ? "crosshair" : "";
        popup.remove();
      });
      map.on("mousemove", "ws-chargers-dots", (e) => {
        const feat = e.features?.[0];
        if (!feat) return;
        const p = feat.properties ?? {};
        const coords = (feat.geometry as GeoJSON.Point).coordinates as [number, number];
        popup
          .setLngLat(coords)
          .setHTML(
            `<div style="font-size:11px;line-height:1.35">
              <div style="font-weight:700;color:var(--ux-accent-text)">${p.cpo || "Public EV Charger"}</div>
              <div style="color:var(--ux-muted);font-size:10px">${p.city || p.district || "Existing Station"} · ${p.rating_kw ? `${p.rating_kw} kW` : "Operational"}</div>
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
        const siteHits = map.queryRenderedFeatures(e.point, { layers: ["ws-sites-circles"] });
        if (siteHits.length > 0) {
          const sid = String(siteHits[0].properties?.site_id ?? "");
          if (sid && onSelectSiteRef.current) {
            onSelectSiteRef.current(sid);
            return;
          }
        }
        const distHits = map.queryRenderedFeatures(e.point, { layers: ["ws-districts-fill"] });
        if (distHits.length > 0 && onSelectDistrictRef.current) {
          const dName = String(distHits[0].properties?.district_name ?? "");
          if (dName) onSelectDistrictRef.current(dName);
        }
      });

      setMapReady(true);
    });

    if (replaceMode) {
      map.getCanvas().style.cursor = "crosshair";
    }

    mapRef.current = map;

    // ResizeObserver fixes modal opening size 0x0 or container width changes cleanly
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

  // Keep MapLibre canvas, outlines, charger dots, and site rings synced with Light / Dark theme
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    map.setPaintProperty("bg", "background-color", isLight ? "#F3F5F7" : "#101519");
    map.setPaintProperty("ws-districts-casing", "line-color", isLight ? "#FFFFFF" : "#151B20");
    map.setPaintProperty("ws-districts-line", "line-color", [
      "case",
      ["==", ["get", "is_focused"], 1],
      isLight ? "#2F6B3E" : "#A3C9A5",
      isLight ? "rgba(21, 27, 32, 0.36)" : "rgba(238, 242, 246, 0.38)",
    ]);
    map.setPaintProperty("ws-highways-line", "line-color", isLight ? "#A36A14" : "#E5AD55");
    map.setPaintProperty("ws-chargers-glow", "circle-color", isLight ? "#2F6B3E" : "#A3C9A5");
    map.setPaintProperty("ws-chargers-dots", "circle-color", isLight ? "#2B3640" : "#EEF2F6");
    map.setPaintProperty("ws-chargers-dots", "circle-stroke-color", isLight ? "#FFFFFF" : "#151B20");
    map.setPaintProperty("ws-sites-circles", "circle-stroke-color", [
      "case",
      ["==", ["get", "is_open"], 1],
      isLight ? "#151B20" : "#EEF2F6",
      isLight ? "#FFFFFF" : "#151B20",
    ]);
  }, [isLight, mapReady]);

  // Push district polygons & focus opacity updates
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    (map.getSource("ws-districts") as maplibregl.GeoJSONSource | undefined)?.setData(enrichedDistricts);
    map.setPaintProperty("ws-districts-fill", "fill-opacity", [
      "case",
      ["==", ["get", "is_focused"], 1],
      0.94,
      focusedNorm ? 0.24 : 0.88,
    ]);
    fitFocusBounds();
  }, [enrichedDistricts, focusedNorm, mapReady, sites.length]);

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

  // Push candidate & recommended sites without fighting district fitBounds
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    (map.getSource("ws-sites") as maplibregl.GeoJSONSource | undefined)?.setData(sitesGeo);
  }, [sitesGeo, mapReady]);

  // Replacement pins + connector line sync
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady || !replaceMode) return;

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

      {/* Top-Left District & Pin Guidance Bar */}
      <div className="pointer-events-none absolute top-3 left-3 z-10 inline-flex items-center rounded bg-rail/50 border border-ash divide-x divide-ash overflow-hidden backdrop-blur-lg shadow-lg text-xs">
        <div className="flex h-8 items-center px-3 font-semibold text-ivory whitespace-nowrap leading-none">
          {focusedDistrict ? `District: ${focusedDistrict}` : "Statewide District View"}
        </div>
        {replaceMode && (
          <div className="flex h-8 items-center gap-1.5 px-3 font-medium text-gold-text whitespace-nowrap leading-none">
            <Move className="h-3.5 w-3.5 shrink-0" />
            <span>Drag gold pin or click district map</span>
          </div>
        )}
      </div>

      {/* Top-Right Fit District + Fullscreen Expand Controls */}
      <div className="absolute top-3 right-3 z-10 inline-flex items-center rounded bg-rail/50 border border-ash divide-x divide-ash overflow-hidden backdrop-blur-lg shadow-lg text-xs">
        <button
          type="button"
          onClick={fitFocusBounds}
          title="Fit district boundaries"
          className="flex h-8 items-center gap-1.5 px-3 font-medium text-ivory hover:text-gold-text hover:bg-charcoal whitespace-nowrap leading-none transition-colors"
        >
          <Crosshair className="h-3.5 w-3.5 shrink-0" />
          <span>Fit District</span>
        </button>
        {!replaceMode && (
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            title={expanded ? "Exit full map" : "Expand map to full view"}
            className="flex h-8 items-center gap-1.5 px-3 font-medium text-ivory hover:text-gold-text hover:bg-charcoal whitespace-nowrap leading-none transition-colors"
          >
            {expanded ? <Minimize2 className="h-3.5 w-3.5 shrink-0" /> : <Maximize2 className="h-3.5 w-3.5 shrink-0" />}
            <span>{expanded ? "Collapse" : "Full Map"}</span>
          </button>
        )}
      </div>

      {/* Bottom-Left Compact Legend + Disparity Bar + Layer Toggles */}
      <div className="absolute bottom-3 left-3 z-10 inline-flex flex-wrap items-center rounded bg-rail/50 border border-ash divide-x divide-ash overflow-hidden text-[11px] text-ivory backdrop-blur-lg shadow-xl">
        <span className="flex items-center gap-1.5 px-3 py-1.5">
          <span className="text-sage font-medium">Supplied</span>
          <span
            className="h-2 w-14 rounded-full"
            style={{
              background:
                "linear-gradient(90deg, #3A7A63 0%, #78B99A 25%, #A8BC88 45%, #E5AD55 62%, #E5905E 80%, #E47768 100%)",
            }}
          />
          <span className="text-dusty-coral font-medium">Deficit</span>
        </span>
        <div className="flex items-center gap-3 px-3 py-1.5">
          <span className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-[#78B99A] border border-ivory" />
            <span>Recommended</span>
          </span>
          <button
            type="button"
            onClick={() => setShowReserveCandidates((v) => !v)}
            className={`flex items-center gap-1.5 transition-opacity ${showReserveCandidates ? "opacity-100" : "opacity-45"}`}
          >
            <span className="h-2 w-2 rounded-full bg-[#E5AD55]" />
            <span>Candidates</span>
          </button>
        </div>
        <div className="flex items-center gap-3 px-3 py-1.5">
          <button
            type="button"
            onClick={() => setShowChargers((v) => !v)}
            className={`flex items-center gap-1.5 transition-opacity ${showChargers ? "opacity-100" : "opacity-45"}`}
          >
            <span className="h-2 w-2 rounded-full bg-ivory" />
            <span>Existing Chargers</span>
          </button>
          <button
            type="button"
            onClick={() => setShowHighways((v) => !v)}
            className={`flex items-center gap-1.5 transition-opacity ${showHighways ? "opacity-100" : "opacity-45"}`}
          >
            <Layers className="h-3 w-3 text-muted-amber" />
            <span>Highways</span>
          </button>
        </div>
      </div>
    </div>
  );
};
