import { useEffect, useState } from "react";
import { AlertTriangle, LoaderCircle, Play, SlidersHorizontal } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { apiRequest } from "../services/api.js";

export default function SimulatorPage() {
  const [jobs, setJobs] = useState([]);
  const [selectedJobs, setSelectedJobs] = useState([]);
  const [matchThreshold, setMatchThreshold] = useState(0.65);
  const [duplicateThreshold, setDuplicateThreshold] = useState(0.85);
  const [areaTolerancePct, setAreaTolerancePct] = useState(15);
  const [minIou, setMinIou] = useState(0.0);
  const [maxCentroidDist, setMaxCentroidDist] = useState(500);
  const [idWeight, setIdWeight] = useState(0.35);
  const [iouWeight, setIouWeight] = useState(0.25);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    apiRequest("/api/v1/dashboard/summary")
      .then((summary) => {
        const recent = summary.recent_jobs || [];
        setJobs(recent);
        if (recent.length) setSelectedJobs([recent[0].id]);
      })
      .catch((err) => setError(err.message));
  }, []);

  const toggleJob = (id) => {
    setSelectedJobs((cur) => (cur.includes(id) ? (cur.length > 1 ? cur.filter((x) => x !== id) : cur) : [...cur, id]));
  };

  const runSimulation = async () => {
    if (!selectedJobs.length) return;
    setBusy(true); setError("");
    try {
      const res = await apiRequest("/api/v1/simulator/run", {
        method: "POST",
        body: JSON.stringify({
          job_ids: selectedJobs,
          match_threshold: Number(matchThreshold),
          duplicate_threshold: Number(duplicateThreshold),
          area_tolerance_pct: Number(areaTolerancePct),
          min_iou_for_match: Number(minIou),
          max_centroid_distance_m: Number(maxCentroidDist),
          id_weight: Number(idWeight),
          iou_weight: Number(iouWeight),
        }),
      });
      setResult(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const chartData = result ? [
    { metric: "Matched", Baseline: result.baseline.matched_records, Simulated: result.simulated.matched_records },
    { metric: "Unmatched", Baseline: result.baseline.unmatched_records, Simulated: result.simulated.unmatched_records },
    { metric: "Duplicates", Baseline: result.baseline.duplicate_candidates, Simulated: result.simulated.duplicate_candidates },
    { metric: "Conflicts", Baseline: result.baseline.unresolved_conflicts, Simulated: result.simulated.unresolved_conflicts },
  ] : [];

  return (
    <>
      <div className="page-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-dot" /> WHAT-IF SCENARIO SIMULATOR</div>
          <h1>Threshold & scenario simulator</h1>
          <p>Test matching thresholds and tolerances against stored datasets without modifying persisted records.</p>
        </div>
        <button className="button button-primary" onClick={runSimulation} disabled={busy || !selectedJobs.length}>
          {busy ? <LoaderCircle size={15} className="spin" /> : <Play size={15} />}
          Run simulation
        </button>
      </div>

      {error && <div className="inline-notice notice-error" style={{ marginBottom: 16 }}><AlertTriangle size={15} />{error}</div>}

      <div className="knowledge-grid">
        <section className="panel report-panel">
          <div className="report-panel-heading">
            <div><span className="panel-kicker">PARAMETERS</span><h2>Matching thresholds</h2></div>
            <SlidersHorizontal size={16} />
          </div>
          <div style={{ display: "grid", gap: 14 }}>
            <label className="field-label">
              Match confidence threshold ({Number(matchThreshold).toFixed(2)})
              <input type="range" min="0.20" max="0.95" step="0.05" value={matchThreshold} onChange={(e) => setMatchThreshold(e.target.value)} />
            </label>
            <label className="field-label">
              Duplicate / exact threshold ({Number(duplicateThreshold).toFixed(2)})
              <input type="range" min="0.50" max="0.99" step="0.05" value={duplicateThreshold} onChange={(e) => setDuplicateThreshold(e.target.value)} />
            </label>
            <label className="field-label">
              Area discrepancy tolerance ({areaTolerancePct}%)
              <input type="range" min="1" max="50" step="1" value={areaTolerancePct} onChange={(e) => setAreaTolerancePct(e.target.value)} />
            </label>
            <label className="field-label">
              Geometry overlap IoU threshold ({Number(minIou).toFixed(2)})
              <input type="range" min="0.00" max="0.90" step="0.05" value={minIou} onChange={(e) => setMinIou(e.target.value)} />
            </label>
            <label className="field-label">
              Max centroid distance scale ({maxCentroidDist} m)
              <input type="range" min="50" max="2000" step="50" value={maxCentroidDist} onChange={(e) => setMaxCentroidDist(e.target.value)} />
            </label>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
              <label className="field-label">
                ID weight ({Number(idWeight).toFixed(2)})
                <input type="range" min="0.05" max="0.80" step="0.05" value={idWeight} onChange={(e) => setIdWeight(e.target.value)} />
              </label>
              <label className="field-label">
                Geometric IoU weight ({Number(iouWeight).toFixed(2)})
                <input type="range" min="0.05" max="0.80" step="0.05" value={iouWeight} onChange={(e) => setIouWeight(e.target.value)} />
              </label>
            </div>
          </div>
        </section>

        <section className="panel report-panel">
          <div className="report-panel-heading">
            <div><span className="panel-kicker">DATASETS</span><h2>Select jobs to compare</h2></div>
          </div>
          {jobs.length === 0 ? (
            <div className="subtle-empty">No harmonized datasets available yet.</div>
          ) : (
            <div style={{ display: "grid", gap: 8 }}>
              {jobs.map((job) => (
                <label key={job.id} style={{ display: "flex", alignItems: "center", gap: 10, padding: 10, border: "1px solid #e6ebe8", borderRadius: 8, fontSize: 12, cursor: "pointer" }}>
                  <input type="checkbox" checked={selectedJobs.includes(job.id)} onChange={() => toggleJob(job.id)} />
                  <span><b>{job.source_name}</b> · {job.total_records} records · {job.status}</span>
                </label>
              ))}
            </div>
          )}
        </section>
      </div>

      {result && (
        <>
          <section className="metric-grid" style={{ marginTop: 18 }}>
            <article className="metric-card"><small className="metric-label">Matched records</small><b className="metric-value">{result.simulated.matched_records}</b><div className="metric-detail">Baseline: {result.baseline.matched_records} (Δ {result.deltas.matched_records >= 0 ? "+" : ""}{result.deltas.matched_records})</div></article>
            <article className="metric-card"><small className="metric-label">Unmatched records</small><b className="metric-value">{result.simulated.unmatched_records}</b><div className="metric-detail">Baseline: {result.baseline.unmatched_records} (Δ {result.deltas.unmatched_records >= 0 ? "+" : ""}{result.deltas.unmatched_records})</div></article>
            <article className="metric-card"><small className="metric-label">Unresolved conflicts</small><b className="metric-value">{result.simulated.unresolved_conflicts}</b><div className="metric-detail">Baseline: {result.baseline.unresolved_conflicts} (Δ {result.deltas.unresolved_conflicts >= 0 ? "+" : ""}{result.deltas.unresolved_conflicts})</div></article>
            <article className="metric-card"><small className="metric-label">Quality score</small><b className="metric-value">{result.simulated.quality_score}%</b><div className="metric-detail">Baseline: {result.baseline.quality_score}% (Δ {result.deltas.quality_score >= 0 ? "+" : ""}{result.deltas.quality_score}%)</div></article>
          </section>

          <section className="panel report-panel" style={{ marginTop: 18, height: 320 }}>
            <div className="report-panel-heading"><div><span className="panel-kicker">COMPARISON</span><h2>Baseline vs. Simulated counts</h2></div><span>Invalid geometries: {result.simulated.invalid_geometries}</span></div>
            <ResponsiveContainer width="100%" height={230}>
              <BarChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e6ebe8" />
                <XAxis dataKey="metric" />
                <YAxis allowDecimals={false} />
                <Tooltip />
                <Legend />
                <Bar dataKey="Baseline" fill="#8ea79b" radius={[4, 4, 0, 0]} />
                <Bar dataKey="Simulated" fill="#236f5d" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </section>
        </>
      )}
    </>
  );
}
