import type { Flat, Profile } from "./api";

// 2D flat pattern from the CAD worker's profile (same data as the DXF). Y up, mm.
export default function FlatView({ profile, flat }: { profile: Profile; flat: Flat | null }) {
  const xs = profile.outer_vertices.map((p) => p[0]);
  const ys = profile.outer_vertices.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const pad = 0.06 * Math.max(x1 - x0, y1 - y0);
  const pts = profile.outer_vertices.map(([x, y]) => `${x},${-y}`).join(" ");
  return (
    <div className="flat" data-testid="flat-view">
      <svg viewBox={`${x0 - pad} ${-y1 - pad} ${x1 - x0 + 2 * pad} ${y1 - y0 + 2 * pad}`} width="100%" height="180">
        <polygon points={pts} fill="#eef2f7" stroke="#1d2330" strokeWidth={Math.max(x1 - x0, 1) / 400} />
        {profile.circles.map((c, i) => <circle key={i} cx={c.center[0]} cy={-c.center[1]} r={c.radius} fill="#fff" stroke="#1d2330" strokeWidth={Math.max(x1 - x0, 1) / 400} />)}
        {profile.bend_lines.map(([a, b], i) => <line key={i} x1={a[0]} y1={-a[1]} x2={b[0]} y2={-b[1]} stroke="#c0392b" strokeDasharray="6 3" strokeWidth={Math.max(x1 - x0, 1) / 300} />)}
      </svg>
      {flat && (
        <div className="muted" data-testid="flat-info">
          Blank {flat.blank_size_mm[0].toFixed(2)} × {flat.blank_size_mm[1].toFixed(2)} mm · BA {flat.bend_allowance_mm.toFixed(4)} · BD {flat.bend_deduction_mm.toFixed(4)} · recipe {flat.recipe.id} v{flat.recipe.version}
        </div>
      )}
    </div>
  );
}
