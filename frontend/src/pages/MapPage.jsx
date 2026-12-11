import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { GeoJSON, MapContainer, TileLayer, useMap } from "react-leaflet";
import L from "leaflet";
import {
  AlertTriangle, ArrowDownToLine, Check, CheckCircle2, Compass, Expand, FileWarning,
  GitCompare, Layers, LocateFixed, LoaderCircle, MapPinned, Maximize2, Minimize2,
  RotateCcw, Search, Send, ShieldAlert, TriangleAlert, X, XCircle,
} from "lucide-react";
import { apiRequest } from "../services/api.js";

const BEGUSARAI_CITY = [25.4182, 86.1272];
const BEGUSARAI_DISTRICT = [25.48, 86.15];
const DEFAULT_ZOOM = 12;

const STATUS_COLORS = {
  valid: "#29735f",
  needs_review: "#c58d36",
  conflict: "#c15f4d",
  invalid: "#854955",
};

const DEPT_STYLES = {
  revenue: { label: "Revenue", color: "#0f766e", dashArray: undefined },
  survey: { label: "Survey", color: "#4338ca", dashArray: "6,3" },
  planning: { label: "Planning", color: "#b45309", dashArray: "2,4" },
  legacy: { label: "Legacy", color: "#7e22ce", dashArray: "8,4,2,4" },
  other: { label: "Other", color: "#52606d", dashArray: undefined },
};

export default function MapPage() {
  const [collection, setCollection] = useState({ type: "FeatureCollection", features: [], count: 0 });
  const [overlaps, setOverlaps] = useState({ type: "FeatureCollection", features: [], count: 0 });
  const [status, setStatus] = useState("");
  const [search, setSearch] = useState("");
  const [colorMode, setColorMode] = useState("department"); // "department" | "status"
  const [displayMode, setDisplayMode] = useState("combined"); // "geographic" | "synthetic" | "combined"
  const [fillOpacity, setFillOpacity] = useState(0.15);
  const [visibleDepts, setVisibleDepts] = useState({
    revenue: true, survey: true, planning: true, legacy: true, other: true,
  });
  const [showOverlaps, setShowOverlaps] = useState(true);
  const [tileError, setTileError] = useState(false);
  const [coords, setCoords] = useState({ lat: BEGUSARAI_CITY[0], lng: BEGUSARAI_CITY[1] });
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [selected, setSelected] = useState(null);
  const [intel, setIntel] = useState(null);
  const [intelLoading, setIntelLoading] = useState(false);
  const [sidebarTab, setSidebarTab] = useState("intelligence"); // "intelligence" | "compare" | "conflicts"
  const [comparePartner, setComparePartner] = useState(null);
  const [decisionNotes, setDecisionNotes] = useState("");
  const [decisionBusy, setDecisionBusy] = useState("");
  const [decisionMsg, setDecisionMsg] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reloadTick, setReloadTick] = useState(0);
  const [map, setMap] = useState(null);
  const workspaceRef = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      setLoading(true);
      const params = new URLSearchParams({ limit: "2000" });
      if (status) params.set("status", status);
      if (search.trim()) params.set("search", search.trim());
      try {
        const [next, overlapData] = await Promise.all([
          apiRequest(`/api/v1/map/parcels?${params.toString()}`, { signal: controller.signal }),
          apiRequest("/api/v1/map/overlaps", { signal: controller.signal }).catch(() => ({ type: "FeatureCollection", features: [], count: 0 })),
        ]);
        setCollection(next);
        setOverlaps(overlapData);
        setError("");
      } catch (requestError) {
        if (requestError.name !== "AbortError") setError(requestError.message);
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }, 220);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [status, search, reloadTick]);

  const loadIntelligence = useCallback(async (recordId) => {
    if (!recordId) { setIntel(null); return; }
    setIntelLoading(true);
    try {
      const data = await apiRequest(`/api/v1/map/parcels/${recordId}/intelligence`);
      setIntel(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setIntelLoading(false);
    }
  }, []);

  const chooseFeature = (feature) => {
    setSelected(feature);
    setDecisionMsg("");
    loadIntelligence(feature.id);
    if (!map) return;
    const bounds = L.geoJSON(feature).getBounds();
    if (bounds.isValid()) map.flyToBounds(bounds.pad(0.5), { maxZoom: 17, duration: 0.55 });
  };

  const visibleFeatures = useMemo(
    () => (displayMode === "geographic" ? [] : collection.features.filter((f) => visibleDepts[f.properties.department || "other"] !== false)),
    [collection, visibleDepts, displayMode]
  );

  const visibleCollection = useMemo(
    () => ({ type: "FeatureCollection", features: visibleFeatures }),
    [visibleFeatures]
  );

  const deptCounts = useMemo(() => collection.features.reduce((acc, f) => {
    const d = f.properties.department || "other";
    acc[d] = (acc[d] || 0) + 1;
    return acc;
  }, {}), [collection]);

  const statusCounts = useMemo(() => visibleFeatures.reduce((acc, f) => {
    const s = f.properties.status;
    acc[s] = (acc[s] || 0) + 1;
    return acc;
  }, {}), [visibleFeatures]);

  const toggleDept = (dept) => {
    setVisibleDepts((cur) => ({ ...cur, [dept]: !cur[dept] }));
  };

  const flyToPreset = (preset) => {
    if (!map) return;
    if (preset === "city") map.flyTo(BEGUSARAI_CITY, 13, { duration: 0.6 });
    else if (preset === "district") map.flyTo(BEGUSARAI_DISTRICT, 10, { duration: 0.6 });
    else if (preset === "reset") map.flyTo(BEGUSARAI_CITY, DEFAULT_ZOOM, { duration: 0.6 });
    else if (preset === "demo") {
      const begusaraiFeatures = (visibleFeatures.length ? visibleFeatures : collection.features).filter((f) => {
        const b = L.geoJSON(f).getBounds();
        if (!b.isValid()) return false;
        const c = b.getCenter();
        return c.lat >= 25.0 && c.lat <= 25.8 && c.lng >= 85.7 && c.lng <= 86.6;
      });
      const bounds = L.geoJSON({ type: "FeatureCollection", features: begusaraiFeatures }).getBounds();
      if (bounds.isValid()) map.flyToBounds(bounds.pad(0.15), { maxZoom: 16, duration: 0.6 });
      else map.flyTo([25.4182, 86.1272], 15, { duration: 0.6 });
    } else if (preset === "fitAll") {
      const bounds = L.geoJSON({ type: "FeatureCollection", features: visibleFeatures.length ? visibleFeatures : collection.features }).getBounds();
      if (bounds.isValid()) map.flyToBounds(bounds.pad(0.15), { maxZoom: 16, duration: 0.6 });
    }
  };

  const toggleFullscreen = async () => {
    if (!workspaceRef.current) return;
    if (!document.fullscreenElement) {
      await workspaceRef.current.requestFullscreen?.().catch(() => {});
      setIsFullscreen(true);
    } else {
      await document.exitFullscreen?.().catch(() => {});
      setIsFullscreen(false);
    }
  };

  const submitConflictDecision = async (candidateId, decision) => {
    setDecisionBusy(decision);
    setDecisionMsg("");
    setError("");
    try {
      await apiRequest(`/api/v1/reconciliation/candidates/${candidateId}/decision`, {
        method: "POST",
        body: JSON.stringify({ decision, notes: decisionNotes.trim() || null }),
      });
      setDecisionMsg(`Saved decision: ${decision.replaceAll("_", " ")} (recorded in audit log).`);
      setDecisionNotes("");
      if (selected) await loadIntelligence(selected.id);
      setReloadTick((v) => v + 1);
    } catch (err) {
      setError(err.message);
    } finally {
      setDecisionBusy("");
    }
  };

  const conflictCandidates = useMemo(
    () => (intel?.matching_candidates || []).filter((c) => c.match_classification === "conflict_match" || c.conflict_reasons?.length > 0),
    [intel]
  );

  const activeCompare = comparePartner
    ? {
        source: "Pinned map parcel",
        plot_id: comparePartner.properties.plot_id,
        normalized_plot_id: comparePartner.properties.normalized_plot_id,
        owner_name: comparePartner.properties.owner_name,
        area_acres: comparePartner.properties.area_acres,
        land_use: comparePartner.properties.land_use,
        source_file: comparePartner.properties.source_file,
        confidence_score: null,
        signals: null,
        field_differences: {},
      }
    : intel?.matching_candidates?.[0]
    ? {
        source: "Top matching candidate",
        ...intel.matching_candidates[0].partner,
        confidence_score: intel.matching_candidates[0].confidence_score,
        signals: intel.matching_candidates[0].signals,
        field_differences: intel.matching_candidates[0].field_differences,
      }
    : null;

  const showOsmTiles = (displayMode === "geographic" || displayMode === "combined") && !tileError;

  return (
    <>
      <div className="page-heading map-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-dot" /> BEGUSARAI, BIHAR, INDIA · SYNTHETIC DEMO PARCELS — NOT OFFICIAL GOVERNMENT LAND RECORDS</div>
          <h1>Parcel map & intelligence</h1>
          <p>Default view centered on Begusarai (25.4182°N, 86.1272°E). Inspect multi-source layers, PostGIS overlaps, and lineage.</p>
        </div>
        <div className="map-total">
          <MapPinned size={16} />
          <b>{visibleFeatures.length.toLocaleString()}</b>
          <span>visible · {overlaps.count} PostGIS overlaps</span>
        </div>
      </div>

      {error && (
        <div className="inline-notice notice-error" role="alert" style={{ marginBottom: 12 }}>
          <TriangleAlert size={15} />{error}
          <button className="notice-action" onClick={() => setReloadTick((value) => value + 1)}>Retry</button>
        </div>
      )}

      {tileError && displayMode !== "synthetic" && (
        <div className="inline-notice notice-warning" style={{ marginBottom: 12 }}>
          <AlertTriangle size={15} /> External OpenStreetMap tiles are unavailable; displaying neutral synthetic coordinate grid fallback.
        </div>
      )}

      <section ref={workspaceRef} className="panel map-workspace" style={isFullscreen ? { height: "100vh", overflow: "auto", background: "#fff" } : undefined}>
        {/* Navigation Presets & Display Modes */}
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 8, padding: "8px 13px", borderBottom: "1px solid #e9eeeb", background: "#f8faf9", fontSize: 11 }}>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
            <Compass size={14} style={{ color: "#236f5d" }} />
            <button className="button button-quiet" style={{ minHeight: 28, padding: "0 9px", fontSize: 10 }} onClick={() => flyToPreset("city")}>Begusarai City</button>
            <button className="button button-quiet" style={{ minHeight: 28, padding: "0 9px", fontSize: 10 }} onClick={() => flyToPreset("district")}>Begusarai District</button>
            <button className="button button-quiet" style={{ minHeight: 28, padding: "0 9px", fontSize: 10 }} onClick={() => flyToPreset("demo")}>Demo Parcel Area</button>
            <button className="button button-quiet" style={{ minHeight: 28, padding: "0 9px", fontSize: 10 }} onClick={() => flyToPreset("reset")}><RotateCcw size={11} /> Reset View</button>
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
            <label className="map-filter">
              Display mode
              <select value={displayMode} onChange={(e) => setDisplayMode(e.target.value)}>
                <option value="combined">Combined Geographic + Synthetic</option>
                <option value="geographic">Geographic Reference Map</option>
                <option value="synthetic">Synthetic Parcel Map</option>
              </select>
            </label>
            <button className="button button-outline" style={{ minHeight: 30, padding: "0 10px", fontSize: 10 }} onClick={() => flyToPreset("fitAll")} title="Fit all stored parcels">
              <Expand size={12} /> Fit All
            </button>
            {selected && (
              <button className="button button-outline" style={{ minHeight: 30, padding: "0 10px", fontSize: 10 }} onClick={() => chooseFeature(selected)} title="Zoom to selected parcel">
                <LocateFixed size={12} /> Zoom Selected
              </button>
            )}
            <button className="button button-quiet" style={{ minHeight: 30, padding: "0 9px", fontSize: 10 }} onClick={toggleFullscreen} title="Toggle fullscreen">
              {isFullscreen ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
            </button>
          </div>
        </div>

        <div className="map-toolbar" style={{ flexWrap: "wrap" }}>
          <label className="map-search">
            <Search size={15} />
            <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Find a plot ID or owner reference" aria-label="Find a plot ID or owner reference" />
            {search && <button aria-label="Clear search" onClick={() => setSearch("")}><X size={14} /></button>}
          </label>
          <label className="map-filter">
            Status
            <select value={status} onChange={(event) => setStatus(event.target.value)}>
              <option value="">All statuses</option>
              <option value="valid">Valid</option>
              <option value="needs_review">Needs review</option>
              <option value="conflict">Conflict</option>
              <option value="invalid">Invalid</option>
            </select>
          </label>
          <label className="map-filter">
            Style by
            <select value={colorMode} onChange={(e) => setColorMode(e.target.value)}>
              <option value="department">Source department</option>
              <option value="status">Validation status</option>
            </select>
          </label>
          <label className="map-filter" style={{ minWidth: 130 }}>
            Opacity ({Math.round(fillOpacity * 100)}%)
            <input type="range" min="0.05" max="0.65" step="0.05" value={fillOpacity} onChange={(e) => setFillOpacity(Number(e.target.value))} style={{ width: 70 }} />
          </label>
          <span className="map-result-count">{loading ? <LoaderCircle size={13} className="spin" /> : null}{visibleFeatures.length} features</span>
        </div>

        {/* Multi-Source Layer Toggles */}
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 10, padding: "8px 13px", borderBottom: "1px solid #e9eeeb", background: "#fbfdfb", fontSize: 11 }}>
          <span style={{ display: "inline-flex", alignItems: "center", gap: 5, fontWeight: 650, color: "#4b5d53" }}>
            <Layers size={13} /> Layers:
          </span>
          {Object.entries(DEPT_STYLES).map(([key, cfg]) => (
            <label key={key} style={{ display: "inline-flex", alignItems: "center", gap: 5, cursor: "pointer", padding: "3px 8px", borderRadius: 6, border: "1px solid #e2e9e4", background: visibleDepts[key] ? "#fff" : "#f4f6f5" }}>
              <input type="checkbox" checked={visibleDepts[key]} onChange={() => toggleDept(key)} disabled={displayMode === "geographic"} />
              <span style={{ width: 9, height: 9, borderRadius: 2, backgroundColor: cfg.color, display: "inline-block" }} />
              <span>{cfg.label} ({deptCounts[key] || 0})</span>
            </label>
          ))}
          <label style={{ display: "inline-flex", alignItems: "center", gap: 5, cursor: "pointer", padding: "3px 8px", borderRadius: 6, border: "1px solid #f5c2a8", background: showOverlaps ? "#fff5f0" : "#f4f6f5" }}>
            <input type="checkbox" checked={showOverlaps} onChange={(e) => setShowOverlaps(e.target.checked)} disabled={displayMode === "geographic"} />
            <span style={{ width: 9, height: 9, borderRadius: 2, backgroundColor: "#ff6b35", display: "inline-block" }} />
            <span>PostGIS Overlaps ({overlaps.count})</span>
          </label>
        </div>

        <div className="map-view-layout">
          <div className="leaflet-frame" aria-label="Map of Begusarai and synthetic land parcels">
            <MapContainer center={BEGUSARAI_CITY} zoom={DEFAULT_ZOOM} scrollWheelZoom className={`leaflet-map ${!showOsmTiles ? "neutral-map-grid" : ""}`}>
              {showOsmTiles && (
                <TileLayer
                  attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
                  url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                  maxZoom={19}
                  eventHandlers={{ tileerror: () => setTileError(true) }}
                />
              )}
              <MapController features={visibleFeatures} onReady={setMap} onMouseMove={setCoords} />
              {displayMode !== "geographic" && visibleFeatures.length > 0 && (
                <GeoJSON
                  key={`${colorMode}-${fillOpacity}-${status}-${search}-${Object.values(visibleDepts).join(",")}-${visibleFeatures.map((f) => f.id).join(",")}`}
                  data={visibleCollection}
                  style={(feature) => parcelStyle(feature.properties, colorMode, selected?.id === feature.id, fillOpacity)}
                  pointToLayer={(feature, latlng) => L.circleMarker(latlng, { ...parcelStyle(feature.properties, colorMode, selected?.id === feature.id, fillOpacity), radius: 7 })}
                  onEachFeature={(feature, layer) => {
                    layer.on("click", () => chooseFeature(feature));
                    layer.bindTooltip(
                      `${feature.properties.plot_id || "Plot"} (${DEPT_STYLES[feature.properties.department]?.label || "Source"}) · Synthetic`,
                      { sticky: true }
                    );
                  }}
                />
              )}
              {displayMode !== "geographic" && showOverlaps && overlaps.features.length > 0 && (
                <GeoJSON
                  key={`overlaps-${overlaps.features.map((f) => f.id).join(",")}`}
                  data={overlaps}
                  style={() => ({ color: "#c92a2a", fillColor: "#ff6b35", weight: 2.5, dashArray: "5,4", fillOpacity: Math.min(0.7, fillOpacity + 0.25) })}
                  onEachFeature={(feature, layer) => {
                    const p = feature.properties;
                    layer.bindPopup(
                      `<div style="font-size:12px"><b>Actual PostGIS Overlap</b><br/>` +
                      `Parcels: <b>${p.first_plot || "?"}</b> ↔ <b>${p.second_plot || "?"}</b><br/>` +
                      `Overlap area: <b>${p.overlap_sqm} m²</b><br/>` +
                      `Overlap %: <b>${p.overlap_pct_a ?? "—"}%</b> / <b>${p.overlap_pct_b ?? "—"}%</b><br/>` +
                      `Centroid distance: <b>${p.centroid_distance_m ?? "—"} m</b></div>`
                    );
                  }}
                />
              )}
            </MapContainer>

            {loading && <div className="map-loading"><LoaderCircle size={17} className="spin" /> Updating parcels</div>}
            {!loading && !error && displayMode !== "geographic" && visibleFeatures.length === 0 && (
              <div className="map-empty">
                <span><MapPinned size={20} /></span>
                <b>Begusarai, Bihar — No mapped synthetic parcels</b>
                <small>Open Dataset Generator to create synthetic Begusarai demo parcels, or switch to Geographic Reference Map.</small>
              </div>
            )}
            <div className="map-attribution-note" style={{ right: 11, left: "auto", bottom: 28 }}>
              <LocateFixed size={12} /> {coords.lat.toFixed(5)}°N, {coords.lng.toFixed(5)}°E · EPSG:4326
            </div>
            <div className="map-attribution-note">
              <b>SYNTHETIC DEMO PARCELS — NOT OFFICIAL GOVERNMENT LAND RECORDS</b>
            </div>
          </div>

          <aside className="map-record-panel">
            <div className="map-record-heading">
              <div><span className="panel-kicker">PARCEL INTELLIGENCE 360</span><h2>{selected ? (selected.properties.plot_id || "Selected parcel") : "Visible parcels"}</h2></div>
              <span>{visibleFeatures.length}</span>
            </div>

            {selected && (
              <div style={{ display: "flex", borderBottom: "1px solid #edf1ee", background: "#f8faf9" }}>
                {[
                  ["intelligence", "Intelligence"],
                  ["compare", "Compare"],
                  ["conflicts", `Conflicts (${conflictCandidates.length})`],
                ].map(([tabId, label]) => (
                  <button
                    key={tabId}
                    onClick={() => setSidebarTab(tabId)}
                    style={{
                      flex: 1, padding: "8px 4px", border: 0, fontSize: 10, fontWeight: 650,
                      borderBottom: sidebarTab === tabId ? "2px solid #236f5d" : "2px solid transparent",
                      color: sidebarTab === tabId ? "#236f5d" : "#68776f",
                      background: "transparent",
                    }}
                  >
                    {label}
                  </button>
                ))}
              </div>
            )}

            <div style={{ flex: 1, overflowY: "auto", maxHeight: 560 }}>
              {!selected ? (
                visibleFeatures.length > 0 ? (
                  <div className="map-record-list" style={{ maxHeight: "none" }}>
                    {visibleFeatures.map((feature) => {
                      const item = feature.properties;
                      const dotColor = colorMode === "department"
                        ? (DEPT_STYLES[item.department]?.color || "#52606d")
                        : (STATUS_COLORS[item.status] || "#74847c");
                      return (
                        <button key={feature.id} className="parcel-row" onClick={() => chooseFeature(feature)}>
                          <span className="parcel-status-mark" style={{ backgroundColor: dotColor }} />
                          <span className="parcel-row-copy">
                            <b>{item.plot_id || "Unidentified plot"}</b>
                            <small>{item.owner_name || "Owner not recorded"}</small>
                            <small>{DEPT_STYLES[item.department]?.label || "Source"} · {item.area_acres != null ? `${Number(item.area_acres).toFixed(2)} ac` : "No area"}</small>
                          </span>
                          <span className={`parcel-status-label parcel-${item.status.replaceAll("_", "-")}`}>{item.status.replaceAll("_", " ")}</span>
                        </button>
                      );
                    })}
                  </div>
                ) : <div className="map-list-empty">{displayMode === "geographic" ? "Geographic Reference Map active (parcel layers hidden)." : "No features match these filters."}</div>
              ) : intelLoading ? (
                <div style={{ padding: 24, textAlign: "center", fontSize: 12, color: "#68776f" }}>
                  <LoaderCircle size={18} className="spin" /> Loading parcel intelligence…
                </div>
              ) : (
                <div style={{ padding: 12, display: "grid", gap: 10, fontSize: 11 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <button className="button button-quiet" style={{ minHeight: 26, padding: "0 8px", fontSize: 10 }} onClick={() => { setSelected(null); setIntel(null); }}>
                      ← Back to list
                    </button>
                    <button className="button button-outline" style={{ minHeight: 26, padding: "0 8px", fontSize: 10 }} onClick={() => { setComparePartner(selected); setSidebarTab("compare"); }}>
                      <GitCompare size={12} /> Pin to compare
                    </button>
                  </div>

                  {sidebarTab === "intelligence" && intel && (
                    <>
                      <div className="inline-notice notice-warning" style={{ fontSize: 10, padding: "6px 8px" }}>
                        <AlertTriangle size={12} /> {intel.synthetic_notice}
                      </div>
                      <div style={{ display: "grid", gap: 5, background: "#fbfdfb", padding: 10, border: "1px solid #e6ebe8", borderRadius: 8 }}>
                        <InfoRow label="Original Parcel ID" value={intel.record.plot_id || "—"} />
                        <InfoRow label="Original Source ID" value={intel.record.original_source_id || "—"} />
                        <InfoRow label="Normalized Parcel ID" value={intel.record.normalized_plot_id || "—"} />
                        <InfoRow label="Source Department" value={DEPT_STYLES[intel.record.department]?.label || "Other"} />
                        <InfoRow label="Source Dataset" value={`${intel.record.source_file || "—"} (Row #${intel.record.row_number ?? "—"})`} />
                        <InfoRow label="Owner Reference" value={intel.record.owner_name || "Not recorded"} />
                        <InfoRow label="Original Area" value={intel.record.original_area_value != null ? `${intel.record.original_area_value} ${intel.record.original_area_unit || ""}` : "—"} />
                        <InfoRow label="Normalized Area" value={intel.record.area_acres != null ? `${intel.record.area_acres} acres` : "Not available"} />
                        <InfoRow label="Land-Use Category" value={intel.record.land_use || "—"} />
                        <InfoRow label="Geometry Validity" value={intel.record.geometry_valid ? "Valid" : "Invalid"} />
                        <InfoRow label="CRS Info" value={`${intel.record.source_crs || "EPSG:4326"} → EPSG:4326`} />
                        <InfoRow label="Geom-Derived Area" value={intel.record.geometry_area_acres != null ? `${intel.record.geometry_area_acres} acres` : "—"} />
                        <InfoRow label="Match Confidence" value={intel.matching_confidence != null ? `${(intel.matching_confidence * 100).toFixed(1)}%` : "Unmatched"} />
                        <InfoRow label="Area Difference" value={intel.area_discrepancy_pct != null ? `${intel.area_discrepancy_pct}%` : "—"} />
                      </div>

                      {intel.matching_candidates.length > 0 && (
                        <div>
                          <span className="panel-kicker">MATCHING CANDIDATES ({intel.matching_candidates.length})</span>
                          <div style={{ display: "grid", gap: 5, marginTop: 6 }}>
                            {intel.matching_candidates.map((c) => (
                              <div key={c.candidate_id} style={{ padding: 7, border: "1px solid #e6ebe8", borderRadius: 6, background: "#fff" }}>
                                <div style={{ display: "flex", justifyContent: "space-between" }}>
                                  <b>{c.partner?.plot_id || "Partner"} ({DEPT_STYLES[c.partner?.department]?.label || "Source"})</b>
                                  <span>{(c.confidence_score * 100).toFixed(1)}%</span>
                                </div>
                                <small className="muted">{c.match_classification.replaceAll("_", " ")} · {c.review_status}</small>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      <div>
                        <span className="panel-kicker">VALIDATION ISSUES ({intel.validation_errors.length})</span>
                        {intel.validation_errors.length ? (
                          <div style={{ display: "grid", gap: 4, marginTop: 6 }}>
                            {intel.validation_errors.map((v) => (
                              <div key={v.id} style={{ padding: 6, borderRadius: 6, background: "#fcf0ed", color: "#8c3b2f" }}>
                                <FileWarning size={12} style={{ display: "inline", marginRight: 4 }} />
                                <b>{v.code}:</b> {v.message}
                              </div>
                            ))}
                          </div>
                        ) : <div className="muted" style={{ marginTop: 4 }}>No validation issues on this parcel.</div>}
                      </div>

                      <div>
                        <span className="panel-kicker">TRANSFORMATION HISTORY</span>
                        <div style={{ display: "grid", gap: 4, marginTop: 6 }}>
                          {intel.transformation_history.map((step, i) => (
                            <div key={i} style={{ padding: 6, borderRadius: 6, background: "#f4f6f5", fontSize: 10 }}>
                              <b>{step.operation}</b>
                              <div className="muted">{Object.entries(step).filter(([k]) => k !== "operation").map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ")}</div>
                            </div>
                          ))}
                        </div>
                      </div>

                      <div>
                        <span className="panel-kicker">AUDIT HISTORY ({intel.audit_events?.length || 0})</span>
                        <div style={{ display: "grid", gap: 4, marginTop: 6 }}>
                          {(intel.audit_events || []).slice(0, 8).map((ev) => (
                            <div key={ev.id} style={{ padding: 6, borderRadius: 6, background: "#f9fbfa", border: "1px solid #edf1ee", fontSize: 10 }}>
                              <b>{ev.action}</b> · <span className="muted">{ev.actor_email}</span>
                            </div>
                          ))}
                        </div>
                      </div>
                    </>
                  )}

                  {sidebarTab === "compare" && intel && (
                    activeCompare ? (
                      <div style={{ display: "grid", gap: 8 }}>
                        <div style={{ fontSize: 10, color: "#5e6e67" }}>
                          Comparing selected parcel with <b>{activeCompare.source}</b>
                          {activeCompare.confidence_score != null ? ` (${(activeCompare.confidence_score * 100).toFixed(1)}% match)` : ""}
                        </div>
                        <table className="data-table" style={{ fontSize: 10 }}>
                          <thead><tr><th>FIELD</th><th>SELECTED</th><th>CANDIDATE</th></tr></thead>
                          <tbody>
                            <CompareRow label="Plot ID" a={intel.record.plot_id} b={activeCompare.plot_id} diff={intel.record.normalized_plot_id !== activeCompare.normalized_plot_id} />
                            <CompareRow label="Owner" a={intel.record.owner_name} b={activeCompare.owner_name} diff={Boolean(activeCompare.field_differences?.owner_name?.conflict)} />
                            <CompareRow label="Area (ac)" a={intel.record.area_acres} b={activeCompare.area_acres} diff={Boolean(activeCompare.field_differences?.area_acres?.conflict)} />
                            <CompareRow label="Land Use" a={intel.record.land_use} b={activeCompare.land_use} diff={Boolean(activeCompare.field_differences?.land_use?.conflict)} />
                            <CompareRow label="Source" a={intel.record.source_file} b={activeCompare.source_file} diff={false} />
                          </tbody>
                        </table>
                        {activeCompare.signals && (
                          <div style={{ padding: 8, background: "#f4f6f5", borderRadius: 6, fontSize: 10 }}>
                            <b>Geometry & Match Evidence:</b><br />
                            IoU: {activeCompare.signals.geometric_iou ?? "—"} · Centroid dist: {activeCompare.signals.centroid_distance_m ?? "—"} m · Owner sim: {activeCompare.signals.owner_similarity != null ? `${(activeCompare.signals.owner_similarity * 100).toFixed(0)}%` : "—"}
                          </div>
                        )}
                        <div style={{ padding: 8, background: "#fbfdfb", border: "1px solid #e6ebe8", borderRadius: 6, fontSize: 10 }}>
                          <b>Original vs Harmonized Geometry:</b><br />
                          Original: {intel.record.original_geometry?.type || "None"} ({intel.record.source_crs || "EPSG:4326"})<br />
                          Harmonized: {intel.record.harmonized_geometry?.type || "None"} (EPSG:4326)<br />
                          Geom area: {intel.record.geometry_area_acres ?? "—"} acres
                        </div>
                      </div>
                    ) : <div className="muted">No matching candidate or pinned parcel to compare. Click "Pin to compare" on another parcel.</div>
                  )}

                  {sidebarTab === "conflicts" && intel && (
                    <div style={{ display: "grid", gap: 10 }}>
                      <div className="inline-notice notice-warning" style={{ fontSize: 10, padding: "6px 8px" }}>
                        <ShieldAlert size={13} /> Human review only. Decisions are audited and never establish legal ownership.
                      </div>
                      {decisionMsg && <div className="inline-notice notice-success" style={{ fontSize: 10 }}><CheckCircle2 size={13} />{decisionMsg}</div>}
                      {conflictCandidates.length === 0 ? (
                        <div className="muted">No spatial or attribute conflicts on this parcel.</div>
                      ) : conflictCandidates.map((c) => (
                        <div key={c.candidate_id} style={{ padding: 9, border: "1px solid #f0d0c9", borderRadius: 8, background: "#fffaf9", display: "grid", gap: 6 }}>
                          <div style={{ display: "flex", justifyContent: "space-between" }}>
                            <b>Vs. {c.partner?.plot_id || "Record"} ({c.partner?.source_file || "Source"})</b>
                            <span className="severity-chip severity-critical">{c.review_status}</span>
                          </div>
                          <div style={{ fontSize: 10, color: "#8c3b2f" }}>
                            {(c.conflict_reasons || []).join(" · ") || "Attribute/spatial conflict detected"}
                          </div>
                          <input className="text-input" style={{ fontSize: 10, padding: "5px 8px" }} value={decisionNotes} onChange={(e) => setDecisionNotes(e.target.value)} placeholder="Audit note..." />
                          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                            <button className="button button-primary" style={{ minHeight: 28, padding: "0 8px", fontSize: 10 }} disabled={Boolean(decisionBusy)} onClick={() => submitConflictDecision(c.candidate_id, "approved")}>
                              <Check size={12} /> Accept
                            </button>
                            <button className="button button-outline" style={{ minHeight: 28, padding: "0 8px", fontSize: 10 }} disabled={Boolean(decisionBusy)} onClick={() => submitConflictDecision(c.candidate_id, "correction_requested")}>
                              <Send size={12} /> Send for Review
                            </button>
                            <button className="button button-quiet" style={{ minHeight: 28, padding: "0 8px", fontSize: 10 }} disabled={Boolean(decisionBusy)} onClick={() => submitConflictDecision(c.candidate_id, "rejected")}>
                              <XCircle size={12} /> Reject
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>

            <div className="map-legend">
              <span className="panel-kicker">STATUS COUNTS</span>
              <div>
                {Object.entries({ valid: "Valid", needs_review: "Needs review", conflict: "Conflict", invalid: "Invalid" }).map(([key, label]) => (
                  <span key={key}><i style={{ backgroundColor: STATUS_COLORS[key] }} />{label}<b>{statusCounts[key] || 0}</b></span>
                ))}
              </div>
            </div>
          </aside>
        </div>
      </section>
      <div className="dashboard-note">
        <ArrowDownToLine size={14} /> Begusarai, Bihar (25.4182°N, 86.1272°E) · PostGIS excludes boundary-only touches and zero-area intersections from overlap counts.
      </div>
    </>
  );
}

function InfoRow({ label, value }) {
  return (
    <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
      <span style={{ color: "#73837a" }}>{label}</span>
      <b style={{ color: "#2d3f36", textAlign: "right" }}>{value}</b>
    </div>
  );
}

function CompareRow({ label, a, b, diff }) {
  return (
    <tr style={diff ? { background: "#fff5f2" } : undefined}>
      <td><b>{label}</b></td>
      <td>{a ?? "—"}</td>
      <td>{b ?? "—"}</td>
    </tr>
  );
}

function MapController({ features, onReady, onMouseMove }) {
  const leafletMap = useMap();
  const didAutoFitRef = useRef(false);

  useEffect(() => {
    onReady(leafletMap);
    const scale = L.control.scale({ imperial: false, position: "bottomleft" }).addTo(leafletMap);
    const handler = (e) => onMouseMove({ lat: e.latlng.lat, lng: e.latlng.lng });
    leafletMap.on("mousemove", handler);
    return () => {
      leafletMap.off("mousemove", handler);
      scale.remove();
    };
  }, [leafletMap, onReady, onMouseMove]);

  useEffect(() => {
    if (didAutoFitRef.current || !features.length) return;
    // Only auto-fit to features that belong to the Begusarai demo region; never override Begusarai with stale external coords
    const begusaraiFeatures = features.filter((f) => {
      const b = L.geoJSON(f).getBounds();
      if (!b.isValid()) return false;
      const c = b.getCenter();
      return c.lat >= 25.0 && c.lat <= 25.8 && c.lng >= 85.7 && c.lng <= 86.6;
    });
    if (!begusaraiFeatures.length) return;
    const bounds = L.geoJSON({ type: "FeatureCollection", features: begusaraiFeatures }).getBounds();
    if (bounds.isValid()) {
      didAutoFitRef.current = true;
      leafletMap.fitBounds(bounds.pad(0.15), { maxZoom: 15, animate: false });
    }
  }, [features, leafletMap]);
  return null;
}

function parcelStyle(props, colorMode, isSelected, fillOpacity) {
  const baseColor = colorMode === "department"
    ? (DEPT_STYLES[props.department]?.color || "#52606d")
    : (STATUS_COLORS[props.status] || "#74847c");
  const isConflict = props.status === "conflict";
  const deptDash = colorMode === "department" ? DEPT_STYLES[props.department]?.dashArray : undefined;
  return {
    color: isSelected ? "#111827" : (isConflict || props.has_overlap ? "#c92a2a" : baseColor),
    fillColor: baseColor,
    weight: isSelected ? 3.5 : (isConflict || props.has_overlap ? 2.5 : 1.75),
    dashArray: isConflict ? "5,4" : deptDash,
    opacity: 0.95,
    fillOpacity: isSelected ? Math.min(0.55, fillOpacity + 0.18) : fillOpacity,
  };
}
