import React, { useEffect, useMemo, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { Crosshair, Layers, Maximize2, Minimize2, Move } from "lucide-react";
import type { RankedSiteOption, TrackedSite } from "../types";
import { DISPARITY_COLOR_STOPS } from "../utils";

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
  <polygon points="11,2 20,11 11,20 2,11" fill="#4338CA" stroke="#E0E7FF" stroke-width="2.2" />
  <circle cx="11" cy="11" r="2.2" fill="#E0E7FF" />
</svg>`;

const PIN_RECOMMENDED_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="28" height="34" viewBox="0 0 28 34">
  <path d="M14 2C7.4 2 2 7.3 2 13.8C2 21.8 11.4 30.2 13.4 31.9C13.8 32.2 14.2 32.2 14.6 31.9C16.6 30.2 26 21.8 26 13.8C26 7.3 20.6 2 14 2Z" fill="#10B981" stroke="#FFFFFF" stroke-width="2.2"/>
  <path d="M15.2 7.5L10.3 14.6H13.9L12.7 20.5L17.7 13.4H14.1L15.2 7.5Z" fill="#FFFFFF"/>
</svg>`;

const PIN_SELECTED_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="34" height="42" viewBox="0 0 34 42">
  <path d="M17 2C8.7 2 2 8.7 2 17C2 27 13.8 37.3 16.3 39.4C16.7 39.8 17.3 39.8 17.7 39.4C20.2 37.3 32 27 32 17C32 8.7 25.3 2 17 2Z" fill="#FACC15" stroke="#16141A" stroke-width="2.6"/>
  <circle cx="17" cy="16.5" r="7.2" fill="#16141A" stroke="#FFFFFF" stroke-width="1.6"/>
  <path d="M18 11.8L14.2 17H16.8L16 21.2L19.8 16H17.2L18 11.8Z" fill="#FACC15"/>
</svg>`;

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
        layers: [{ id: "bg", type: "background", paint: { "background-color": "#131118" } }],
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
      });
      map.addLayer({
        id: "ws-districts-fill",
        type: "fill",
        source: "ws-districts",
        paint: {
          "fill-antialias": false,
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
          "line-color": "#16141A",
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
            "#5EEAD4",
            "rgba(255, 249, 240, 0.36)",
          ],
          "line-width": [
            "case",
            ["==", ["get", "is_focused"], 1],
            2.2,
            0.7,
          ],
        },
      });

      // National Highways overlay (subtle warm amber)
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
          "line-color": "#F59E0B",
          "line-width": ["interpolate", ["linear"], ["zoom"], 5, 0.8, 10, 1.4, 13, 2.2],
          "line-opacity": 0.38,
        },
      });

      // Existing EV Chargers in state (subdued cool cyan dots so site pins stand out cleanly)
      map.addSource("ws-chargers", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      map.addLayer({
        id: "ws-chargers-glow",
        type: "circle",
        source: "ws-chargers",
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 1.8, 10, 3.0, 13, 4.2],
          "circle-color": "#38BDF8",
          "circle-opacity": 0.16,
        },
      });
      map.addLayer({
        id: "ws-chargers-dots",
        type: "circle",
        source: "ws-chargers",
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 1.3, 10, 2.2, 13, 3.0],
          "circle-color": "#67E8F9",
          "circle-stroke-color": "#0F172A",
          "circle-stroke-width": 0.6,
          "circle-opacity": 0.78,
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
          "line-color": "#FDE047",
          "line-width": 2,
          "line-dasharray": [2.5, 2.5],
          "line-opacity": 0.9,
        },
      });

      // Candidate, Recommended & Selected Site pins (distinct custom icons + shapes)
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
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 6, 10, 9, 13, 12],
          "circle-color": "rgba(16, 185, 129, 0.20)",
          "circle-stroke-color": "rgba(16, 185, 129, 0.55)",
          "circle-stroke-width": 1,
          "circle-opacity": [
            "case",
            ["==", ["get", "is_focused_dist"], 1],
            0.9,
            0.25,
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
          "circle-color": "rgba(250, 204, 21, 0.25)",
          "circle-stroke-color": "#FACC15",
          "circle-stroke-width": 2.4,
        },
      });

      void Promise.all([
        addSvgSprite(map, "ws-pin-candidate", PIN_CANDIDATE_SVG, 22, 22),
        addSvgSprite(map, "ws-pin-recommended", PIN_RECOMMENDED_SVG, 28, 34),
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
                ["==", ["get", "is_open"], 1],
                "ws-pin-recommended",
                "ws-pin-candidate",
              ],
              "icon-size": ["interpolate", ["linear"], ["zoom"], 5, 0.62, 8.5, 0.82, 12, 1.0],
              "icon-anchor": [
                "case",
                ["any", ["==", ["get", "is_selected"], 1], ["==", ["get", "is_open"], 1]],
                "bottom",
                "center",
              ],
              "icon-allow-overlap": true,
              "icon-ignore-placement": true,
              "symbol-sort-key": [
                "case",
                ["==", ["get", "is_selected"], 1],
                100,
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
          const feat = e.features?.[0];
          if (!feat) return;
          const p = feat.properties ?? {};
          const coords = (feat.geometry as GeoJSON.Point).coordinates as [number, number];
          const isRec = Number(p.is_open) === 1;
          const isSel = Number(p.is_selected) === 1;
          popup
            .setLngLat(coords)
            .setHTML(
              `<div style="font-size:11.5px;line-height:1.4">
                <div style="font-weight:700;color:${isSel ? "#FACC15" : isRec ? "#34D399" : "#C4B5FD"}">#${p.priority_rank} · ${p.site_name}</div>
                <div style="color:#B8B1BE;font-size:10.5px">${p.district_name} · ${isSel ? "Selected Site" : isRec ? "Recommended Site" : "Candidate Option"}</div>
                <div style="margin-top:3px;color:#F5F2EB;font-weight:600">+${p.marginal_kwh} kWh/d · ₹${Number(p.spend_lakh).toFixed(1)} L</div>
              </div>`,
            )
            .addTo(map);
        });

        setMapReady(true);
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
              <div style="font-weight:700;color:#7DD3FC">${p.cpo || "Public EV Charger"}</div>
              <div style="color:#B8B1BE;font-size:10px">${p.city || p.district || "Existing Station"} · ${p.rating_kw ? `${p.rating_kw} kW` : "Operational"}</div>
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
        const siteHits = map.queryRenderedFeatures(e.point, { layers: ["ws-sites-pins"] });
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
      el.innerHTML = `<span style="background:#FB7185;color:#16141A;font-size:9px;font-weight:800;padding:1px 5px;border-radius:99px;margin-bottom:2px;box-shadow:0 2px 6px rgba(0,0,0,0.6)">ORIGINAL</span><span style="width:12px;height:12px;border-radius:99px;background:#FB7185;border:2px solid #fff;box-shadow:0 0 10px rgba(251,113,133,0.9)"></span>`;
      origMarkerRef.current = new maplibregl.Marker({ element: el, anchor: "bottom" })
        .setLngLat([replaceMode.origLon, replaceMode.origLat])
        .addTo(map);
    } else {
      origMarkerRef.current.setLngLat([replaceMode.origLon, replaceMode.origLat]);
    }

    if (!customMarkerRef.current) {
      const el = document.createElement("div");
      el.className = "flex flex-col items-center cursor-grab active:cursor-grabbing";
      el.innerHTML = `<span style="background:#2DD4BF;color:#16141A;font-size:9px;font-weight:800;padding:1px 6px;border-radius:99px;margin-bottom:2px;box-shadow:0 2px 8px rgba(0,0,0,0.6)">NEW PIN (DRAG)</span><span style="width:16px;height:16px;border-radius:99px;background:#2DD4BF;border:2.5px solid #ECFEFF;box-shadow:0 0 14px rgba(45,212,191,0.95)"></span>`;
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
          ? "fixed inset-3 z-30 rounded-2xl border border-white/20 bg-[#131118] overflow-hidden shadow-2xl"
          : `relative w-full ${heightClass} rounded-2xl border border-white/15 bg-[#131118] overflow-hidden`
      }
    >
      <div ref={containerRef} className="absolute inset-0 h-full w-full" />

      {/* Top-Left District & Pin Guidance Chip */}
      <div className="pointer-events-none absolute top-3 left-3 z-10 flex flex-wrap items-center gap-2">
        <div className="rounded-full bg-[#1B1824]/92 border border-white/15 px-3 py-1 text-[11px] font-semibold text-[#F5F2EB] backdrop-blur-md shadow-lg">
          {focusedDistrict ? `District: ${focusedDistrict}` : "Statewide District View"}
        </div>
        {replaceMode && (
          <div className="flex items-center gap-1.5 rounded-full bg-teal-500/15 border border-teal-400/40 px-3 py-1 text-[11px] font-medium text-[#5EEAD4] backdrop-blur-md">
            <Move className="h-3 w-3" />
            <span>Drag teal pin or click district map</span>
          </div>
        )}
      </div>

      {/* Top-Right Fit District + Fullscreen Expand Controls */}
      <div className="absolute top-3 right-3 z-10 flex items-center gap-2">
        <button
          type="button"
          onClick={fitFocusBounds}
          title="Fit district boundaries"
          className="flex items-center gap-1.5 rounded-full bg-[#1B1824]/92 border border-white/15 px-3 py-1 text-[11px] font-medium text-[#D8D3DE] hover:text-[#5EEAD4] hover:border-teal-400/40 backdrop-blur-md transition-colors"
        >
          <Crosshair className="h-3 w-3" />
          <span>Fit District</span>
        </button>
        {!replaceMode && (
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            title={expanded ? "Exit full map" : "Expand map to full view"}
            className="flex items-center gap-1.5 rounded-full bg-[#1B1824]/92 border border-white/15 px-3 py-1 text-[11px] font-medium text-[#D8D3DE] hover:text-[#5EEAD4] hover:border-teal-400/40 backdrop-blur-md transition-colors"
          >
            {expanded ? <Minimize2 className="h-3 w-3" /> : <Maximize2 className="h-3 w-3" />}
            <span>{expanded ? "Collapse" : "Full Map"}</span>
          </button>
        )}
      </div>

      {/* Bottom-Left Compact Legend + Disparity Bar + Layer Toggles */}
      <div className="absolute bottom-3 left-3 z-10 flex flex-wrap items-center gap-2.5 rounded-xl bg-[#1B1824]/92 border border-white/15 px-3 py-2 text-[10.5px] text-[#D8D3DE] backdrop-blur-md shadow-xl">
        <span className="flex items-center gap-1.5 pr-1 border-r border-white/15">
          <span className="text-[#5EEAD4]">Supplied</span>
          <span
            className="h-2 w-14 rounded-full"
            style={{
              background:
                "linear-gradient(90deg, #0D7377 0%, #4B4E7D 45%, #D95338 80%, #C82D4C 100%)",
            }}
          />
          <span className="text-[#FDA4AF]">Deficit</span>
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-3 w-3 rounded-full bg-[#10B981] border-2 border-white inline-block" />
          <span>Recommended Pin</span>
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-3 w-3 rounded-full bg-[#FACC15] border-2 border-[#16141A] ring-1 ring-[#FACC15] inline-block" />
          <span>Selected</span>
        </span>
        <button
          type="button"
          onClick={() => setShowReserveCandidates((v) => !v)}
          className={`flex items-center gap-1.5 transition-opacity ${showReserveCandidates ? "opacity-100" : "opacity-45"}`}
        >
          <span className="h-2.5 w-2.5 rotate-45 bg-[#4338CA] border border-[#E0E7FF] inline-block" />
          <span>Candidate</span>
        </button>
        <button
          type="button"
          onClick={() => setShowChargers((v) => !v)}
          className={`flex items-center gap-1.5 border-l border-white/15 pl-2.5 transition-opacity ${showChargers ? "opacity-100" : "opacity-45"}`}
        >
          <span className="h-2 w-2 rounded-full bg-[#67E8F9] inline-block" />
          <span>Existing EVs</span>
        </button>
        <button
          type="button"
          onClick={() => setShowHighways((v) => !v)}
          className={`flex items-center gap-1.5 transition-opacity ${showHighways ? "opacity-100" : "opacity-45"}`}
        >
          <Layers className="h-3 w-3 text-[#F59E0B]" />
          <span>Highways</span>
        </button>
      </div>
    </div>
  );
};
