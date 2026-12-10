import { useEffect, useState } from "react";
import { api, type PilotReport } from "./api";

const KINDS: [string, string][] = [["drawing_verified", "Drawing verified"], ["cut_import", "DXF imported into cutting software"], ["first_article", "First article measured"]];
const ACTIONS = ["none", "shim", "redrill", "slot", "trim", "rebend", "remake", "other"];

/** Pilot tracking: what the pilot must show, typed vs voice entry, shop-lead checks of the packet, and fit results. */
export function PilotPanel({ jobId, releaseId, canRelease, canCapture }: { jobId: string; releaseId: string | null; canRelease: boolean; canCapture: boolean }) {
  const [rep, setRep] = useState<PilotReport | null>(null);
  const [kind, setKind] = useState("cut_import");
  const [tool, setTool] = useState("");
  const [action, setAction] = useState("none");
  const [feature, setFeature] = useState("");
  const [delta, setDelta] = useState("");
  const [notes, setNotes] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const load = () => api.pilotReport(jobId).then(setRep).catch(() => setRep(null));
  useEffect(() => { load(); }, [jobId]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!rep) return null;
  const run = (p: Promise<unknown>) => p.then(() => { setErr(null); load(); }).catch((e) => setErr(String(e?.message ?? e)));
  const entries = Object.entries(rep.entry_comparison);
  return (
    <div className="card" data-testid="pilot-panel">
      <h3>Pilot tracking <span className={`badge ${rep.job.is_synthetic ? "synthetic" : ""}`}>{rep.job.kind}</span></h3>
      <ul className="criteria" data-testid="pilot-criteria">
        {rep.criteria.map((c) => <li key={c.item} className={c.met ? "met" : "open"}>{c.met ? "✓" : "○"} {c.item}{c.evidence ? <span className="muted"> ({c.evidence})</span> : null}</li>)}
      </ul>
      {entries.length > 0 && (
        <table data-testid="entry-comparison">
          <thead><tr><th>Entry</th><th>Values</th><th>Median s</th><th>Median edits</th><th>Rejected</th></tr></thead>
          <tbody>{entries.map(([k, v]) => <tr key={k}><td>{k.replace("_", " ")}</td><td>{v.values}</td><td>{v.median_seconds ?? "–"}</td>
            <td>{v.median_edits_before_confirm ?? "–"}</td><td>{v.rejected_by_shop_lead}</td></tr>)}</tbody>
        </table>)}
      {rep.fit_corrections.length > 0 && <div className="muted" data-testid="fit-list">Fit: {rep.fit_corrections.map((f) =>
        f.action === "none" ? "clean fit" : `${f.action}${f.feature_id ? ` ${f.feature_id}` : ""}${f.delta_mm !== null ? ` ${f.delta_mm} mm` : ""}`).join("; ")}</div>}
      {releaseId && canRelease && (
        <div className="row" data-testid="release-check-form">
          <select value={kind} onChange={(e) => setKind(e.target.value)}>{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
          <input placeholder="software / tool" value={tool} onChange={(e) => setTool(e.target.value)} />
          <button onClick={() => run(api.releaseCheck(releaseId, { kind, result: "pass", tool: tool || undefined }))}>Pass</button>
          <button className="secondary" onClick={() => run(api.releaseCheck(releaseId, { kind, result: "fail", tool: tool || undefined }))}>Fail</button>
        </div>)}
      {releaseId && (canCapture || canRelease) && (
        <div className="row" data-testid="fit-form">
          <select aria-label="fit action" value={action} onChange={(e) => setAction(e.target.value)}>{ACTIONS.map((a) => <option key={a} value={a}>{a === "none" ? "clean fit" : a}</option>)}</select>
          {action !== "none" && <input placeholder="feature id" value={feature} onChange={(e) => setFeature(e.target.value)} />}
          {action !== "none" && <input placeholder="mm" value={delta} onChange={(e) => setDelta(e.target.value)} style={{ width: "5em" }} />}
          <input placeholder="notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
          <button onClick={() => run(api.fitCorrection(jobId, { release_id: releaseId, action, notes: notes || undefined,
            ...(action !== "none" && feature ? { feature_id: feature } : {}), ...(action !== "none" && delta ? { delta_mm: Number(delta) } : {}) }))}>Record fit</button>
        </div>)}
      {err && <div className="error">{err}</div>}
    </div>
  );
}
