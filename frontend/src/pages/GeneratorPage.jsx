import { useState } from "react";
import {
  AlertTriangle, CheckCircle2, Database, Download, FileSpreadsheet,
  LoaderCircle, Play, Sparkles, Wand2,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import { API_ROOT, apiRequest, getToken } from "../services/api.js";

const DEPARTMENTS = [
  { id: "revenue", label: "Revenue Department", desc: "Khasra numbers, recorded holders, acres" },
  { id: "survey", label: "Survey Department", desc: "Survey IDs, proprietors, hectares" },
  { id: "planning", label: "Planning Department", desc: "Parcel IDs, landholders, sq. meters" },
  { id: "legacy", label: "Legacy Land Records", desc: "Plot numbers, owners, sq. feet" },
];

const ISSUE_OPTIONS = [
  { id: "duplicate_parcel_ids", label: "Duplicate parcel IDs" },
  { id: "missing_fields", label: "Missing fields" },
  { id: "different_area_units", label: "Different area units" },
  { id: "inconsistent_columns", label: "Inconsistent column names" },
  { id: "invalid_geometries", label: "Invalid geometries" },
  { id: "crs_mismatches", label: "CRS mismatches" },
  { id: "area_inconsistencies", label: "Area inconsistencies" },
  { id: "conflicting_land_use", label: "Conflicting land-use categories" },
  { id: "overlapping_polygons", label: "Overlapping polygons" },
];

export default function GeneratorPage() {
  const [department, setDepartment] = useState("revenue");
  const [recordCount, setRecordCount] = useState(25);
  const [exportFormat, setExportFormat] = useState("geojson");
  const [errorPct, setErrorPct] = useState(25);
  const [complexity, setComplexity] = useState("standard");
  const [seed, setSeed] = useState(42);
  const [selectedIssues, setSelectedIssues] = useState([
    "duplicate_parcel_ids", "missing_fields", "area_inconsistencies", "conflicting_land_use", "overlapping_polygons",
  ]);
  const [batchDepts, setBatchDepts] = useState(["revenue", "survey", "planning"]);
  const [sourceName, setSourceName] = useState("Synthetic Multi-Dept Demo");
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const navigate = useNavigate();

  const toggleIssue = (id) => {
    setSelectedIssues((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]));
  };

  const toggleBatchDept = (id) => {
    setBatchDepts((cur) => (cur.includes(id) ? (cur.length > 1 ? cur.filter((x) => x !== id) : cur) : [...cur, id]));
  };

  const payload = {
    department,
    record_count: Number(recordCount),
    export_format: exportFormat,
    error_percentage: Number(errorPct),
    complexity,
    issues: selectedIssues,
    seed: Number(seed) || 42,
  };

  const runPreview = async () => {
    setBusy("preview"); setError(""); setSuccess("");
    try {
      const data = await apiRequest("/api/v1/generator/preview", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      setPreview(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  };

  const downloadDataset = async () => {
    setBusy("download"); setError(""); setSuccess("");
    try {
      const headers = new Headers({ "Content-Type": "application/json" });
      const token = getToken();
      if (token) headers.set("Authorization", `Bearer ${token}`);
      const res = await fetch(`${API_ROOT}/api/v1/generator/download`, {
        method: "POST",
        headers,
        body: JSON.stringify(payload),
      });
      if (!res.ok) throw new Error(`Download failed (${res.status})`);
      const blob = await res.blob();
      const ext = exportFormat === "excel" ? "xlsx" : exportFormat === "shapefile" ? "zip" : exportFormat;
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `synthetic_${department}_parcels.${ext}`;
      document.body.append(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setSuccess(`Downloaded synthetic ${department} dataset (${exportFormat.toUpperCase()}).`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  };

  const generateAndIngest = async () => {
    setBusy("ingest"); setError(""); setSuccess("");
    try {
      const result = await apiRequest("/api/v1/generator/ingest", {
        method: "POST",
        body: JSON.stringify({
          departments: batchDepts,
          record_count: Number(recordCount),
          export_format: exportFormat,
          error_percentage: Number(errorPct),
          complexity,
          issues: selectedIssues,
          seed: Number(seed) || 42,
          source_name: sourceName.trim() || "Synthetic Multi-Department Batch",
        }),
      });
      // Auto-accept deterministic mappings & run workflow if possible, or direct user
      setSuccess(`Generated & ingested ${result.total_records} synthetic records across ${result.files.length} department files (Job ${result.job_id.slice(0, 8)}).`);
      // Run schema auto-accept & workflow right away for seamless demo
      const schema = await apiRequest(`/api/v1/harmonization/jobs/${result.job_id}/schema`);
      const decisions = [];
      schema.files.forEach((f) => f.columns.forEach((c) => {
        decisions.push({
          uploaded_file_id: f.uploaded_file_id,
          source_column: c.source_column,
          canonical_field: c.canonical_field || c.suggested_field || null,
        });
      }));
      await apiRequest(`/api/v1/harmonization/jobs/${result.job_id}/mapping-decisions`, {
        method: "PUT",
        body: JSON.stringify({ decisions }),
      });
      await apiRequest(`/api/v1/workflows/jobs/${result.job_id}/run`, { method: "POST" });
      navigate("/reconciliation");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  };

  return (
    <>
      <div className="page-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-dot" /> SYNTHETIC TEST DATA</div>
          <h1>Synthetic dataset generator</h1>
          <p>Generate fictional multi-department land datasets with configurable data-quality issues.</p>
        </div>
        <div className="report-downloads">
          <button className="button button-outline" onClick={runPreview} disabled={Boolean(busy)}>
            {busy === "preview" ? <LoaderCircle size={15} className="spin" /> : <Sparkles size={15} />}
            Preview dataset
          </button>
          <button className="button button-outline" onClick={downloadDataset} disabled={Boolean(busy)}>
            {busy === "download" ? <LoaderCircle size={15} className="spin" /> : <Download size={15} />}
            Download {exportFormat.toUpperCase()}
          </button>
        </div>
      </div>

      <div className="inline-notice notice-warning" style={{ marginBottom: 16 }}>
        <AlertTriangle size={15} />
        <span>All generated records are 100% fictional synthetic data for testing and demonstration. They do not represent official government land records.</span>
      </div>

      {error && <div className="inline-notice notice-error" style={{ marginBottom: 16 }}><AlertTriangle size={15} />{error}</div>}
      {success && <div className="inline-notice notice-success" style={{ marginBottom: 16 }}><CheckCircle2 size={15} />{success}</div>}

      <div className="knowledge-grid">
        <section className="panel report-panel">
          <div className="report-panel-heading">
            <div><span className="panel-kicker">SINGLE-FILE CONFIGURATION</span><h2>Dataset parameters</h2></div>
            <Wand2 size={16} />
          </div>
          <div style={{ display: "grid", gap: 12 }}>
            <label className="field-label">
              Department schema
              <select className="text-input" value={department} onChange={(e) => setDepartment(e.target.value)}>
                {DEPARTMENTS.map((d) => <option key={d.id} value={d.id}>{d.label} — {d.desc}</option>)}
              </select>
            </label>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
              <label className="field-label">
                Record count (1–2000)
                <input className="text-input" type="number" min={1} max={2000} value={recordCount} onChange={(e) => setRecordCount(e.target.value)} />
              </label>
              <label className="field-label">
                Export format
                <select className="text-input" value={exportFormat} onChange={(e) => setExportFormat(e.target.value)}>
                  <option value="geojson">GeoJSON (.geojson)</option>
                  <option value="csv">CSV (.csv)</option>
                  <option value="excel">Excel (.xlsx)</option>
                  <option value="json">JSON (.json)</option>
                  <option value="shapefile">Shapefile (.zip)</option>
                </select>
              </label>
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 12 }}>
              <label className="field-label">
                Error % ({errorPct}%)
                <input type="range" min={0} max={100} value={errorPct} onChange={(e) => setErrorPct(e.target.value)} />
              </label>
              <label className="field-label">
                Complexity
                <select className="text-input" value={complexity} onChange={(e) => setComplexity(e.target.value)}>
                  <option value="simple">Simple</option>
                  <option value="standard">Standard</option>
                  <option value="complex">Complex</option>
                </select>
              </label>
              <label className="field-label">
                Random seed
                <input className="text-input" type="number" min={0} value={seed} onChange={(e) => setSeed(e.target.value)} />
              </label>
            </div>
            <div>
              <span className="panel-kicker" style={{ display: "block", marginBottom: 8 }}>DATA QUALITY PROBLEMS TO INJECT</span>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6 }}>
                {ISSUE_OPTIONS.map((item) => (
                  <label key={item.id} style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12, cursor: "pointer" }}>
                    <input type="checkbox" checked={selectedIssues.includes(item.id)} onChange={() => toggleIssue(item.id)} />
                    {item.label}
                  </label>
                ))}
              </div>
            </div>
          </div>
        </section>

        <section className="panel report-panel">
          <div className="report-panel-heading">
            <div><span className="panel-kicker">ONE-CLICK PIPELINE</span><h2>Generate & harmonize multi-department batch</h2></div>
            <Database size={16} />
          </div>
          <p className="muted" style={{ fontSize: 12, marginTop: 0 }}>
            Generate overlapping synthetic datasets from multiple departments, ingest them into your workspace, and run the full harmonization, matching, and QA workflow automatically.
          </p>
          <div style={{ display: "grid", gap: 12 }}>
            <label className="field-label">
              Batch source name
              <input className="text-input" value={sourceName} onChange={(e) => setSourceName(e.target.value)} maxLength={200} />
            </label>
            <div>
              <span className="panel-kicker" style={{ display: "block", marginBottom: 8 }}>DEPARTMENTS TO INCLUDE</span>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                {DEPARTMENTS.map((d) => (
                  <label key={d.id} style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12, padding: 8, border: "1px solid #e6ebe8", borderRadius: 8, cursor: "pointer" }}>
                    <input type="checkbox" checked={batchDepts.includes(d.id)} onChange={() => toggleBatchDept(d.id)} />
                    <span><b>{d.label}</b></span>
                  </label>
                ))}
              </div>
            </div>
            <button className="button button-primary" onClick={generateAndIngest} disabled={Boolean(busy)} style={{ marginTop: 8 }}>
              {busy === "ingest" ? <LoaderCircle size={16} className="spin" /> : <Play size={16} />}
              {busy === "ingest" ? "Generating, harmonizing & matching…" : "Generate, ingest & run harmonization"}
            </button>
          </div>
        </section>
      </div>

      {preview && (
        <section className="panel findings-panel" style={{ marginTop: 18 }}>
          <div className="report-panel-heading">
            <div>
              <span className="panel-kicker">PREVIEW · {preview.filename}</span>
              <h2>{preview.record_count} generated records ({(preview.size_bytes / 1024).toFixed(1)} KB)</h2>
            </div>
            <span style={{ fontSize: 12, color: "#5e6e67" }}>
              Injected issues: {Object.entries(preview.injected_issues).map(([k, v]) => `${k.replaceAll("_", " ")} (${v})`).join(", ") || "None"}
            </span>
          </div>
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  {Object.keys(preview.preview_rows[0] || {}).filter((k) => k !== "synthetic_notice").map((col) => (
                    <th key={col}>{col}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {preview.preview_rows.map((row, idx) => (
                  <tr key={idx}>
                    {Object.entries(row).filter(([k]) => k !== "synthetic_notice").map(([k, val]) => (
                      <td key={k}>{val === "" || val == null ? <span className="muted">—</span> : String(val)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  );
}
