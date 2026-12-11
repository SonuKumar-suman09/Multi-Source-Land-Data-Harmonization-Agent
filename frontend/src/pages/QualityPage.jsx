import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, CircleAlert, Info, RefreshCw, ShieldCheck } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { apiRequest } from "../services/api.js";

const DIMENSION_LABELS = [
  ["schema_completeness", "Schema completeness"],
  ["attribute_consistency", "Attribute consistency"],
  ["duplicate_rate", "Duplicate-free rate"],
  ["geometry_validity", "Geometry validity"],
  ["area_consistency", "Area consistency"],
  ["crs_validity", "CRS validity"],
];

export default function QualityPage() {
  const [jobs, setJobs] = useState([]);
  const [jobId, setJobId] = useState("");
  const [report, setReport] = useState(null);
  const [metrics, setMetrics] = useState(null);
  const [filter, setFilter] = useState("all");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const summary = await apiRequest("/api/v1/dashboard/summary");
      setJobs(summary.recent_jobs || []);
      const chosen = jobId || summary.recent_jobs?.[0]?.id || "";
      if (chosen) {
        setJobId(chosen);
        const [rep, met] = await Promise.all([
          apiRequest(`/api/v1/reports/jobs/${chosen}`),
          apiRequest(`/api/v1/quality/jobs/${chosen}/metrics`).catch(() => null),
        ]);
        setReport(rep);
        setMetrics(met);
      } else {
        setReport(null);
        setMetrics(null);
      }
      setError("");
    } catch (problem) {
      setError(problem.message);
    } finally {
      setLoading(false);
    }
  }, [jobId]);

  useEffect(() => { refresh(); }, [refresh]);

  const findings = (report?.findings || []).filter((finding) => filter === "all" || finding.severity === filter);
  const before = metrics?.before_harmonization;
  const after = metrics?.after_harmonization;
  const chartData = (before && after)
    ? DIMENSION_LABELS.map(([key, label]) => ({
        dimension: label,
        Before: before[key],
        After: after[key],
      }))
    : [];

  return (
    <>
      <div className="page-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-dot" /> VALIDATION & QUALITY SCORING</div>
          <h1>Data quality</h1>
          <p>Inspect before/after harmonization quality metrics, documented formulas, and validation findings.</p>
        </div>
        <button className="button button-outline" onClick={refresh}><RefreshCw size={15} /> Refresh</button>
      </div>

      <section className="panel report-panel" style={{ marginBottom: 18 }}>
        <label className="field-label">
          Dataset
          <select className="text-input" value={jobId} onChange={(event) => setJobId(event.target.value)}>
            <option value="">Select a dataset</option>
            {jobs.map((job) => <option key={job.id} value={job.id}>{job.source_name} · {job.status}</option>)}
          </select>
        </label>
      </section>

      {error && <div className="inline-notice notice-error">Could not load quality findings: {error}</div>}
      {loading && !report ? (
        <div className="panel loading-screen loading-compact">Loading validation results…</div>
      ) : !report ? (
        <div className="panel subtle-empty">No datasets have been processed yet.</div>
      ) : (
        <>
          <section className="metric-grid">
            <QualityMetric label="Overall quality (After)" value={after ? `${after.overall_score.toFixed(1)}%` : (report.quality_score == null ? "—" : `${Number(report.quality_score).toFixed(1)}%`)} detail={before ? `Before: ${before.overall_score.toFixed(1)}%` : ""} icon={ShieldCheck} />
            <QualityMetric label="Missing field %" value={metrics?.analytics ? `${metrics.analytics.missing_field_pct}%` : "—"} detail={metrics?.analytics ? `${metrics.analytics.records_harmonized}/${metrics.analytics.records_ingested} records` : ""} icon={CircleAlert} />
            <QualityMetric label="Conflicts / Invalid geom" value={`${metrics?.analytics?.conflict_count ?? report.conflict_records} / ${metrics?.analytics?.invalid_geometry_count ?? report.invalid_records}`} detail={`${metrics?.analytics?.duplicate_candidate_count ?? report.duplicate_pairs} duplicate pairs`} icon={AlertTriangle} />
            <QualityMetric label="Processing duration" value={metrics?.analytics?.processing_duration_ms != null ? `${Math.round(metrics.analytics.processing_duration_ms)} ms` : "—"} detail="Deterministic audit score" icon={CheckCircle2} />
          </section>

          {chartData.length > 0 && (
            <div className="knowledge-grid" style={{ marginTop: 18 }}>
              <section className="panel report-panel" style={{ height: 340 }}>
                <div className="report-panel-heading">
                  <div><span className="panel-kicker">BEFORE VS. AFTER HARMONIZATION</span><h2>Quality dimensions (%)</h2></div>
                </div>
                <ResponsiveContainer width="100%" height={240}>
                  <BarChart data={chartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e6ebe8" />
                    <XAxis dataKey="dimension" tick={{ fontSize: 10 }} />
                    <YAxis domain={[0, 100]} />
                    <Tooltip />
                    <Legend />
                    <Bar dataKey="Before" fill="#c58d36" radius={[4, 4, 0, 0]} />
                    <Bar dataKey="After" fill="#236f5d" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </section>

              <section className="panel report-panel">
                <div className="report-panel-heading">
                  <div><span className="panel-kicker">TRANSPARENT FORMULAS</span><h2>Score breakdown</h2></div>
                </div>
                <div style={{ display: "grid", gap: 8, fontSize: 12 }}>
                  {DIMENSION_LABELS.map(([key, label]) => (
                    <div key={key} style={{ padding: "8px 10px", border: "1px solid #e6ebe8", borderRadius: 6 }}>
                      <div style={{ display: "flex", justifyContent: "space-between" }}>
                        <b>{label}</b>
                        <span>{before?.[key]?.toFixed(1)}% → <b>{after?.[key]?.toFixed(1)}%</b></span>
                      </div>
                      <small className="muted">{metrics?.formulas?.[key]}</small>
                    </div>
                  ))}
                </div>
              </section>
            </div>
          )}

          <section className="panel findings-panel" style={{ marginTop: 18 }}>
            <div className="report-panel-heading">
              <div><span className="panel-kicker">SOURCE-BASED REVIEW</span><h2>Validation findings</h2></div>
              <select className="text-input" style={{ width: 170 }} value={filter} onChange={(event) => setFilter(event.target.value)}>
                <option value="all">All severities</option>
                <option value="critical">Critical errors</option>
                <option value="warning">Warnings</option>
                <option value="info">Information</option>
              </select>
            </div>
            {findings.length ? (
              <div className="table-scroll">
                <table className="data-table">
                  <thead><tr><th>SEVERITY</th><th>RULE</th><th>RECORD</th><th>FINDING</th><th>SUGGESTED ACTION</th></tr></thead>
                  <tbody>
                    {findings.map((item, index) => (
                      <tr key={`${item.code}-${item.record_id}-${index}`}>
                        <td><span className={`severity-chip severity-${item.severity}`}>{item.severity}</span></td>
                        <td>{item.code}</td>
                        <td>{item.record_id ? item.record_id.slice(0, 8) : "—"}</td>
                        <td>{item.message}</td>
                        <td>{item.suggested_action || "Review original source"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <div className="subtle-empty">No findings match this filter.</div>}
            <div className="dashboard-note" style={{ margin: 16 }}>
              <Info size={15} /> {metrics?.analytics?.score_disclaimer || "Quality metrics measure deterministic completeness, consistency, and validation compliance. They do not represent a probability of legal correctness or ownership."}
            </div>
          </section>
        </>
      )}
    </>
  );
}

function QualityMetric({ label, value, detail, icon: Icon }) {
  return (
    <article className="metric-card">
      <span className="metric-icon metric-green"><Icon size={16} /></span>
      <small className="metric-label">{label}</small>
      <b className="metric-value" style={{ fontSize: 22 }}>{value}</b>
      {detail && <div className="metric-detail">{detail}</div>}
    </article>
  );
}
