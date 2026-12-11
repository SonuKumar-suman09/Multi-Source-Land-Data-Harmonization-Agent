import { useEffect, useMemo, useState } from "react";
import { GeoJSON, MapContainer, TileLayer, useMap } from "react-leaflet";
import L from "leaflet";
import { ArrowDownToLine, GitCompare, Layers, LocateFixed, LoaderCircle, MapPinned, Search, ShieldCheck, TriangleAlert, X } from "lucide-react";
import { apiRequest } from "../services/api.js";

const DEFAULT_CENTER = [28.6139, 77.209];
const STATUS_COLORS = {
  valid: "#29735f",
  needs_review: "#c58d36",
  conflict: "#c15f4d",
  invalid: "#854955",
};

export default function MapPage() {
  const [collection, setCollection] = useState({ type: "FeatureCollection", features: [], count: 0 });
  const [overlaps, setOverlaps] = useState({ type: "FeatureCollection", features: [], count: 0 });
  const [status, setStatus] = useState("");
  const [sourceFilter, setSourceFilter] = useState("");
  const [search, setSearch] = useState("");
  const [showParcels, setShowParcels] = useState(true);
  const [showOverlaps, setShowOverlaps] = useState(true);
  const [compareParcel, setCompareParcel] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reloadTick, setReloadTick] = useState(0);
  const [selected, setSelected] = useState(null);
  const [map, setMap] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      setLoading(true);
      const params = new URLSearchParams({ limit: "2000" });
      if (status) params.set("status", status);
      if (sourceFilter) params.set("source_file", sourceFilter);
      if (search.trim()) params.set("search", search.trim());
      try {
        const [next, overlapData] = await Promise.all([
          apiRequest(`/api/v1/map/parcels?${params.toString()}`, { signal: controller.signal }),
          apiRequest("/api/v1/map/overlaps", { signal: controller.signal }).catch(() => ({ type: "FeatureCollection", features: [], count: 0 })),
        ]);
        setCollection(next);
        setOverlaps(overlapData);
        setSelected(null);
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
  }, [status, sourceFilter, search, reloadTick]);

  const counts = useMemo(() => collection.features.reduce((result, feature) => {
    const key = feature.properties.status;
    result[key] = (result[key] || 0) + 1;
    return result;
  }, {}), [collection]);

  const sources = useMemo(() => {
    const set = new Set();
    collection.features.forEach((f) => {
      if (f.properties.source_file) set.add(f.properties.source_file);
    });
    return Array.from(set).sort();
  }, [collection]);

  const chooseFeature = (feature) => {
    setSelected(feature);
    if (!map) return;
    const bounds = L.geoJSON(feature).getBounds();
    if (bounds.isValid()) map.flyToBounds(bounds.pad(0.5), { maxZoom: 17, duration: 0.55 });
  };

  return (
    <>
      <div className="page-heading map-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-dot" /> GEOSPATIAL RECORDS · SYNTHETIC PARCEL BOUNDARIES</div>
          <h1>Parcel map</h1>
          <p>Explore multi-source parcel layers, overlap highlights, geometry validity, and side-by-side comparison.</p>
        </div>
        <div className="map-total"><MapPinned size={16} /><b>{collection.count.toLocaleString()}</b><span>mapped · {overlaps.count} overlaps</span></div>
      </div>

      {error && <div className="inline-notice notice-error" role="alert"><TriangleAlert size={15} />{error}<button className="notice-action" onClick={() => setReloadTick((value) => value + 1)}>Retry</button></div>}

      <section className="panel map-workspace">
        <div className="map-toolbar">
          <label className="map-search">
            <Search size={15} />
            <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Find a plot or landholder" aria-label="Find a plot or landholder" />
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
            Source layer
            <select value={sourceFilter} onChange={(event) => setSourceFilter(event.target.value)}>
              <option value="">All sources</option>
              {sources.map((src) => <option key={src} value={src}>{src}</option>)}
            </select>
          </label>
          <div style={{ display: "flex", alignItems: "center", gap: 10, fontSize: 12 }}>
            <Layers size={14} />
            <label style={{ display: "flex", alignItems: "center", gap: 4, cursor: "pointer" }}>
              <input type="checkbox" checked={showParcels} onChange={(e) => setShowParcels(e.target.checked)} /> Parcels
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: 4, cursor: "pointer" }}>
              <input type="checkbox" checked={showOverlaps} onChange={(e) => setShowOverlaps(e.target.checked)} /> Overlaps ({overlaps.count})
            </label>
          </div>
          <span className="map-result-count">{loading ? <LoaderCircle size={13} className="spin" /> : null}{collection.count.toLocaleString()} features</span>
        </div>

        <div className="map-view-layout">
          <div className="leaflet-frame" aria-label="Map of harmonized land parcels">
            <MapContainer center={DEFAULT_CENTER} zoom={12} scrollWheelZoom className="leaflet-map">
              <TileLayer
                attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
                url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                maxZoom={19}
              />
              <MapController features={collection.features} onReady={setMap} />
              {showParcels && collection.features.length > 0 && (
                <GeoJSON
                  key={`${status}-${sourceFilter}-${search}-${collection.features.map((feature) => feature.id).join(",")}`}
                  data={collection}
                  style={(feature) => parcelStyle(feature.properties.status, feature.properties.has_overlap)}
                  pointToLayer={(feature, latlng) => L.circleMarker(latlng, { ...parcelStyle(feature.properties.status, false), radius: 7, weight: 2 })}
                  onEachFeature={(feature, layer) => layer.on("click", () => setSelected(feature))}
                />
              )}
              {showOverlaps && overlaps.features.length > 0 && (
                <GeoJSON
                  key={`overlaps-${overlaps.features.map((f) => f.id).join(",")}`}
                  data={overlaps}
                  style={() => ({ color: "#d9480f", fillColor: "#ff6b35", weight: 2.5, dashArray: "5,4", fillOpacity: 0.45 })}
                />
              )}
            </MapContainer>
            {loading && <div className="map-loading"><LoaderCircle size={17} className="spin" /> Updating parcels</div>}
            {!loading && !error && collection.count === 0 && (
              <div className="map-empty">
                <span><MapPinned size={20} /></span>
                <b>No mapped records found</b>
                <small>Upload or generate a synthetic dataset with valid geometry to see parcels here.</small>
              </div>
            )}
            <div className="map-attribution-note"><LocateFixed size={13} /> EPSG:4326 · Synthetic boundaries for demonstration only</div>
          </div>

          <aside className="map-record-panel">
            <div className="map-record-heading"><div><span className="panel-kicker">VISIBLE FEATURES</span><h2>Parcel records</h2></div><span>{collection.count}</span></div>
            {collection.count > 0 ? (
              <div className="map-record-list">
                {collection.features.map((feature) => {
                  const item = feature.properties;
                  return (
                    <button key={feature.id} className={`parcel-row ${selected?.id === feature.id ? "parcel-row-selected" : ""}`} onClick={() => chooseFeature(feature)}>
                      <span className="parcel-status-mark" style={{ backgroundColor: STATUS_COLORS[item.status] || "#74847c" }} />
                      <span className="parcel-row-copy">
                        <b>{item.plot_id || "Unidentified plot"}</b>
                        <small>{item.owner_name || "Owner not recorded"}</small>
                        <small>{item.area_acres == null ? "Area not recorded" : `${Number(item.area_acres).toFixed(2)} acres`}{item.source_file ? ` · ${item.source_file}` : ""}</small>
                      </span>
                      <span className={`parcel-status-label parcel-${item.status.replaceAll("_", "-")}`}>{item.status.replaceAll("_", " ")}</span>
                    </button>
                  );
                })}
              </div>
            ) : <div className="map-list-empty">No features match these filters.</div>}

            <div className="map-legend">
              <span className="panel-kicker">LEGEND</span>
              <div>
                {Object.entries({ valid: "Valid", needs_review: "Needs review", conflict: "Conflict", invalid: "Invalid" }).map(([key, label]) => (
                  <span key={key}><i style={{ backgroundColor: STATUS_COLORS[key] }} />{label}<b>{counts[key] || 0}</b></span>
                ))}
                <span><i style={{ backgroundColor: "#ff6b35" }} />Overlap zone<b>{overlaps.count}</b></span>
              </div>
            </div>

            {selected && (
              <div className="selected-parcel">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <div className="panel-kicker">SELECTED PARCEL</div>
                  <button className="button button-quiet" style={{ minHeight: 26, padding: "0 8px", fontSize: 10 }} onClick={() => setCompareParcel(selected)}>
                    <GitCompare size={12} /> Pin to compare
                  </button>
                </div>
                <b>{selected.properties.plot_id || "Unidentified plot"}</b>
                <span>{selected.properties.owner_name || "Owner not recorded"}</span>
                <div><span>Source</span><b>{selected.properties.source_file || "—"}</b></div>
                <div><span>Land use</span><b>{selected.properties.land_use || "—"}</b></div>
                <div><span>Geometry</span><b style={{ display: "inline-flex", alignItems: "center", gap: 4 }}><ShieldCheck size={12} /> {selected.properties.geometry_valid ? "Valid EPSG:4326" : "Invalid"}</b></div>
                <div><span>Quality score</span><b>{selected.properties.quality_score == null ? "—" : `${Number(selected.properties.quality_score).toFixed(1)}%`}</b></div>
              </div>
            )}

            {compareParcel && selected && compareParcel.id !== selected.id && (
              <div className="selected-parcel" style={{ marginTop: 10, borderColor: "#236f5d" }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <div className="panel-kicker">COMPARING WITH PINNED</div>
                  <button className="icon-button" onClick={() => setCompareParcel(null)}><X size={13} /></button>
                </div>
                <div style={{ fontSize: 11, display: "grid", gap: 4 }}>
                  <div><span>Plot ID</span><b>{compareParcel.properties.plot_id} vs {selected.properties.plot_id}</b></div>
                  <div><span>Owner</span><b>{compareParcel.properties.owner_name || "—"} vs {selected.properties.owner_name || "—"}</b></div>
                  <div><span>Area (ac)</span><b>{compareParcel.properties.area_acres ?? "—"} vs {selected.properties.area_acres ?? "—"}</b></div>
                  <div><span>Land use</span><b>{compareParcel.properties.land_use || "—"} vs {selected.properties.land_use || "—"}</b></div>
                </div>
              </div>
            )}
          </aside>
        </div>
      </section>
      <div className="dashboard-note"><ArrowDownToLine size={14} /> Synthetic parcel boundaries are displayed in EPSG:4326. Overlapping polygons are highlighted in orange.</div>
    </>
  );
}

function MapController({ features, onReady }) {
  const leafletMap = useMap();
  useEffect(() => onReady(leafletMap), [leafletMap, onReady]);
  useEffect(() => {
    const bounds = L.geoJSON({ type: "FeatureCollection", features }).getBounds();
    if (bounds.isValid()) leafletMap.fitBounds(bounds.pad(0.12), { maxZoom: 15, animate: false });
  }, [features, leafletMap]);
  return null;
}

function parcelStyle(status, hasOverlap) {
  const color = STATUS_COLORS[status] || "#74847c";
  return {
    color: hasOverlap ? "#c15f4d" : color,
    fillColor: color,
    weight: status === "conflict" || hasOverlap ? 2.5 : 2,
    dashArray: status === "conflict" ? "4,3" : undefined,
    opacity: 0.9,
    fillOpacity: 0.22,
  };
}
