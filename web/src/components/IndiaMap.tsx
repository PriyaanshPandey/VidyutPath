import { useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import type { ExistingCharger, PlacedSiteRow, PlanStateRow, TrafficPlaza } from "../types";

interface IndiaMapProps {
  statesGeojson: GeoJSON.FeatureCollection | null;
  districtsGeojson: GeoJSON.FeatureCollection | null;
  highwaysGeojson: GeoJSON.FeatureCollection | null;
  trafficPlazas: TrafficPlaza[];
  planStates: PlanStateRow[];
  citySites: PlacedSiteRow[];
  existingChargers: ExistingCharger[];
  showExisting: boolean;
  showHighways: boolean;
  basemapMode: "dark" | "street";
  isExpanded?: boolean;
  colorMetric: "gap" | "spend";
  selectedState: string | null;
  selectedCity: string | null;
  selectedSiteId: string | null;
  onSelectState: (stateCode: string) => void;
  onSelectDistrict: (cityId: string, districtName: string) => void;
  onSelectSite: (siteId: string) => void;
  onSelectExistingStation?: (station: ExistingCharger) => void;
  onResetIndia: () => void;
}

interface HoverCard {
  title: string;
  subtitle: string;
  lines: string[];
  x: number;
  y: number;
}

const INDIA_BOUNDS: [[number, number], [number, number]] = [
  [67.8, 6.5],
  [97.8, 37.2],
];

function computeGeoJsonBounds(
  geom: GeoJSON.Geometry | null | undefined
): [[number, number], [number, number]] | null {
  if (!geom) return null;
  let minX = Infinity,
    minY = Infinity,
    maxX = -Infinity,
    maxY = -Infinity;
  const walk = (coords: unknown) => {
    if (!Array.isArray(coords)) return;
    if (typeof coords[0] === "number" && typeof coords[1] === "number") {
      const [x, y] = coords as [number, number];
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    } else {
      for (const c of coords) walk(c);
    }
  };
  if ("coordinates" in geom) walk(geom.coordinates);
  if (!Number.isFinite(minX)) return null;
  return [
    [minX, minY],
    [maxX, maxY],
  ];
}

export default function IndiaMap({
  statesGeojson,
  districtsGeojson,
  highwaysGeojson,
  trafficPlazas,
  planStates,
  citySites,
  existingChargers,
  showExisting,
  showHighways,
  basemapMode,
  isExpanded = false,
  colorMetric,
  selectedState,
  selectedCity,
  selectedSiteId,
  onSelectState,
  onSelectDistrict,
  onSelectSite,
  onSelectExistingStation,
  onResetIndia,
}: IndiaMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const [mapReady, setMapReady] = useState(false);
  const [hoverCard, setHoverCard] = useState<HoverCard | null>(null);

  const spendMapRef = useRef<Map<string, number>>(new Map());
  spendMapRef.current = new Map(planStates.map((r) => [r.state_code, r.actual_spend_inr]));

  const onSelectStateRef = useRef(onSelectState);
  onSelectStateRef.current = onSelectState;
  const onSelectDistrictRef = useRef(onSelectDistrict);
  onSelectDistrictRef.current = onSelectDistrict;
  const onSelectSiteRef = useRef(onSelectSite);
  onSelectSiteRef.current = onSelectSite;
  const onSelectExistingRef = useRef(onSelectExistingStation);
  onSelectExistingRef.current = onSelectExistingStation;

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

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
            attribution: "Tiles © Esri",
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
            attribution: "© OpenStreetMap contributors",
          },
        },
        layers: [
          {
            id: "bg",
            type: "background",
            paint: { "background-color": "#060b14" },
          },
          {
            id: "basemap-dark-tiles",
            type: "raster",
            source: "esri-dark-base",
            paint: { "raster-opacity": 0.9 },
          },
          {
            id: "basemap-street-tiles",
            type: "raster",
            source: "osm-street",
            layout: { visibility: "none" },
            paint: { "raster-opacity": 0.92 },
          },
        ],
      },
      center: [79.2, 22.4],
      zoom: 4.1,
      minZoom: 3.1,
      maxZoom: 16,
      attributionControl: false,
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");

    map.on("load", () => {
      // Layer 1: All 36 States/UTs (with WebGL hover state)
      map.addSource("india-states", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
        promoteId: "state_code",
      });
      map.addLayer({
        id: "india-states-fill",
        type: "fill",
        source: "india-states",
        paint: {
          "fill-color": ["coalesce", ["get", "_fillColor"], "#1c2d42"],
          "fill-opacity": [
            "case",
            ["boolean", ["feature-state", "hover"], false],
            0.92,
            ["coalesce", ["get", "_baseOpacity"], 0.72],
          ],
        },
      });
      map.addLayer({
        id: "basemap-dark-ref-tiles",
        type: "raster",
        source: "esri-dark-ref",
        minzoom: 6.5,
        paint: { "raster-opacity": 0.65 },
      });
      map.addLayer({
        id: "india-states-line",
        type: "line",
        source: "india-states",
        paint: {
          "line-color": [
            "case",
            ["boolean", ["feature-state", "hover"], false],
            "#facc15",
            "#94a3b8",
          ],
          "line-width": [
            "case",
            ["boolean", ["feature-state", "hover"], false],
            2.8,
            1.25,
          ],
        },
      });
      map.addLayer({
        id: "india-states-label",
        type: "symbol",
        source: "india-states",
        maxzoom: 6.2,
        layout: {
          "text-field": ["coalesce", ["get", "state_name"], ["get", "state_code"]],
          "text-font": ["Noto Sans Bold"],
          "text-size": 10.5,
          "text-allow-overlap": false,
        },
        paint: {
          "text-color": "#f1f5f9",
          "text-halo-color": "#060b14",
          "text-halo-width": 1.6,
        },
      });

      // Layer 1B: National Highways (Dual-layer glow) & IHMCL Toll Plazas
      map.addSource("india-highways", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      map.addLayer({
        id: "india-highways-glow",
        type: "line",
        source: "india-highways",
        paint: {
          "line-color": "#06b6d4",
          "line-width": ["interpolate", ["linear"], ["zoom"], 4, 2.2, 9, 5.0],
          "line-opacity": 0.22,
          "line-blur": 2,
        },
      });
      map.addLayer({
        id: "india-highways-line",
        type: "line",
        source: "india-highways",
        paint: {
          "line-color": "#67e8f9",
          "line-width": ["interpolate", ["linear"], ["zoom"], 4, 0.85, 9, 2.1],
          "line-opacity": 0.62,
        },
      });
      map.addSource("traffic-plazas", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      map.addLayer({
        id: "traffic-plazas-circle",
        type: "circle",
        source: "traffic-plazas",
        minzoom: 5.2,
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["get", "aadt"], 1000, 3.5, 45000, 8.5],
          "circle-color": "#a855f7",
          "circle-opacity": 0.75,
          "circle-stroke-color": "#f3e8ff",
          "circle-stroke-width": 0.9,
        },
      });

      // Layer 2: Districts within active State (with WebGL hover glow)
      map.addSource("state-districts", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
        generateId: true,
      });
      map.addLayer({
        id: "state-districts-fill",
        type: "fill",
        source: "state-districts",
        paint: {
          "fill-color": ["coalesce", ["get", "_distColor"], "#0284c7"],
          "fill-opacity": [
            "case",
            ["boolean", ["feature-state", "hover"], false],
            0.84,
            0.56,
          ],
        },
      });
      map.addLayer({
        id: "state-districts-line",
        type: "line",
        source: "state-districts",
        paint: {
          "line-color": [
            "case",
            ["boolean", ["feature-state", "hover"], false],
            "#facc15",
            "#38bdf8",
          ],
          "line-width": [
            "case",
            ["boolean", ["feature-state", "hover"], false],
            2.6,
            1.25,
          ],
          "line-opacity": 0.9,
        },
      });
      map.addLayer({
        id: "state-districts-label",
        type: "symbol",
        source: "state-districts",
        minzoom: 5.5,
        layout: {
          "text-field": ["coalesce", ["get", "district_name"], ["get", "name"]],
          "text-font": ["Noto Sans Regular"],
          "text-size": 10,
          "text-allow-overlap": false,
        },
        paint: {
          "text-color": "#e2e8f0",
          "text-halo-color": "#060b14",
          "text-halo-width": 1.4,
        },
      });

      // Layer 3: Existing EV Chargers (all 26,703 compact clusters nationally, exact pins when zoomed!)
      map.addSource("existing-chargers", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
        cluster: true,
        clusterMaxZoom: 9,
        clusterRadius: 22,
      });
      map.addLayer({
        id: "existing-clusters",
        type: "circle",
        source: "existing-chargers",
        filter: ["has", "point_count"],
        paint: {
          "circle-color": "#f59e0b",
          "circle-opacity": 0.82,
          "circle-stroke-color": "#090d14",
          "circle-stroke-width": 1.1,
          "circle-radius": ["step", ["get", "point_count"], 5.5, 50, 7.5, 300, 9.5, 1000, 11.5],
        },
      });
      map.addLayer({
        id: "existing-cluster-count",
        type: "symbol",
        source: "existing-chargers",
        filter: ["has", "point_count"],
        minzoom: 5.5,
        layout: {
          "text-field": "{point_count_abbreviated}",
          "text-font": ["Noto Sans Bold"],
          "text-size": 9,
        },
        paint: { "text-color": "#090d14" },
      });
      map.addLayer({
        id: "existing-chargers-unclustered",
        type: "circle",
        source: "existing-chargers",
        filter: ["!", ["has", "point_count"]],
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 6, 3.2, 11, 6.0],
          "circle-color": "#f59e0b",
          "circle-stroke-color": "#fffbeb",
          "circle-stroke-width": 1.0,
          "circle-opacity": 0.9,
        },
      });

      // Layer 4: Candidate & Recommended Sites in Selected District
      map.addSource("candidate-sites", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      map.addLayer({
        id: "candidate-sites-unchosen",
        type: "circle",
        source: "candidate-sites",
        filter: ["==", ["get", "is_open"], false],
        paint: {
          "circle-radius": 4.8,
          "circle-color": "#64748b",
          "circle-stroke-color": "#cbd5e1",
          "circle-stroke-width": 1.0,
          "circle-opacity": 0.85,
        },
      });
      map.addLayer({
        id: "candidate-sites-pulse",
        type: "circle",
        source: "candidate-sites",
        filter: ["==", ["get", "is_open"], true],
        paint: {
          "circle-radius": ["case", ["get", "is_selected"], 20, 14],
          "circle-color": ["case", ["get", "is_selected"], "#38bdf8", "#10b981"],
          "circle-opacity": 0.35,
        },
      });
      map.addLayer({
        id: "candidate-sites-open",
        type: "circle",
        source: "candidate-sites",
        filter: ["==", ["get", "is_open"], true],
        paint: {
          "circle-radius": ["case", ["get", "is_selected"], 11, 8.5],
          "circle-color": ["case", ["get", "is_selected"], "#38bdf8", "#10b981"],
          "circle-stroke-color": "#ffffff",
          "circle-stroke-width": ["case", ["get", "is_selected"], 3.0, 2.0],
        },
      });
      map.addLayer({
        id: "candidate-sites-rank",
        type: "symbol",
        source: "candidate-sites",
        filter: ["==", ["get", "is_open"], true],
        layout: {
          "text-field": ["get", "rank_label"],
          "text-font": ["Noto Sans Bold"],
          "text-size": 10,
        },
        paint: { "text-color": "#02140c" },
      });

      // Click handlers (top-most layer priority cleanly checked)
      map.on("click", "candidate-sites-open", (e) => {
        e.originalEvent.stopPropagation();
        const sid = e.features?.[0]?.properties?.site_id;
        if (sid) onSelectSiteRef.current(String(sid));
      });
      map.on("click", "candidate-sites-unchosen", (e) => {
        e.originalEvent.stopPropagation();
        const sid = e.features?.[0]?.properties?.site_id;
        if (sid) onSelectSiteRef.current(String(sid));
      });
      map.on("click", "existing-clusters", async (e) => {
        const feat = e.features?.[0];
        const cid = feat?.properties?.cluster_id;
        const src = map.getSource("existing-chargers") as maplibregl.GeoJSONSource | undefined;
        if (!src || !feat || cid == null || !feat.geometry || feat.geometry.type !== "Point") {
          return;
        }
        const zoom = await src.getClusterExpansionZoom(cid);
        map.easeTo({ center: feat.geometry.coordinates as [number, number], zoom: Math.min(13, zoom + 1) });
      });
      map.on("click", "existing-chargers-unclustered", (e) => {
        e.originalEvent.stopPropagation();
        const feat = e.features?.[0];
        const p = feat?.properties;
        const coords = feat?.geometry?.type === "Point" ? (feat.geometry.coordinates as [number, number]) : [0, 0];
        if (p && onSelectExistingRef.current) {
          onSelectExistingRef.current({
            station_id: String(p.station_id ?? ""),
            state_code: String(p.state_code ?? ""),
            station_name: String(p.station_name ?? ""),
            operator: String(p.operator ?? ""),
            govt_private: String(p.govt_private ?? ""),
            district_raw: String(p.district_raw ?? ""),
            city_village: String(p.city_village ?? ""),
            charger_summary: String(p.charger_summary ?? ""),
            total_connectors: Number(p.total_connectors ?? 0),
            total_power_kw: Number(p.total_power_kw ?? 0),
            access: String(p.access ?? "public"),
            effective_supply_kwh_day: Number(p.effective_supply_kwh_day ?? 0),
            lon: Number(coords[0]),
            lat: Number(coords[1]),
          });
        }
      });
      map.on("click", "state-districts-fill", (e) => {
        const props = e.features?.[0]?.properties;
        if (!props) return;
        const dName = String(props.district_name ?? props.name ?? "");
        const cid = String(props.city_id ?? "");
        onSelectDistrictRef.current(cid, dName);
      });
      map.on("click", "india-states-fill", (e) => {
        if (map.queryRenderedFeatures(e.point, { layers: ["state-districts-fill", "candidate-sites-open"] }).length > 0) {
          return;
        }
        const sc = e.features?.[0]?.properties?.state_code;
        if (sc) onSelectStateRef.current(String(sc));
      });

      let hoveredStateId: string | number | null = null;
      let hoveredDistId: string | number | null = null;

      // Hover tooltips across sites, existing stations, districts & states + WebGL highlight
      const setHoverLayer = (
        layerId: string,
        builder: (props: Record<string, unknown>, pt: maplibregl.Point, featId?: string | number) => void,
        onLeave?: () => void
      ) => {
        map.on("mousemove", layerId, (e) => {
          map.getCanvas().style.cursor = "pointer";
          const feat = e.features?.[0];
          const props = feat?.properties as Record<string, unknown> | undefined;
          if (props) builder(props, e.point, feat?.id);
        });
        map.on("mouseleave", layerId, () => {
          map.getCanvas().style.cursor = "";
          setHoverCard(null);
          onLeave?.();
        });
      };

      setHoverLayer("candidate-sites-open", (p, pt) =>
        setHoverCard({
          title: `★ #${p.rank_label} ${String(p.site_name ?? p.site_id)}`,
          subtitle: `Recommended ${String(p.parcel_type ?? "Site").replace("_", " ")}`,
          lines: [
            `Chargers: ${String(p.mix_label ?? "Planned")} (Tier ${p.grid_tier})`,
            `Cost: ₹${(Number(p.spend_inr ?? 0) / 1e5).toFixed(2)} L • +${Math.round(Number(p.marginal_sigma_kwh ?? 0))} kWh/d`,
            `Grid Dist: ${Math.round(Number(p.grid_dist_m ?? 0))}m`,
          ],
          x: pt.x,
          y: pt.y,
        })
      );

      setHoverLayer("existing-chargers-unclustered", (p, pt) =>
        setHoverCard({
          title: `${String(p.operator || "Existing EV Station")}${p.govt_private ? ` (${p.govt_private})` : ""}`,
          subtitle: `${String(p.city_village || p.district_raw || "")}${p.district_raw ? `, ${p.district_raw}` : ""} • Click pin for details`,
          lines: [
            `Location: ${String(p.station_name || p.station_id || "—").slice(0, 56)}`,
            `Chargers: ${String(p.charger_summary || `${Number(p.total_connectors || 1)} connectors`)} (${Math.round(Number(p.total_power_kw || 0))} kW)`,
            `Effective Supply: ${Math.round(Number(p.effective_supply_kwh_day ?? 0))} kWh/day`,
          ],
          x: pt.x,
          y: pt.y,
        })
      );
      setHoverLayer("traffic-plazas-circle", (p, pt) =>
        setHoverCard({
          title: `FASTag Toll: ${String(p.plaza_name ?? "NH Plaza")}`,
          subtitle: "Observed IHMCL Highway Traffic Node",
          lines: [
            `Daily Traffic: ${Math.round(Number(p.aadt ?? 0)).toLocaleString()} PCU/day`,
            `Car/Jeep/Van (mo): ${Math.round(Number(p.car_jeep_cnt ?? 0)).toLocaleString()} • Bus/Truck: ${Math.round(Number(p.bus_truck_cnt ?? 0)).toLocaleString()}`,
          ],
          x: pt.x,
          y: pt.y,
        })
      );

      setHoverLayer(
        "state-districts-fill",
        (p, pt, featId) => {
          if (hoveredDistId !== null && hoveredDistId !== featId) {
            map.setFeatureState({ source: "state-districts", id: hoveredDistId }, { hover: false });
          }
          if (featId !== undefined) {
            hoveredDistId = featId;
            map.setFeatureState({ source: "state-districts", id: featId }, { hover: true });
          }
          setHoverCard({
            title: `${String(p.district_name ?? p.name)} District`,
            subtitle: Number(p.spend_inr ?? 0) > 0 ? "Funded Priority Hub" : "District Overview",
            lines: [
              `Allocated: ₹${(Number(p.spend_inr ?? 0) / 1e7).toFixed(2)} Cr`,
              `New Sites: ${Number(p.open_sites ?? 0)} (${Number(p.new_units ?? 0)} chargers)`,
              `Added Service: +${Math.round(Number(p.added_kwh_day ?? 0)).toLocaleString()} kWh/d`,
            ],
            x: pt.x,
            y: pt.y,
          });
        },
        () => {
          if (hoveredDistId !== null) {
            map.setFeatureState({ source: "state-districts", id: hoveredDistId }, { hover: false });
            hoveredDistId = null;
          }
        }
      );

      setHoverLayer(
        "india-states-fill",
        (p, pt, featId) => {
          if (map.queryRenderedFeatures(pt, { layers: ["state-districts-fill"] }).length > 0) return;
          const code = String(p.state_code ?? "");
          const idKey = featId ?? code;
          if (hoveredStateId !== null && hoveredStateId !== idKey) {
            map.setFeatureState({ source: "india-states", id: hoveredStateId }, { hover: false });
          }
          if (idKey) {
            hoveredStateId = idKey;
            map.setFeatureState({ source: "india-states", id: idKey }, { hover: true });
          }
          setHoverCard({
            title: String(p.state_name || p.name || code),
            subtitle: "State / UT Overview (Click to drill into districts)",
            lines: [
              `Active EVs: ${Math.round(Number(p.active_evs ?? 0)).toLocaleString()} • Existing Stns: ${Number(p.existing_stations ?? 0).toLocaleString()}`,
              `Demand: ${(Number(p.demand_kwh_day ?? 0) / 1000).toFixed(1)} MWh/day`,
              `Allocated Spend: ₹${((spendMapRef.current.get(code) ?? 0) / 1e7).toFixed(2)} Cr`,
            ],
            x: pt.x,
            y: pt.y,
          });
        },
        () => {
          if (hoveredStateId !== null) {
            map.setFeatureState({ source: "india-states", id: hoveredStateId }, { hover: false });
            hoveredStateId = null;
          }
        }
      );

      // Smooth radar pulse animation for recommended site rings
      let rafId = 0;
      const animatePulse = (ts: number) => {
        const wave = (Math.sin(ts / 340) + 1) / 2;
        if (map.getLayer("candidate-sites-pulse")) {
          map.setPaintProperty("candidate-sites-pulse", "circle-radius", [
            "case",
            ["get", "is_selected"],
            15 + wave * 11,
            10 + wave * 7,
          ]);
          map.setPaintProperty("candidate-sites-pulse", "circle-opacity", 0.45 - wave * 0.32);
        }
        rafId = requestAnimationFrame(animatePulse);
      };
      rafId = requestAnimationFrame(animatePulse);

      map.fitBounds(INDIA_BOUNDS, { padding: 14, duration: 0 });
      setMapReady(true);
      map.once("remove", () => cancelAnimationFrame(rafId));
    });

    mapRef.current = map;
    return () => {
      setMapReady(false);
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // Update 36 States Choropleth
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady || !statesGeojson) return;

    const spendByState = new Map(planStates.map((r) => [r.state_code, r.actual_spend_inr]));
    const maxSpend = Math.max(1, ...planStates.map((r) => r.actual_spend_inr));

    const enriched: GeoJSON.FeatureCollection = {
      type: "FeatureCollection",
      features: statesGeojson.features.map((f) => {
        const props = { ...(f.properties ?? {}) };
        const sc = String(props.state_code ?? props.code ?? "");
        const gap = Number(props.g_cap ?? 0);
        const spend = spendByState.get(sc) ?? 0;

        let color = "#13243a";
        if (colorMetric === "gap") {
          color = gap > 0.85 ? "#f43f5e" : gap > 0.65 ? "#f59e0b" : gap > 0.35 ? "#0ea5e9" : "#10b981";
        } else {
          const t = spend / maxSpend;
          color = t > 0.55 ? "#22c55e" : t > 0.20 ? "#10b981" : t > 0.02 ? "#06b6d4" : "#13243a";
        }
        return { ...f, properties: { ...props, state_code: sc, _fillColor: color } };
      }),
    };

    const src = map.getSource("india-states") as maplibregl.GeoJSONSource | undefined;
    if (src) src.setData(enriched);
    const fillOp = basemapMode === "street" ? (selectedState ? 0.14 : 0.40) : (selectedState ? 0.16 : 0.76);
    map.setPaintProperty("india-states-fill", "fill-opacity", [
      "case",
      ["boolean", ["feature-state", "hover"], false],
      Math.min(0.95, fillOp + 0.18),
      fillOp,
    ]);
    map.setPaintProperty("india-states-line", "line-color", [
      "case",
      ["boolean", ["feature-state", "hover"], false],
      "#facc15",
      ["==", ["get", "state_code"], selectedState ?? ""],
      "#38bdf8",
      basemapMode === "street" ? "#1e293b" : "#94a3b8",
    ]);
    map.setPaintProperty("india-states-line", "line-width", [
      "case",
      ["boolean", ["feature-state", "hover"], false],
      3.0,
      ["==", ["get", "state_code"], selectedState ?? ""],
      2.6,
      1.2,
    ]);
    map.setLayoutProperty("basemap-dark-tiles", "visibility", basemapMode === "dark" ? "visible" : "none");
    map.setLayoutProperty("basemap-dark-ref-tiles", "visibility", basemapMode === "dark" ? "visible" : "none");
    map.setLayoutProperty("basemap-street-tiles", "visibility", basemapMode === "street" ? "visible" : "none");
  }, [mapReady, statesGeojson, planStates, colorMetric, selectedState, basemapMode]);

  // Update District Overlay & Auto-Zoom to State/District
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const distSrc = map.getSource("state-districts") as maplibregl.GeoJSONSource | undefined;
    if (!distSrc) return;

    if (!selectedState || !districtsGeojson) {
      distSrc.setData({ type: "FeatureCollection", features: [] });
      return;
    }
    const maxDistSpend = Math.max(
      1,
      ...districtsGeojson.features.map((f) => Number(f.properties?.spend_inr ?? 0))
    );
    const activeDistName = selectedCity ? selectedCity.split("::").pop()?.trim().toLowerCase() : null;

    const enrichedDist: GeoJSON.FeatureCollection = {
      type: "FeatureCollection",
      features: districtsGeojson.features.map((f) => {
        const sp = Number(f.properties?.spend_inr ?? 0);
        const dName = String(f.properties?.district_name ?? f.properties?.name ?? "").trim().toLowerCase();
        const isSel = activeDistName !== null && dName === activeDistName;
        const t = sp / maxDistSpend;
        const c = isSel ? "#10b981" : t > 0.4 ? "#0d9488" : t > 0.02 ? "#0284c7" : "#1e293b";
        return { ...f, properties: { ...(f.properties ?? {}), _distColor: c } };
      }),
    };
    distSrc.setData(enrichedDist);

    // Smooth camera fitBounds to active District or State
    if (activeDistName && activeDistName !== "rest of state") {
      const target = districtsGeojson.features.find(
        (f) => String(f.properties?.district_name ?? f.properties?.name ?? "").trim().toLowerCase() === activeDistName
      );
      const b = computeGeoJsonBounds(target?.geometry);
      if (b) {
        map.fitBounds(b, { padding: 48, duration: 550, maxZoom: 11.5 });
        return;
      }
    }
    if (statesGeojson) {
      const stFeat = statesGeojson.features.find(
        (f) => String(f.properties?.state_code ?? "") === selectedState
      );
      const b = computeGeoJsonBounds(stFeat?.geometry);
      if (b) map.fitBounds(b, { padding: 36, duration: 550 });
    }
  }, [mapReady, selectedState, selectedCity, districtsGeojson, statesGeojson]);

  // Update ALL Existing Stations & Candidate/Recommended Sites
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;

    const exSrc = map.getSource("existing-chargers") as maplibregl.GeoJSONSource | undefined;
    if (exSrc) {
      exSrc.setData({
        type: "FeatureCollection",
        features: showExisting
          ? existingChargers.map((s) => ({
              type: "Feature",
              geometry: { type: "Point", coordinates: [s.lon, s.lat] },
              properties: {
                station_id: s.station_id ?? "",
                state_code: s.state_code ?? "",
                station_name: s.station_name ?? "",
                operator: s.operator ?? "",
                govt_private: s.govt_private ?? "",
                district_raw: s.district_raw ?? "",
                city_village: s.city_village ?? "",
                charger_summary: s.charger_summary ?? "",
                total_connectors: s.total_connectors ?? 0,
                total_power_kw: s.total_power_kw ?? 0,
                access: s.access ?? "public",
                effective_supply_kwh_day: s.effective_supply_kwh_day ?? 0,
              },
            }))
          : [],
      });
    }

    const nhSrc = map.getSource("india-highways") as maplibregl.GeoJSONSource | undefined;
    if (nhSrc) {
      nhSrc.setData(
        showHighways && highwaysGeojson
          ? highwaysGeojson
          : { type: "FeatureCollection", features: [] }
      );
    }

    const trfSrc = map.getSource("traffic-plazas") as maplibregl.GeoJSONSource | undefined;
    if (trfSrc) {
      trfSrc.setData({
        type: "FeatureCollection",
        features: showHighways
          ? trafficPlazas.map((t) => ({
              type: "Feature",
              geometry: { type: "Point", coordinates: [t.lon, t.lat] },
              properties: {
                plaza_name: t.plaza_name,
                aadt: t.aadt,
                car_jeep_cnt: t.car_jeep_cnt ?? 0,
                bus_truck_cnt: t.bus_truck_cnt ?? 0,
              },
            }))
          : [],
      });
    }

    const candSrc = map.getSource("candidate-sites") as maplibregl.GeoJSONSource | undefined;
    if (candSrc) {
      candSrc.setData({
        type: "FeatureCollection",
        features: citySites.map((p) => ({
          type: "Feature",
          geometry: { type: "Point", coordinates: [p.lon, p.lat] },
          properties: {
            site_id: p.site_id,
            site_name: p.site_name,
            parcel_type: p.parcel_type,
            is_open: p.is_open,
            is_selected: p.site_id === selectedSiteId,
            rank_label: String(p.priority_rank),
            grid_tier: p.grid_tier,
            grid_dist_m: p.grid_dist_m,
            spend_inr: p.spend_inr,
            marginal_sigma_kwh: p.marginal_sigma_kwh,
            mix_label: Object.entries(p.charger_mix)
              .map(([k, v]) => `${v}x${k}`)
              .join(", "),
          },
        })),
      });
    }
  }, [mapReady, existingChargers, showExisting, showHighways, highwaysGeojson, trafficPlazas, citySites, selectedSiteId]);

  const handleReset = () => {
    onResetIndia();
    mapRef.current?.fitBounds(INDIA_BOUNDS, { padding: 14, duration: 550 });
  };

  useEffect(() => {
    const timer = setTimeout(() => {
      mapRef.current?.resize();
    }, 60);
    return () => clearTimeout(timer);
  }, [isExpanded]);

  return (
    <div
      style={{
        position: "relative",
        height: isExpanded ? "calc(100vh - 128px)" : "calc(100vh - 148px)",
        minHeight: isExpanded ? 740 : 660,
        borderRadius: 12,
        overflow: "hidden",
        border: "1px solid rgba(56, 189, 248, 0.32)",
        boxShadow: "0 0 32px rgba(6, 182, 212, 0.09)",
        background: "#060b14",
      }}
    >
      <div ref={containerRef} style={{ width: "100%", height: "100%" }} />

      {hoverCard && (
        <div
          className="map-hover-card"
          style={{
            position: "absolute",
            left: Math.min(hoverCard.x + 14, Math.max(12, (containerRef.current?.clientWidth ?? 640) - 270)),
            top: Math.max(10, hoverCard.y - 20),
            pointerEvents: "none",
            background: "rgba(8, 13, 22, 0.94)",
            backdropFilter: "blur(10px)",
            border: "1px solid rgba(56, 189, 248, 0.78)",
            borderRadius: 10,
            padding: "9px 13px",
            fontSize: 12,
            minWidth: 220,
            boxShadow: "0 0 24px rgba(56, 189, 248, 0.25), 0 12px 28px rgba(0,0,0,0.65)",
            zIndex: 10,
          }}
        >
          <div style={{ fontWeight: 700, color: "#f8fafc", fontSize: 13 }}>{hoverCard.title}</div>
          <div style={{ color: "#38bdf8", fontSize: 11, marginBottom: 4 }}>{hoverCard.subtitle}</div>
          {hoverCard.lines.map((line, i) => (
            <div key={i} style={{ color: "#cbd5e1", marginTop: 2 }}>{line}</div>
          ))}
        </div>
      )}

      <div
        style={{
          position: "absolute",
          bottom: 12,
          left: 12,
          background: "rgba(8, 13, 22, 0.9)",
          backdropFilter: "blur(6px)",
          padding: "8px 12px",
          borderRadius: 10,
          border: "1px solid #26354d",
          fontSize: 11,
        }}
      >
        <div style={{ fontWeight: 700, color: "#e2e8f0" }}>
          {selectedState ? "Districts + Exact Charging Infra View" : colorMetric === "spend" ? "All-India Plan Spend" : "Demand Gap Severity"}
        </div>
        <div style={{ display: "flex", gap: 6, marginTop: 4, alignItems: "center", fontSize: 10, color: "#94a3b8" }}>
          {colorMetric === "spend" ? (
            <>
              <span>₹0</span>
              <span style={{ width: 12, height: 8, background: "#1e293b", borderRadius: 2 }} />
              <span style={{ width: 12, height: 8, background: "#0284c7", borderRadius: 2 }} />
              <span style={{ width: 12, height: 8, background: "#0d9488", borderRadius: 2 }} />
              <span style={{ width: 12, height: 8, background: "#10b981", borderRadius: 2 }} />
              <span>Top Funded</span>
            </>
          ) : (
            <>
              <span>Covered</span>
              <span style={{ width: 12, height: 8, background: "#059669", borderRadius: 2 }} />
              <span style={{ width: 12, height: 8, background: "#0284c7", borderRadius: 2 }} />
              <span style={{ width: 12, height: 8, background: "#f59e0b", borderRadius: 2 }} />
              <span style={{ width: 12, height: 8, background: "#dc2626", borderRadius: 2 }} />
              <span>&gt;85% Gap</span>
            </>
          )}
        </div>
        <div style={{ display: "flex", gap: 10, marginTop: 5, alignItems: "center", color: "#94a3b8", flexWrap: "wrap" }}>
          <span><span style={{ color: "#f59e0b" }}>●</span> Existing Chargers ({existingChargers.length.toLocaleString()})</span>
          <span><span style={{ color: "#10b981" }}>●</span> Recommended Sites</span>
          <span><span style={{ color: "#64748b" }}>●</span> Candidates</span>
          {showHighways && <span><span style={{ color: "#22d3ee" }}>━</span> NH & <span style={{ color: "#a855f7" }}>●</span> FASTag Tolls</span>}
        </div>
      </div>

      <button
        onClick={handleReset}
        style={{
          position: "absolute",
          bottom: 12,
          right: 12,
          background: "rgba(15, 23, 36, 0.94)",
          color: "#f1f5f9",
          border: "1px solid #38bdf8",
          borderRadius: 8,
          padding: "7px 12px",
          fontSize: 11.5,
          fontWeight: 700,
          cursor: "pointer",
        }}
      >
        🇮🇳 Reset All-India View
      </button>
    </div>
  );
}
