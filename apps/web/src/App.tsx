import { useCallback, useEffect, useMemo, useState } from "react";
import Viewer from "./Viewer";
import { api, getToken, HttpError, setToken, waitForPreview, waitForRelease, type Job, type Length, type Operation, type Preview, type Release, type Revision } from "./api";
import FlatView from "./FlatView";
import { EvidencePanel } from "./EvidencePanel";
import { AlignmentPanel } from "./AlignmentPanel";
import { PilotPanel } from "./PilotPanel";
import { PromptBox } from "./PromptBox";
import { operationErrors } from "./contracts";
import { fmtMm, toMm } from "./units";

const USERS = [
  { token: "dev-fabricator", label: "Fabricator (draft)" },
  { token: "dev-shop-lead", label: "Shop lead (draft, release)" },
  { token: "dev-tech", label: "Field tech (view, capture)" },
];

type Conflict = { message: string; operations: Operation[]; currentNumber: number };

export default function App() {
  const [token, setTok] = useState(getToken());
  const [jobId, setJobId] = useState<string | null>(null);
  const [jobs, setJobs] = useState<{ id: string; asset_label: string }[]>([]);
  const [release, setRelease] = useState<Release | null>(null);
  const [releaseKey, setReleaseKey] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [rev, setRev] = useState<Revision | null>(null);
  const [meshUrl, setMeshUrl] = useState<string | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [previewMesh, setPreviewMesh] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState<Conflict | null>(null);
  // edit form
  const [opKind, setOpKind] = useState<"resize_base" | "set_hole_diameter" | "set_flange_height" | "set_bend_recipe">("resize_base");
  const [recipeChoice, setRecipeChoice] = useState("");
  const [axis, setAxis] = useState<"x" | "y">("x");
  const [fixedEdge, setFixedEdge] = useState<"-x" | "+x" | "-y" | "+y">("-x");
  const [value, setValue] = useState("360");
  const [unit, setUnit] = useState<Length["unit"]>("mm");

  const loadJob = useCallback(async (id: string) => {
    const j = await api.job(id);
    setJob(j);
    if (j.current_revision_id) {
      const r = await api.revision(id, j.current_revision_id);
      setRev(r);
      const f = await api.revisionFile(id, r.id, "glb");
      setMeshUrl(f.url);
    }
    return j;
  }, []);

  useEffect(() => {
    api.jobs().then((js) => {
      setJobs(js);
      const want = new URLSearchParams(location.search).get("job") ?? js[0]?.id ?? null;
      setJobId(want);
      if (want) loadJob(want).catch((e) => setError(String(e.message)));
    }).catch((e) => setError(String(e.message)));
  }, [token, loadJob]);

  const defn = rev?.part_definition;
  const base = defn?.features.find((f) => f.type === "rectangular_base");
  const holes = defn?.features.filter((f) => f.type === "circular_hole") ?? [];
  const flangeFeats = defn?.features.filter((f) => f.type === "edge_flange") ?? [];
  const canRelease = job?.your_roles.includes("release") ?? false;
  const currentRelease = job?.releases.find((r) => r.current);
  const lockedIds = useMemo(() => (rev?.lock_report ?? []).filter((l) => l.held).map((l) => l.feature_id), [rev]);
  const measById = useMemo(() => Object.fromEntries((job?.measurements ?? []).map((m) => [m.id, m])), [job]);
  const canDraft = job?.your_roles.includes("draft") ?? false;

  const op: Operation | null = useMemo(() => {
    if (!base) return null;
    const v: number | string = /^-?\d+(\.\d+)?$/.test(value.trim()) ? Number(value) : value.trim();
    if (opKind === "resize_base") return { op: "resize_base", feature_id: base.id, axis, size: { value: v, unit }, fixed_edge: fixedEdge };
    if (opKind === "set_hole_diameter" && selected?.startsWith("hole")) return { op: "set_hole_diameter", feature_id: selected, diameter: { value: v, unit } };
    if (opKind === "set_flange_height" && selected?.startsWith("flange")) return { op: "set_flange_height", feature_id: selected, height: { value: v, unit } };
    if (opKind === "set_bend_recipe" && recipeChoice) {
      const [rid, ver] = recipeChoice.split("@");
      return { op: "set_bend_recipe", feature_id: base.id, recipe_id: rid, version: Number(ver) };
    }
    return null;
  }, [base, opKind, axis, fixedEdge, value, unit, selected, recipeChoice]);
  const normalized = useMemo(() => { try { return toMm(value.trim(), unit); } catch { return null; } }, [value, unit]);
  const opErrs = op ? operationErrors(op) : [opKind === "set_flange_height" ? "select a flange first" : opKind === "set_bend_recipe" ? "choose a recipe" : "select a hole first"];
  const needsValue = opKind !== "set_bend_recipe";

  function onSelect(fid: string | null, ref: string | null) {
    setSelected(fid);
    if (fid?.startsWith("flange")) setOpKind("set_flange_height");
    if (fid === base?.id && ref?.startsWith("side:")) {
      // clicked an edge of the plate: that edge moves, the opposite edge stays fixed
      const moving = ref.slice(5) as "+x" | "-x" | "+y" | "-y";
      setOpKind("resize_base");
      setAxis(moving[1] as "x" | "y");
      setFixedEdge(((moving[0] === "+" ? "-" : "+") + moving[1]) as typeof fixedEdge);
    }
  }

  async function runPreview(ops: Operation[], source: "numeric" | "prompt" = "numeric") {
    if (!jobId || !rev) return;
    setBusy("Rebuilding preview…"); setError(null); setConflict(null); setPreview(null); setPreviewMesh(null);
    try {
      const p0 = await api.createPreview(jobId, rev.id, ops, source);
      const p = p0.status === "queued" || p0.status === "running" ? await waitForPreview(p0.id) : p0;
      setPreview(p);
      if (p.status === "succeeded") setPreviewMesh((await api.previewFile(p.id, "glb")).url);
    } catch (e) {
      if (e instanceof HttpError && e.status === 409) await onConflict(e.body, ops);
      else setError(e instanceof HttpError ? `${e.body?.code}: ${e.body?.message ?? JSON.stringify(e.body?.errors)}` : String(e));
    } finally { setBusy(null); }
  }

  async function onConflict(body: any, ops: Operation[]) {
    setConflict({ message: body.message, operations: body.proposed_operations ?? ops, currentNumber: body.current_revision?.number });
    setPreview(null); setPreviewMesh(null);
    if (jobId) await loadJob(jobId);
  }

  async function apply() {
    if (!preview || !jobId) return;
    setBusy("Applying…"); setError(null);
    try {
      await api.apply(preview.id);
      setPreview(null); setPreviewMesh(null);
      await loadJob(jobId);
    } catch (e) {
      if (e instanceof HttpError && e.status === 409) await onConflict(e.body, preview.operations);
      else setError(e instanceof HttpError ? `${e.body?.code}: ${e.body?.message}` : String(e));
    } finally { setBusy(null); }
  }

  function switchJob(id: string) {
    setJobId(id); setPreview(null); setPreviewMesh(null); setConflict(null); setRelease(null); setReleaseKey(null); setSelected(null);
    history.replaceState(null, "", `?job=${id}`);
    loadJob(id).catch((e) => setError(String(e.message)));
  }

  async function doReview() {
    if (!jobId || !rev) return;
    setBusy("Recording review…"); setError(null);
    try { await api.review(jobId, rev.id, "checked dimensions, material, tooling and drawing revision"); await loadJob(jobId); }
    catch (e) { setError(e instanceof HttpError ? `${e.body?.code}: ${e.body?.message} ${(e.body?.errors ?? []).map((x: any) => x.message).join("; ")}` : String(e)); }
    finally { setBusy(null); }
  }

  async function doRelease() {
    if (!jobId || !rev) return;
    // one key per attempt at releasing this revision: a retry after a failure reuses it
    const key = releaseKey ?? `ui-${rev.id}-${Date.now()}`;
    setReleaseKey(key);
    setBusy("Building shop packet…"); setError(null);
    try {
      const r0 = await api.release(rev.id, key);
      const r = ["queued", "building"].includes(r0.status) ? await waitForRelease(r0.id) : r0;
      setRelease(r);
      if (r.status === "published") setReleaseKey(null);
      await loadJob(jobId);
    } catch (e) { setError(e instanceof HttpError ? `${e.body?.code}: ${e.body?.message}` : String(e)); }
    finally { setBusy(null); }
  }

  async function downloadRelease(id: string, kind: string) {
    const f = await api.releaseFile(id, kind);
    const a = document.createElement("a");
    a.href = f.url; a.download = f.filename; document.body.appendChild(a); a.click(); a.remove();
  }

  async function download(kind: "step" | "dxf" | "glb") {
    if (!jobId || !rev) return;
    const f = await api.revisionFile(jobId, rev.id, kind);
    const a = document.createElement("a");
    a.href = f.url; a.download = f.filename; document.body.appendChild(a); a.click(); a.remove();
  }

  return (
    <div className="app">
      <header>
        <strong>ShopForge</strong>
        <select aria-label="Job" className="job" data-testid="job-label" value={jobId ?? ""} onChange={(e) => switchJob(e.target.value)}>
          {jobs.map((j) => <option key={j.id} value={j.id}>{j.asset_label}</option>)}
        </select>
        <span className="badge synthetic">SYNTHETIC DATA</span>
        <select aria-label="User" value={token} onChange={(e) => { setToken(e.target.value); setTok(e.target.value); setPreview(null); }}>
          {USERS.map((u) => <option key={u.token} value={u.token}>{u.label}</option>)}
        </select>
      </header>
      <main>
        <section className="stage">
          <Viewer currentUrl={meshUrl} previewUrl={previewMesh} selected={selected} lockedFeatures={lockedIds} onSelect={onSelect} />
          <div className="legend">
            <span><i style={{ background: "#2e9d5b" }} />locked hole</span>
            <span><i style={{ background: "#2f6fde" }} />selected</span>
            <span><i style={{ background: "#d9822b" }} />proposed</span>
            <span>Z-up, mm, datum at the axes</span>
          </div>
          {busy && <div className="busy" role="status">{busy}</div>}
        </section>
        <aside>
          {error && <div className="error" role="alert">{error}</div>}
          {conflict && (
            <div className="conflict" role="alert" data-testid="conflict">
              <b>Edit conflict.</b> {conflict.message}
              <div>Current draft r{conflict.currentNumber} is unchanged. Your proposed edit:</div>
              <pre>{JSON.stringify(conflict.operations, null, 1)}</pre>
              <button onClick={() => runPreview(conflict.operations)}>Preview this edit on r{conflict.currentNumber}</button>
            </div>
          )}
          {rev && base && (
            <div className="card">
              <h3>Current revision <span data-testid="rev-number">r{rev.number}</span> <span className={`state ${rev.state}`} data-testid="rev-state">{rev.state}</span></h3>
              <div className="dims" data-testid="base-dims">
                {flangeFeats.length > 0
                  ? `${fmtMm(base.width_mm!)} × ${fmtMm(base.height_mm!)} × ${fmtMm(Math.max(...flangeFeats.map((f) => f.height_mm!)))} outside, ${fmtMm(defn!.material.thickness_mm)} sheet`
                  : `${fmtMm(base.width_mm!)} × ${fmtMm(base.height_mm!)} × ${fmtMm(defn!.material.thickness_mm)}`}
              </div>
              <div className="muted">{defn!.material.name} · base spans X {base.x_min_mm}…{base.x_min_mm! + base.width_mm!}, Y {base.y_min_mm}…{base.y_min_mm! + base.height_mm!} mm from the datum</div>
              {flangeFeats.length > 0 && <div className="muted">Outside dimensions. {flangeFeats.length} flanges, recipe {defn!.bend_recipe?.id} v{defn!.bend_recipe?.version}</div>}
              <div className="muted">Kernel checks: {rev.checks.filter((c) => c.passed).length}/{rev.checks.length} passed</div>
            </div>
          )}
          {rev && flangeFeats.length > 0 && (
            <div className="card">
              <h3>Flanges and flat pattern</h3>
              <table data-testid="flanges">
                <thead><tr><th>Flange</th><th>Edge</th><th>Height (outside)</th><th>Angle</th></tr></thead>
                <tbody>{flangeFeats.map((f) => (
                  <tr key={f.id} className={selected === f.id ? "sel" : ""} onClick={() => { setSelected(f.id); setOpKind("set_flange_height"); }} data-feature={f.id}>
                    <td>{f.id}</td><td>{f.edge}</td><td>{f.height_mm}</td><td>{f.angle_deg}° up</td></tr>))}</tbody>
              </table>
              {rev.profile && <FlatView profile={rev.profile} flat={rev.flat} />}
            </div>
          )}
          {rev && (
            <div className="card">
              <h3>Mounting holes</h3>
              <table data-testid="holes">
                <thead><tr><th>Hole</th><th>X</th><th>Y</th><th>Ø</th><th>Lock</th></tr></thead>
                <tbody>
                  {holes.map((h) => {
                    const lock = rev.lock_report.find((l) => l.feature_id === h.id);
                    const c = defn!.constraints.find((c) => c.feature === h.id);
                    return (
                      <tr key={h.id} className={selected === h.id ? "sel" : ""} onClick={() => setSelected(h.id)} data-feature={h.id}>
                        <td>{h.id}</td><td>{h.x_mm}</td><td>{h.y_mm}</td><td>{h.diameter_mm}</td>
                        <td title={c?.source_measurements?.map((m) => measById[m] ? `${measById[m].label}: ${measById[m].entered_text} ${measById[m].entered_unit} (${measById[m].source_type}, ${measById[m].verification_status})` : m).join("\n")}>
                          {lock ? (lock.held ? "🔒 held" : "⚠ violated") : "free"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {selected?.startsWith("hole") && (() => {
                const c = defn!.constraints.find((c) => c.feature === selected);
                return c && (
                  <div className="evidence" data-testid="evidence">
                    <b>{selected}</b> locked at ({c.x_mm}, {c.y_mm}) mm from the part datum. Source measurements:
                    <ul>{(c.source_measurements ?? []).map((m) => <li key={m}>{measById[m]?.label}: {measById[m]?.entered_text} {measById[m]?.entered_unit} · {measById[m]?.source_type} · {measById[m]?.verification_status}</li>)}</ul>
                  </div>
                );
              })()}
            </div>
          )}
          {rev && canDraft && (
            <div className="card">
              <h3>Edit</h3>
              <label>Operation{" "}
                <select aria-label="Operation" value={opKind} onChange={(e) => setOpKind(e.target.value as typeof opKind)}>
                  <option value="resize_base">Resize base</option>
                  <option value="set_hole_diameter">Hole diameter (selected hole)</option>
                  {flangeFeats.length > 0 && <option value="set_flange_height">Flange height (selected flange)</option>}
                  {flangeFeats.length > 0 && <option value="set_bend_recipe">Bend recipe</option>}
                </select>
              </label>
              {opKind === "set_bend_recipe" && (
                <div className="row"><label>Recipe <select aria-label="Recipe" value={recipeChoice} onChange={(e) => setRecipeChoice(e.target.value)}>
                  <option value="">choose…</option>
                  {(job?.recipes ?? []).filter((r) => r.thickness_mm > 0).map((r) => <option key={`${r.id}@${r.version}`} value={`${r.id}@${r.version}`}>{r.id} v{r.version} ({r.status})</option>)}
                </select></label></div>
              )}
              {opKind === "resize_base" && (
                <div className="row">
                  <label>Axis <select aria-label="Axis" value={axis} onChange={(e) => { const a = e.target.value as "x" | "y"; setAxis(a); setFixedEdge(`-${a}` as typeof fixedEdge); }}>
                    <option value="x">X (width)</option><option value="y">Y (height)</option></select></label>
                  <label>Fixed edge <select aria-label="Fixed edge" value={fixedEdge} onChange={(e) => setFixedEdge(e.target.value as typeof fixedEdge)}>
                    <option value={`-${axis}`}>-{axis.toUpperCase()} (datum side)</option><option value={`+${axis}`}>+{axis.toUpperCase()}</option></select></label>
                </div>
              )}
              {needsValue && <div className="row">
                <label>{opKind === "resize_base" ? "New size" : opKind === "set_flange_height" ? "Outside height" : "Diameter"} <input aria-label="Value" value={value} onChange={(e) => setValue(e.target.value)} size={8} /></label>
                <select aria-label="Unit" value={unit} onChange={(e) => setUnit(e.target.value as Length["unit"])}>
                  <option>mm</option><option>in</option><option>cm</option></select>
                <span className="muted" data-testid="normalized">{normalized === null ? "invalid" : `= ${fmtMm(normalized)}`}</span>
              </div>}
              {opKind === "resize_base" && <div className="muted">Material moves at the {fixedEdge[0] === "-" ? "+" : "-"}{axis.toUpperCase()} edge. Hole centres keep their coordinates.</div>}
              <button disabled={!!busy || opErrs.length > 0 || (needsValue && normalized === null)} onClick={() => op && runPreview([op])}>Preview</button>
              {opErrs.length > 0 && <div className="muted">{opErrs.join("; ")}</div>}
              {jobId && <PromptBox jobId={jobId} baseRevisionId={rev.id} selected={selected} disabled={!!busy} onPreview={(ops) => runPreview(ops, "prompt")} />}
            </div>
          )}
          {preview && (
            <div className={`card preview ${preview.status}`} data-testid="preview">
              <h3>Preview: <span data-testid="preview-status">{preview.status}</span></h3>
              {preview.normalized_inputs.map((n, i) => <div key={i} className="muted">Entered {String(n.entered.value)} {n.entered.unit} → {fmtMm(n.normalized_mm)}</div>)}
              {preview.errors.length > 0 && <ul className="errors" data-testid="preview-errors">{preview.errors.map((e, i) => <li key={i}><code>{e.code}</code> {e.message}</li>)}</ul>}
              {preview.dimension_changes.length > 0 && (
                <table data-testid="diff"><thead><tr><th>Feature</th><th>Field</th><th>Before</th><th>After</th></tr></thead>
                  <tbody>{preview.dimension_changes.map((d, i) => <tr key={i}><td>{d.feature_id}</td><td>{d.field}</td><td>{d.before_mm}</td><td>{d.after_mm}</td></tr>)}</tbody></table>
              )}
              {preview.status === "succeeded" && (
                <div data-testid="locks-held">Locked holes: {preview.lock_report.filter((l) => l.held).length}/{preview.lock_report.length} held at their datum coordinates</div>
              )}
              {preview.flat && <div className="muted" data-testid="preview-flat">Proposed blank {preview.flat.blank_size_mm[0].toFixed(2)} × {preview.flat.blank_size_mm[1].toFixed(2)} mm</div>}
              {preview.checks && <div className="muted">Kernel checks {preview.checks.filter((c) => c.passed).length}/{preview.checks.length} · rebuild {preview.timings_ms?.process_wall?.toFixed(0)} ms</div>}
              <div className="row">
                <button disabled={preview.status !== "succeeded" || !!busy} onClick={apply}>Apply as r{(rev?.number ?? 0) + 1}</button>
                <button className="secondary" onClick={() => { setPreview(null); setPreviewMesh(null); }}>Discard</button>
              </div>
            </div>
          )}
          {rev && (
            <div className="card" data-testid="release-card">
              <h3>Review and release</h3>
              <div className="muted">A cut packet needs a successful rebuild, verified source measurements, and a shop lead's approval of this exact revision and recipe version.</div>
              {canRelease && rev.state === "draft" && <button onClick={doReview} disabled={!!busy}>Approve r{rev.number} for release</button>}
              {canRelease && rev.state === "reviewed" && <button onClick={doRelease} disabled={!!busy}>{releaseKey ? "Retry release" : `Release r${rev.number}`}</button>}
              {!canRelease && <div className="muted">Your role cannot approve or release.</div>}
              {release && release.status === "failed" && <div className="error" data-testid="release-error">Release failed, nothing was published: {release.errors.map((e) => e.code).join(", ")}</div>}
              {currentRelease && (
                <div data-testid="current-release">
                  <b>Released packet: r{currentRelease.revision_number}</b>
                  <div className="row">
                    {["pdf", "dxf", "step", "manifest"].map((k) => <button key={k} className="secondary" onClick={() => downloadRelease(currentRelease.id, k)}>{k.toUpperCase()}</button>)}
                  </div>
                </div>
              )}
            </div>
          )}
          {jobId && job && <PilotPanel key={`pi:${jobId}:${token}:${job.revisions.length}:${job.releases.length}`} jobId={jobId}
            releaseId={currentRelease?.id ?? null} canRelease={canRelease} canCapture={job.your_roles.includes("capture")} />}
          {jobId && job && <AlignmentPanel key={`al:${jobId}:${token}:${job.revisions.length}`} jobId={jobId} />}
          {jobId && job && <EvidencePanel key={`${jobId}:${token}`} jobId={jobId} canVerify={canRelease} onChanged={() => loadJob(jobId)} />}
          {rev && (
            <div className="card">
              <h3>Draft exports for r{rev.number}</h3>
              <div className="row">
                <button onClick={() => download("step")}>STEP</button>
                <button onClick={() => download("dxf")}>DXF 1:1</button>
                <button className="secondary" onClick={() => download("glb")}>GLB</button>
              </div>
              <div className="muted">Generated from the same rebuild as the 3D view. Draft only, not a released cut packet.</div>
            </div>
          )}
          {job && (
            <div className="card">
              <h3>History</h3>
              <ol data-testid="history">{job.revisions.map((r) => <li key={r.id}>r{r.number} {r.state} · by {r.created_by} · {new Date(r.created_at).toLocaleString()}</li>)}</ol>
              {job.releases.length > 0 && <div className="muted">Releases: {job.releases.map((r) => `r${r.revision_number} ${r.status}${r.current ? " (current)" : ""}`).join(", ")}</div>}
            </div>
          )}
        </aside>
      </main>
    </div>
  );
}
