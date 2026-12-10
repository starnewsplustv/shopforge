import { useCallback, useEffect, useState } from "react";
import { api, type Anchor, type EvCapture, type EvMeasurement, type EvPhoto, type Evidence } from "./api";

/** Field evidence from phone captures: every note and measurement next to the original photo it was anchored on.
 *  Note text and transcripts are rendered as plain text (React escapes them); nothing here acts on their content. */

type Pin = { anchor: Anchor; label: string; kind: "note" | "meas" | "mark" };

function PhotoWithPins({ photo, pins, size = 120, onOpen }: { photo: EvPhoto; pins: Pin[]; size?: number; onOpen?: () => void }) {
  const h = Math.round((size * photo.height) / photo.width);
  return (
    <div className="ev-photo" style={{ width: size, height: h }} onClick={onOpen} data-testid={`photo-${photo.photo_id}`}>
      <img src={photo.url} width={size} height={h} alt={`Field photo ${photo.photo_id}`} />
      {pins.map((p, i) => (
        <span key={i} className={`pin ${p.kind}`} style={{ left: `${p.anchor.u * 100}%`, top: `${p.anchor.v * 100}%` }} title={p.label} />
      ))}
    </div>
  );
}

const fmt = (mm: number) => `${Number(mm.toFixed(3))} mm`;

export function EvidencePanel({ jobId, canVerify, onChanged }: { jobId: string; canVerify: boolean; onChanged: () => void }) {
  const [ev, setEv] = useState<Evidence | null>(null);
  const [open, setOpen] = useState<{ photo: EvPhoto; pins: Pin[] } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => api.evidence(jobId).then(setEv).catch((e) => setErr(String(e.message ?? e))), [jobId]);
  useEffect(() => { setEv(null); load(); }, [load]);

  async function verify(m: EvMeasurement, status: "verified" | "rejected") {
    try { await api.verifyMeasurement(jobId, m.id, status); await load(); onChanged(); } catch (e: any) { setErr(e.message); }
  }

  if (!ev) return null;
  const captured = ev.measurements.filter((m) => m.capture_id);
  return (
    <div className="card" data-testid="evidence-panel">
      <h3>Field evidence</h3>
      {err && <div className="error">{err}</div>}
      {ev.captures.length === 0 && <div className="muted">No phone captures synced for this job yet.{ev.captures_in_progress > 0 && ` ${ev.captures_in_progress} still uploading.`}</div>}
      {ev.captures.map((c: EvCapture) => {
        const photos = Object.fromEntries(c.photos.map((p) => [p.photo_id, p]));
        const pinsFor = (pid: string): Pin[] => [
          ...c.notes.filter((n) => n.anchor?.photo_id === pid).map((n) => ({ anchor: n.anchor!, label: n.note_id, kind: "note" as const })),
          ...captured.filter((m) => m.capture_id === c.capture_id && m.anchor?.photo_id === pid).map((m) => ({ anchor: m.anchor!, label: m.label, kind: "meas" as const })),
          ...c.marked_features.filter((k) => k.anchor.photo_id === pid).map((k) => ({ anchor: k.anchor, label: `${k.kind}: ${k.label}`, kind: "mark" as const })),
        ];
        const ms = captured.filter((m) => m.capture_id === c.capture_id);
        return (
          <div key={c.capture_id} className="ev-capture" data-testid="capture">
            <div className="muted">Captured by {c.created_by} on {c.device.platform} ({c.device.model}) · {new Date(c.started_at).toLocaleString()} · synced {new Date(c.finalized_at).toLocaleString()}</div>
            <h4>Notes</h4>
            {c.notes.map((n) => {
              const p = n.anchor && photos[n.anchor.photo_id];
              return (
                <div key={n.note_id} className="ev-note" data-testid={`note-${n.note_id}`}>
                  {p && <PhotoWithPins photo={p} size={110} pins={[{ anchor: n.anchor!, label: n.note_id, kind: "note" }]} onOpen={() => setOpen({ photo: p, pins: pinsFor(p.photo_id) })} />}
                  <div className="ev-body">
                    {n.kind === "text" ? <div className="note-text">{n.text}</div> : (
                      <>
                        {n.audio && <audio controls src={n.audio.url} preload="none" data-testid="note-audio" />}
                        {n.transcript && <div className="note-text"><span className="tag">transcript, unverified</span> {n.transcript}</div>}
                      </>
                    )}
                    <div className="muted">{n.kind} note · photo {n.anchor?.photo_id ?? "none"}</div>
                  </div>
                </div>
              );
            })}
            <h4>Measurements</h4>
            <table className="ev-meas" data-testid="ev-measurements">
              <thead><tr><th>Measurement</th><th>Entered</th><th>Model value</th><th>Status</th></tr></thead>
              <tbody>{ms.map((m) => {
                const p = m.anchor && photos[m.anchor.photo_id];
                return (
                  <tr key={m.id} data-testid={`meas-${m.id}`} onClick={() => p && setOpen({ photo: p, pins: pinsFor(p.photo_id) })}>
                    <td>{m.label}<div className="muted">{m.source_type.replace("_", " ")}{p ? ` · photo ${p.photo_id}` : ""}</div></td>
                    <td data-testid="ev-entered">{m.entered_text} {m.entered_unit}{m.tolerance_text && <div className="muted">± {m.tolerance_text} {m.entered_unit}</div>}</td>
                    <td data-testid="ev-normalized">{fmt(m.normalized_mm)}</td>
                    <td>
                      <span className={`vstatus ${m.verification_status}`} data-testid="vstatus">{m.verification_status}</span>
                      {canVerify && m.verification_status !== "verified" && <button className="mini" onClick={(e) => { e.stopPropagation(); verify(m, "verified"); }}>Verify</button>}
                      {canVerify && m.verification_status !== "rejected" && <button className="mini secondary" onClick={(e) => { e.stopPropagation(); verify(m, "rejected"); }}>Reject</button>}
                    </td>
                  </tr>
                );
              })}</tbody>
            </table>
            <h4>Photos</h4>
            <div className="row">{c.photos.map((p) => <PhotoWithPins key={p.photo_id} photo={p} pins={pinsFor(p.photo_id)} size={120} onOpen={() => setOpen({ photo: p, pins: pinsFor(p.photo_id) })} />)}</div>
          </div>
        );
      })}
      {open && (
        <div className="lightbox" role="dialog" aria-label="Photo" onClick={() => setOpen(null)}>
          <div onClick={(e) => e.stopPropagation()}>
            <PhotoWithPins photo={open.photo} pins={open.pins} size={Math.min(900, window.innerWidth - 80)} />
            <ul className="pins-legend">{open.pins.map((p, i) => <li key={i}><span className={`pin static ${p.kind}`} /> {p.label}</li>)}</ul>
            <div className="muted">Original upload · sha256 {open.photo.sha256.slice(0, 16)}… · {open.photo.width}×{open.photo.height}</div>
            <button onClick={() => setOpen(null)}>Close</button>
          </div>
        </div>
      )}
    </div>
  );
}
