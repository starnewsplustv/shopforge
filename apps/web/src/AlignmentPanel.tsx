import { useEffect, useState } from "react";
import { api, type AlignmentCheck, type JobMarker } from "./api";

/** Return-visit AR alignment log. Status comes from the server; AR errors are preview gates, not fabrication tolerances. */
export function AlignmentPanel({ jobId }: { jobId: string }) {
  const [data, setData] = useState<{ checks: AlignmentCheck[]; markers: JobMarker[] } | null>(null);
  useEffect(() => { api.alignmentChecks(jobId).then(setData).catch(() => setData(null)); }, [jobId]);
  if (!data || (data.checks.length === 0 && data.markers.length === 0)) return null;
  const m = data.markers[0];
  return (
    <div className="card" data-testid="alignment-panel">
      <h3>AR alignment checks</h3>
      {m && <div className="muted" data-testid="marker">Marker {m.marker_id} v{m.version} ({m.type}, {m.size_mm} mm): {m.placement_note || "no placement note"}.
        {" "}{m.reference_points.length} independent reference point{m.reference_points.length === 1 ? "" : "s"}, overlay limit {m.residual_threshold_mm} mm.</div>}
      <table data-testid="alignment-checks">
        <thead><tr><th>When / device</th><th>Rev</th><th>Worst ref</th><th>Status</th></tr></thead>
        <tbody>{data.checks.map((c) => (
          <tr key={c.id} data-testid="alignment-row" title={c.reasons.join("\n")}>
            <td>{new Date(c.observed_at).toLocaleString()}<div className="muted">{c.user_id} · {c.device_id} · {c.mode}, tracking {c.tracking.toLowerCase()}, {c.sightings} sightings</div></td>
            <td>r{c.revision_number}</td>
            <td>{c.max_error_mm === null ? "–" : `${c.max_error_mm.toFixed(1)} mm`}</td>
            <td><span className={`astatus ${c.status.toLowerCase()}`}>{c.status.toLowerCase()}</span>
              {c.reasons.length > 0 && <div className="muted">{c.reasons[0]}{c.reasons.length > 1 ? ` (+${c.reasons.length - 1})` : ""}</div>}</td>
          </tr>))}</tbody>
      </table>
      <div className="muted">Preview alignment only. Hand-measured dimensions and the released drawing govern fabrication.</div>
    </div>
  );
}
