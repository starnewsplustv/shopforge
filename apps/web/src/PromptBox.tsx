import { useEffect, useState } from "react";
import { api, HttpError, type Operation, type Proposal } from "./api";

const lenText = (l: any) => (l ? `${l.value} ${l.unit}` : "");
export function describeOp(o: Operation): string {
  switch (o.op) {
    case "resize_base": return `Resize ${o.feature_id} ${o.axis.toUpperCase()} to ${lenText(o.size)}, keep ${o.fixed_edge} edge`;
    case "set_hole_diameter": return `${o.feature_id} diameter ${lenText(o.diameter)}`;
    case "move_hole": return `Move ${o.feature_id} to (${lenText(o.x)}, ${lenText(o.y)})`;
    case "set_flange_height": return `${o.feature_id} height ${lenText(o.height)}`;
    case "set_bend_recipe": return `Recipe ${o.recipe_id} v${o.version}`;
  }
}

/** Command box. It only proposes: the user previews the proposed operations through the normal path and applies them there. */
export function PromptBox({ jobId, baseRevisionId, selected, disabled, onPreview }:
  { jobId: string; baseRevisionId: string; selected: string | null; disabled: boolean; onPreview: (ops: Operation[]) => void }) {
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [text, setText] = useState("");
  const [p, setP] = useState<Proposal | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.promptProvider().then((r) => setEnabled(r.enabled)).catch(() => setEnabled(false)); }, []);
  useEffect(() => { setP(null); }, [baseRevisionId]);
  if (enabled === null) return null;
  if (!enabled) return <div className="muted" data-testid="prompt-off">Command box is switched off on this server. Use the numeric fields above.</div>;

  async function ask() {
    setErr(null); setP(null);
    try { setP(await api.prompt(jobId, baseRevisionId, text, selected)); }
    catch (e) { setErr(e instanceof HttpError ? `${e.body?.code}: ${e.body?.message}` : String(e)); }
  }
  return (
    <div className="prompt" data-testid="prompt-box">
      <div className="row">
        <input aria-label="Command" placeholder={`e.g. make it 14-1/8" wide, keep the left edge`} value={text} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && text.trim() && ask()} style={{ flex: 1 }} />
        <button className="secondary" disabled={!text.trim() || disabled} onClick={ask}>Propose</button>
      </div>
      {selected && <div className="muted">Selected: {selected}</div>}
      {err && <div className="error">{err}</div>}
      {p && (
        <div className={`proposal ${p.status}`} data-testid="proposal">
          <div><b data-testid="proposal-status">{p.status}</b> <span className="muted">via {p.provider}</span></div>
          <div className="note-text">{p.explanation}</div>
          {p.warnings?.map((w, i) => <div key={i} className="warn">⚠ {w}</div>)}
          {p.measurements_used && <div className="muted">Uses field measurement {p.measurements_used.join(", ")}</div>}
          {p.status === "proposal" && (
            <>
              <ul data-testid="proposal-ops">{p.operations.map((o, i) => <li key={i}>{describeOp(o)}</li>)}</ul>
              <button disabled={disabled} onClick={() => onPreview(p.operations)}>Preview proposed edit</button>
            </>
          )}
          {p.status === "question" && p.question && (
            <div data-testid="proposal-question">
              <div>{p.question.text}</div>
              <div className="row">{p.question.choices.map((c, i) => (
                <button key={i} className="secondary" disabled={disabled || c.operations.length === 0}
                  title={c.operations.map(describeOp).join("\n")} onClick={() => onPreview(c.operations)}>{c.label}</button>))}</div>
              {p.question.choices.every((c) => c.operations.length === 0) && <div className="muted">Select the feature in the 3D view, then ask again.</div>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
