import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle, Check, CheckCircle2, FileSearch, GitCompare, History,
  LoaderCircle, Search, ShieldAlert, Sparkles, X, XCircle,
} from "lucide-react";
import { apiRequest } from "../services/api.js";

export default function ReconciliationPage() {
  const [jobs, setJobs] = useState([]);
  const [jobId, setJobId] = useState("");
  const [data, setData] = useState(null);
  const [classification, setClassification] = useState("all");
  const [reviewStatus, setReviewStatus] = useState("all");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState(null);
  const [notes, setNotes] = useState("");
  const [useLlm, setUseLlm] = useState(false);
  const [busy, setBusy] = useState("");
  const [provenance, setProvenance] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    apiRequest("/api/v1/dashboard/summary")
      .then((summary) => {
        const recent = summary.recent_jobs || [];
        setJobs(recent);
        if (recent.length) setJobId(recent[0].id);
        else setLoading(false);
      })
      .catch((err) => { setError(err.message); setLoading(false); });
  }, []);

  const loadReconciliation = useCallback(async () => {
    if (!jobId) return;
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams();
      if (classification !== "all") params.set("classification", classification);
      if (reviewStatus !== "all") params.set("review_status", reviewStatus);
      if (search.trim()) params.set("search", search.trim());
      const res = await apiRequest(`/api/v1/reconciliation/jobs/${jobId}?${params.toString()}`);
      setData(res);
      setSelected((cur) => res.candidates.find((c) => c.id === cur?.id) || res.candidates[0] || null);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [jobId, classification, reviewStatus, search]);

  useEffect(() => { loadReconciliation(); }, [loadReconciliation]);

  const submitDecision = async (decision) => {
    if (!selected) return;
    setBusy(decision); setError(""); setNotice("");
    try {
      await apiRequest(`/api/v1/reconciliation/candidates/${selected.id}/decision`, {
        method: "POST",
        body: JSON.stringify({ decision, notes: notes.trim() || null }),
      });
      setNotice(`Candidate marked as ${decision}.`);
      setNotes("");
      await loadReconciliation();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  };

  const generateExplanation = async () => {
    if (!selected) return;
    setBusy("explain"); setError("");
    try {
      const explanation = await apiRequest(`/api/v1/reconciliation/candidates/${selected.id}/explain`, {
        method: "POST",
        body: JSON.stringify({ use_llm: useLlm }),
      });
      setSelected((cur) => (cur ? { ...cur, ai_explanation: explanation } : cur));
      setData((cur) => cur ? {
        ...cur,
        candidates: cur.candidates.map((c) => c.id === selected.id ? { ...c, ai_explanation: explanation } : c),
      } : cur);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  };

  const openProvenance = async (recordId) => {
    try {
      const prov = await apiRequest(`/api/v1/reconciliation/records/${recordId}/provenance`);
      setProvenance(prov);
    } catch (err) {
      setError(err.message);
    }
  };

  const summary = data?.summary;

  return (
    <>
      <div className="page-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-dot" /> PARCEL RECONCILIATION</div>
          <h1>Reconciliation & conflict resolution</h1>
          <p>Compare multi-source records, inspect deterministic match signals, and approve or reject candidates.</p>
        </div>
        <select className="text-input" style={{ width: 280 }} value={jobId} onChange={(e) => setJobId(e.target.value)}>
          <option value="">Select a dataset job</option>
          {jobs.map((j) => <option key={j.id} value={j.id}>{j.source_name} · {j.status}</option>)}
        </select>
      </div>

      {error && <div className="inline-notice notice-error" style={{ marginBottom: 14 }}><AlertTriangle size={15} />{error}</div>}
      {notice && <div className="inline-notice notice-success" style={{ marginBottom: 14 }}><CheckCircle2 size={15} />{notice}</div>}

      {summary && (
        <section className="metric-grid" style={{ marginBottom: 18 }}>
          <article className="metric-card"><span className="metric-icon metric-blue"><GitCompare size={16} /></span><small className="metric-label">Matched records</small><b className="metric-value">{summary.matched_records}</b><div className="metric-detail">{summary.total_candidates} candidate pairs</div></article>
          <article className="metric-card"><span className="metric-icon metric-amber"><ShieldAlert size={16} /></span><small className="metric-label">Conflicts</small><b className="metric-value">{summary.conflict_count}</b><div className="metric-detail">{summary.pending_reviews} pending review</div></article>
          <article className="metric-card"><span className="metric-icon metric-amber"><FileSearch size={16} /></span><small className="metric-label">Duplicate candidates</small><b className="metric-value">{summary.duplicate_candidates}</b><div className="metric-detail">{summary.unmatched_records} unmatched records</div></article>
          <article className="metric-card"><span className="metric-icon metric-green"><CheckCircle2 size={16} /></span><small className="metric-label">Reviewed decisions</small><b className="metric-value">{summary.approved_reviews + summary.rejected_reviews}</b><div className="metric-detail">{summary.approved_reviews} approved · {summary.rejected_reviews} rejected</div></article>
        </section>
      )}

      <section className="panel report-panel" style={{ marginBottom: 18 }}>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center" }}>
          <label className="map-search" style={{ flex: "1 1 240px" }}>
            <Search size={15} />
            <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search plot ID, owner, or source file" />
          </label>
          <select className="text-input" style={{ width: 190 }} value={classification} onChange={(e) => setClassification(e.target.value)}>
            <option value="all">All classifications</option>
            <option value="conflict_match">Conflicts</option>
            <option value="duplicate_candidate">Duplicate candidates</option>
            <option value="exact_match">Exact matches</option>
            <option value="probable_match">Probable matches</option>
          </select>
          <select className="text-input" style={{ width: 170 }} value={reviewStatus} onChange={(e) => setReviewStatus(e.target.value)}>
            <option value="all">All review states</option>
            <option value="pending">Pending</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
          </select>
        </div>
      </section>

      {loading ? (
        <div className="panel loading-screen loading-compact"><LoaderCircle size={18} className="spin" /> Loading reconciliation candidates…</div>
      ) : !data || (!data.candidates.length && !data.unmatched_records.length) ? (
        <div className="panel subtle-empty">No reconciliation candidates found for this job and filter selection.</div>
      ) : (
        <div className="knowledge-grid" style={{ gridTemplateColumns: "minmax(280px, 0.9fr) minmax(0, 1.4fr)" }}>
          <section className="panel report-panel" style={{ maxHeight: 720, overflowY: "auto" }}>
            <div className="report-panel-heading">
              <div><span className="panel-kicker">CANDIDATE PAIRS</span><h2>{data.candidates.length} matches</h2></div>
            </div>
            <div style={{ display: "grid", gap: 8 }}>
              {data.candidates.map((cand) => (
                <button
                  key={cand.id}
                  onClick={() => setSelected(cand)}
                  className={`parcel-row ${selected?.id === cand.id ? "parcel-row-selected" : ""}`}
                  style={{ width: "100%", textAlign: "left", padding: 10, border: "1px solid #e6ebe8", borderRadius: 8 }}
                >
                  <div className="parcel-row-copy">
                    <b>{cand.record_a?.plot_id || "—"} ↔ {cand.record_b?.plot_id || "—"}</b>
                    <small>{cand.match_classification.replaceAll("_", " ")} · {(cand.confidence_score * 100).toFixed(1)}% confidence</small>
                    <small>{cand.record_a?.source_file || "Source A"} vs {cand.record_b?.source_file || "Source B"}</small>
                  </div>
                  <span className={`severity-chip severity-${cand.review_status === "approved" ? "info" : cand.match_classification === "conflict_match" ? "critical" : "warning"}`}>
                    {cand.review_status}
                  </span>
                </button>
              ))}
            </div>
          </section>

          {selected ? (
            <section className="panel report-panel" style={{ display: "grid", gap: 16 }}>
              <div className="report-panel-heading">
                <div>
                  <span className="panel-kicker">{selected.match_classification.replaceAll("_", " ").toUpperCase()}</span>
                  <h2>Confidence: {(selected.confidence_score * 100).toFixed(1)}%</h2>
                </div>
                <span className={`severity-chip severity-${selected.review_status === "approved" ? "info" : "warning"}`}>{selected.review_status}</span>
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "repeat(5, 1fr)", gap: 8, fontSize: 12 }}>
                <div style={{ padding: 8, background: "#f4f6f5", borderRadius: 6 }}><small className="muted">ID Score</small><br /><b>{selected.signals.normalized_id_score ?? "—"}</b></div>
                <div style={{ padding: 8, background: "#f4f6f5", borderRadius: 6 }}><small className="muted">Owner Fuzzy</small><br /><b>{selected.signals.owner_similarity != null ? `${(selected.signals.owner_similarity * 100).toFixed(0)}%` : "—"}</b></div>
                <div style={{ padding: 8, background: "#f4f6f5", borderRadius: 6 }}><small className="muted">Area Sim</small><br /><b>{selected.signals.area_similarity ?? "—"}</b></div>
                <div style={{ padding: 8, background: "#f4f6f5", borderRadius: 6 }}><small className="muted">Geom IoU</small><br /><b>{selected.signals.geometric_iou ?? "—"}</b></div>
                <div style={{ padding: 8, background: "#f4f6f5", borderRadius: 6 }}><small className="muted">Centroid Dist</small><br /><b>{selected.signals.centroid_distance_m != null ? `${selected.signals.centroid_distance_m} m` : "—"}</b></div>
              </div>

              {selected.conflict_reasons?.length > 0 && (
                <div className="inline-notice notice-error" style={{ fontSize: 12 }}>
                  <AlertTriangle size={14} />
                  <div><b>Conflict reasons:</b> {selected.conflict_reasons.join(" · ")}</div>
                </div>
              )}
              {selected.recommended_action && (
                <div style={{ fontSize: 12, color: "#315346", background: "#eef5f1", padding: "8px 10px", borderRadius: 6 }}>
                  <b>Recommended action:</b> {selected.recommended_action}
                </div>
              )}

              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>FIELD</th>
                      <th>RECORD A ({selected.record_a?.source_file || "Source A"})</th>
                      <th>RECORD B ({selected.record_b?.source_file || "Source B"})</th>
                      <th>STATUS</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[
                      ["Plot ID", selected.record_a?.plot_id, selected.record_b?.plot_id, Boolean(selected.field_differences?.plot_id)],
                      ["Owner (similarity != proof)", selected.record_a?.owner_name, selected.record_b?.owner_name, Boolean(selected.field_differences?.owner_name?.conflict)],
                      ["Original Area", selected.record_a?.original_area_value != null ? `${selected.record_a.original_area_value} ${selected.record_a.original_area_unit || ""}` : "—", selected.record_b?.original_area_value != null ? `${selected.record_b.original_area_value} ${selected.record_b.original_area_unit || ""}` : "—", false],
                      ["Normalized Area (Acres)", selected.record_a?.area_acres ?? "Not available", selected.record_b?.area_acres ?? "Not available", Boolean(selected.field_differences?.area_acres?.conflict)],
                      ["Conversion Rule", selected.record_a?.conversion_rule_id || "Not verified", selected.record_b?.conversion_rule_id || "Not verified", false],
                      ["Region (State/District)", [selected.record_a?.district_code, selected.record_a?.state_code].filter(Boolean).join(", ") || "—", [selected.record_b?.district_code, selected.record_b?.state_code].filter(Boolean).join(", ") || "—", Boolean(selected.field_differences?.jurisdiction?.conflict)],
                      ["Land Use", selected.record_a?.land_use, selected.record_b?.land_use, Boolean(selected.field_differences?.land_use?.conflict)],
                      ["Source Row", `${selected.record_a?.source_file || "—"} #${selected.record_a?.row_number ?? "—"}`, `${selected.record_b?.source_file || "—"} #${selected.record_b?.row_number ?? "—"}`, false],
                    ].map(([label, valA, valB, isConflict]) => (
                      <tr key={label}>
                        <td><b>{label}</b></td>
                        <td>{valA ?? "—"}</td>
                        <td>{valB ?? "—"}</td>
                        <td>{isConflict ? <span className="severity-chip severity-critical">Conflict</span> : <span className="severity-chip severity-info">Aligned</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div style={{ display: "flex", gap: 8 }}>
                <button className="button button-quiet" onClick={() => openProvenance(selected.record_a.id)}><History size={14} /> Provenance A</button>
                <button className="button button-quiet" onClick={() => openProvenance(selected.record_b.id)}><History size={14} /> Provenance B</button>
              </div>

              <div style={{ padding: 14, border: "1px solid #dce6df", borderRadius: 8, background: "#f9fbfa" }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                  <b style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}><Sparkles size={15} /> AI Conflict Assistant</b>
                  <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                    <label style={{ fontSize: 11, display: "flex", alignItems: "center", gap: 4 }}>
                      <input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} />
                      Use Gemini LLM
                    </label>
                    <button className="button button-outline" onClick={generateExplanation} disabled={Boolean(busy)}>
                      {busy === "explain" ? <LoaderCircle size={14} className="spin" /> : <Sparkles size={14} />}
                      Explain conflict
                    </button>
                  </div>
                </div>
                {selected.ai_explanation ? (
                  <div style={{ fontSize: 12, display: "grid", gap: 8 }}>
                    <p style={{ margin: 0 }}><b>Summary:</b> {selected.ai_explanation.summary}</p>
                    <p style={{ margin: 0 }}>{selected.ai_explanation.explanation}</p>
                    {selected.ai_explanation.recommended_actions?.length > 0 && (
                      <ul style={{ margin: 0, paddingLeft: 18 }}>
                        {selected.ai_explanation.recommended_actions.map((act, i) => <li key={i}>{act}</li>)}
                      </ul>
                    )}
                    {selected.ai_explanation.cited_rules?.length > 0 && (
                      <div style={{ fontSize: 11, color: "#4e645b" }}>
                        <b>Cited rules:</b> {selected.ai_explanation.cited_rules.map((r) => `${r.title} (${r.rule_key})`).join("; ")}
                      </div>
                    )}
                    <div className="inline-notice notice-warning" style={{ fontSize: 11 }}>
                      <ShieldAlert size={14} /> {selected.ai_explanation.governance_notice}
                    </div>
                  </div>
                ) : (
                  <p className="muted" style={{ fontSize: 12, margin: 0 }}>Click "Explain conflict" to generate a rule-grounded explanation with supporting evidence.</p>
                )}
              </div>

              <div style={{ display: "grid", gap: 8 }}>
                <input className="text-input" value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Optional human reviewer notes for audit log..." />
                <div style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
                  <button className="button button-primary" onClick={() => submitDecision("approved")} disabled={Boolean(busy)}>
                    <Check size={15} /> Approve match
                  </button>
                  <button className="button button-outline" onClick={() => submitDecision("correction_requested")} disabled={Boolean(busy)}>
                    <AlertTriangle size={15} /> Request correction
                  </button>
                  <button className="button button-outline" onClick={() => submitDecision("rejected")} disabled={Boolean(busy)}>
                    <XCircle size={15} /> Reject / keep separate
                  </button>
                </div>
              </div>
            </section>
          ) : (
            <section className="panel subtle-empty">Select a candidate pair to inspect field differences.</section>
          )}
        </div>
      )}

      {data?.unmatched_records?.length > 0 && (
        <section className="panel findings-panel" style={{ marginTop: 18 }}>
          <div className="report-panel-heading">
            <div><span className="panel-kicker">UNMATCHED RECORDS</span><h2>{data.unmatched_records.length} unmatched parcels</h2></div>
          </div>
          <div className="table-scroll">
            <table className="data-table">
              <thead><tr><th>PLOT ID</th><th>OWNER</th><th>AREA (ACRES)</th><th>LAND USE</th><th>SOURCE FILE</th><th>PROVENANCE</th></tr></thead>
              <tbody>
                {data.unmatched_records.slice(0, 50).map((r) => (
                  <tr key={r.id}>
                    <td>{r.plot_id || "—"}</td>
                    <td>{r.owner_name || "—"}</td>
                    <td>{r.area_acres ?? "—"}</td>
                    <td>{r.land_use || "—"}</td>
                    <td>{r.source_file || "—"}</td>
                    <td><button className="button button-quiet" onClick={() => openProvenance(r.id)}><History size={13} /> Inspect</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {provenance && (
        <div style={{ position: "fixed", inset: 0, background: "rgba(15,30,25,0.55)", zIndex: 60, display: "grid", placeItems: "center", padding: 20 }}>
          <div className="panel" style={{ width: "min(760px, 100%)", maxHeight: "85vh", overflowY: "auto", padding: 22 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
              <h2 style={{ margin: 0 }}>Record provenance & transformation history</h2>
              <button className="icon-button" onClick={() => setProvenance(null)}><X size={18} /></button>
            </div>
            <div style={{ display: "grid", gap: 12, fontSize: 12 }}>
              <div><b>Source file:</b> {provenance.source_file?.filename} (SHA-256: <code>{provenance.source_file?.sha256}</code>)</div>
              <div><b>Row number:</b> {provenance.raw_record?.row_number} · <b>Job ID:</b> <code>{provenance.job_id}</code></div>
              <div>
                <b>Original raw record:</b>
                <pre style={{ background: "#f4f6f5", padding: 10, borderRadius: 6, overflowX: "auto" }}>{JSON.stringify(provenance.raw_record?.original_data, null, 2)}</pre>
              </div>
              <div>
                <b>Transformation history:</b>
                <pre style={{ background: "#f4f6f5", padding: 10, borderRadius: 6, overflowX: "auto" }}>{JSON.stringify(provenance.transformation_history, null, 2)}</pre>
              </div>
              {provenance.review_decisions?.length > 0 && (
                <div>
                  <b>Human review decisions:</b>
                  <pre style={{ background: "#f4f6f5", padding: 10, borderRadius: 6, overflowX: "auto" }}>{JSON.stringify(provenance.review_decisions, null, 2)}</pre>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
