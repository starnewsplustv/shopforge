// ShopForge viewer core: part state, sheet-metal layout and checks.
// Mirrors packages/contracts/python/shopforge_contracts/{sheetmetal,model}.py.
// No three.js here, so it runs in node for tests.
const SF = (() => {
  const SIDES = ["-x", "+x", "-y", "+y"];
  const EPS = 1e-9;
  const MM = { mm: 1, in: 25.4 };
  const PAT = /^\s*(-)?\s*(?:(\d+)(?:-|\s+)(\d+)\/(\d+)|(\d+)\/(\d+)|(\d+(?:\.\d*)?|\.\d+))\s*$/;

  function parseLen(text, unit) {
    const m = PAT.exec(String(text));
    if (!m) return null;
    let v;
    if (m[2] !== undefined) { if (+m[4] === 0) return null; v = +m[2] + m[3] / m[4]; }
    else if (m[5] !== undefined) { if (+m[6] === 0) return null; v = m[5] / m[6]; }
    else v = +m[7];
    v = (m[1] ? -1 : 1) * v * MM[unit];
    return Math.round(v * 1e9) / 1e9;
  }
  function fmt(mm, unit, dp) {
    const v = mm / MM[unit];
    const d = dp ?? (unit === "in" ? 4 : 3);
    return String(Number(v.toFixed(d)));
  }

  // part definition -> editable state
  function fromDefinition(def, recipe) {
    const base = def.features.find((f) => f.type === "rectangular_base");
    const locks = {};
    for (const c of def.constraints || []) if (c.type === "lock_position") locks[c.feature] = { x: c.x_mm, y: c.y_mm };
    const flanges = {};
    for (const s of SIDES) flanges[s] = { on: false, h: 50 };
    for (const f of def.features) if (f.type === "edge_flange") flanges[f.edge] = { on: true, h: f.height_mm };
    const t = def.material.thickness_mm;
    const rc = recipe && def.bend_recipe ? recipe : null;
    return {
      name: def.name, part_id: def.part_id, material: def.material.name, t,
      x0: base.x_min_mm, y0: base.y_min_mm, w: base.width_mm, h: base.height_mm,
      flanges,
      r: rc ? rc.inside_radius_mm : t, k: rc ? rc.k_factor ?? 0.44 : 0.44,
      recipe: rc ? { id: rc.id, version: rc.version } : null,
      holes: def.features.filter((f) => f.type === "circular_hole").map((f) => ({ id: f.id, label: f.label || f.id, x: f.x_mm, y: f.y_mm, d: f.diameter_mm, lock: locks[f.id] || null })),
      lig: def.rules?.min_hole_edge_ligament_mm ?? 3,
      toBend: def.rules?.min_hole_to_bend_mm ?? null,
      src: def,
    };
  }

  function bendParams(st) {
    const t = st.t, r = st.r, s = r + t;
    const ba = (Math.PI / 2) * (r + st.k * t);
    return { t, r, s, ba, bd: 2 * s - ba };
  }
  const activeFlanges = (st) => Object.fromEntries(SIDES.filter((s) => st.flanges[s].on).map((s) => [s, st.flanges[s]]));

  function layout(st) {
    const bp = bendParams(st), fl = activeFlanges(st), s = bp.s;
    const x0 = st.x0, y0 = st.y0, x1 = x0 + st.w, y1 = y0 + st.h;
    const flat = [x0 + (fl["-x"] ? s : 0), y0 + (fl["-y"] ? s : 0), x1 - (fl["+x"] ? s : 0), y1 - (fl["+y"] ? s : 0)];
    const out = { outside: [x0, y0, x1, y1], flat, flanges: {}, bp };
    for (const [side, f] of Object.entries(fl)) {
      const straight = f.h - s, ba = bp.ba;
      let span, bend, flange, line;
      if (side === "+x" || side === "-x") {
        span = [flat[1], flat[3]];
        if (side === "+x") { bend = [flat[2], span[0], flat[2] + ba, span[1]]; flange = [bend[2], span[0], bend[2] + straight, span[1]]; line = [[flat[2] + ba / 2, span[0]], [flat[2] + ba / 2, span[1]]]; }
        else { bend = [flat[0] - ba, span[0], flat[0], span[1]]; flange = [bend[0] - straight, span[0], bend[0], span[1]]; line = [[flat[0] - ba / 2, span[0]], [flat[0] - ba / 2, span[1]]]; }
      } else {
        span = [flat[0], flat[2]];
        if (side === "+y") { bend = [span[0], flat[3], span[1], flat[3] + ba]; flange = [span[0], bend[3], span[1], bend[3] + straight]; line = [[span[0], flat[3] + ba / 2], [span[1], flat[3] + ba / 2]]; }
        else { bend = [span[0], flat[1] - ba, span[1], flat[1]]; flange = [span[0], bend[1] - straight, span[1], bend[1]]; line = [[span[0], flat[1] - ba / 2], [span[1], flat[1] - ba / 2]]; }
      }
      out.flanges[side] = { h: f.h, span, straight, bend, flange, line };
    }
    return out;
  }

  function blank(lay) {
    const rects = [lay.flat, ...Object.values(lay.flanges).flatMap((f) => [f.bend, f.flange])];
    const ext = [Math.min(...rects.map((r) => r[0])), Math.min(...rects.map((r) => r[1])), Math.max(...rects.map((r) => r[2])), Math.max(...rects.map((r) => r[3]))];
    const area = rects.reduce((a, r) => a + (r[2] - r[0]) * (r[3] - r[1]), 0);
    // outline of the cross-shaped blank, counter-clockwise, duplicate points removed
    const [fx0, fy0, fx1, fy1] = lay.flat;
    const X0 = ext[0], Y0 = ext[1], X1 = ext[2], Y1 = ext[3];
    const raw = [[fx0, Y0], [fx1, Y0], [fx1, fy0], [X1, fy0], [X1, fy1], [fx1, fy1], [fx1, Y1], [fx0, Y1], [fx0, fy1], [X0, fy1], [X0, fy0], [fx0, fy0]];
    const pts = [];
    for (const p of raw) { const q = pts[pts.length - 1]; if (!q || Math.abs(q[0] - p[0]) > EPS || Math.abs(q[1] - p[1]) > EPS) pts.push(p); }
    while (pts.length > 1 && Math.abs(pts[0][0] - pts[pts.length - 1][0]) < EPS && Math.abs(pts[0][1] - pts[pts.length - 1][1]) < EPS) pts.pop();
    // drop collinear points
    const clean = pts.filter((p, i) => { const a = pts[(i - 1 + pts.length) % pts.length], b = pts[(i + 1) % pts.length]; return Math.abs((p[0] - a[0]) * (b[1] - a[1]) - (p[1] - a[1]) * (b[0] - a[0])) > EPS; });
    return { ext, size: [ext[2] - ext[0], ext[3] - ext[1]], area, outline: clean };
  }

  // checks: same codes as model.check_definition; plus `fatal` when the shape can't be drawn
  function check(st) {
    const out = [];
    const add = (code, msg, extra = {}) => out.push({ code, msg, ...extra });
    const fl = activeFlanges(st), any = Object.keys(fl).length > 0;
    if (!(st.t > 0) || st.t > 50) add("BAD_THICKNESS", "Thickness must be over 0 and at most 50 mm", { fatal: true });
    if (!(st.w > 0) || st.w > 3000) add("BAD_WIDTH", "Width must be over 0 and at most 3000 mm", { fatal: true });
    if (!(st.h > 0) || st.h > 3000) add("BAD_DEPTH", "Depth must be over 0 and at most 3000 mm", { fatal: true });
    if (out.length) return out;
    const lay = layout(st), bp = lay.bp;
    if (any) {
      if (!(st.r >= 0)) add("BAD_RADIUS", "Inside radius can't be negative", { fatal: true });
      if (!(st.k >= 0 && st.k <= 1)) add("BAD_K", "K-factor must be between 0 and 1", { fatal: true });
      for (const [side, f] of Object.entries(fl)) {
        if (!(f.h > 0) || f.h > 500) add("BAD_FLANGE", `${side.toUpperCase()} flange height must be over 0 and at most 500 mm`, { fatal: true, feature: "flange" + side });
        else if (f.h - bp.s < 2 * bp.t - EPS) add("FLANGE_TOO_SHORT", `${side.toUpperCase()} flange straight is ${(f.h - bp.s).toFixed(3)} mm, under 2 x thickness`, { feature: "flange" + side, fatal: f.h - bp.s <= EPS });
      }
      const [fx0, fy0, fx1, fy1] = lay.flat;
      if (fx1 - fx0 <= 0 || fy1 - fy0 <= 0) add("BASE_TOO_SMALL", "The bends leave no flat base", { fatal: true });
    }
    const [x0, y0, x1, y1] = lay.outside;
    const [fx0, fy0, fx1, fy1] = lay.flat;
    const lig = st.lig, toBend = st.toBend ?? 2 * st.t;
    for (const h of st.holes) {
      const r = h.d / 2;
      if (!(h.d > 0) || h.d > 500) { add("BAD_HOLE", `${h.label}: diameter must be over 0 and at most 500 mm`, { fatal: true, feature: h.id }); continue; }
      if (h.lock && (Math.abs(h.lock.x - h.x) > EPS || Math.abs(h.lock.y - h.y) > EPS)) add("LOCK_VIOLATED", `${h.label} is locked at (${+h.lock.x.toFixed(3)}, ${+h.lock.y.toFixed(3)})`, { feature: h.id });
      const m = { "-x": h.x - r - x0, "+x": x1 - (h.x + r), "-y": h.y - r - y0, "+y": y1 - (h.y + r) };
      const tm = { "-x": h.x - r - fx0, "+x": fx1 - (h.x + r), "-y": h.y - r - fy0, "+y": fy1 - (h.y + r) };
      for (const e of SIDES) {
        if (fl[e]) {
          if (tm[e] < toBend - EPS) add("HOLE_BEND_INTERFERENCE", `${h.label} is ${tm[e].toFixed(3)} mm from the ${e.toUpperCase()} bend; minimum ${toBend} mm`, { feature: h.id, fatal: tm[e] <= 0.01 });
          continue;
        }
        if (m[e] < -EPS || m[e] < 0.01) add("HOLE_OUTSIDE_BOUNDARY", `${h.label} runs past the ${e.toUpperCase()} edge`, { feature: h.id, fatal: true });
        else if (m[e] < lig - EPS) add("HOLE_LIGAMENT_TOO_SMALL", `${h.label} leaves ${m[e].toFixed(3)} mm to the ${e.toUpperCase()} edge; minimum ${lig} mm`, { feature: h.id });
      }
    }
    for (let i = 0; i < st.holes.length; i++) for (let j = i + 1; j < st.holes.length; j++) {
      const a = st.holes[i], b = st.holes[j];
      const gap = Math.hypot(a.x - b.x, a.y - b.y) - (a.d + b.d) / 2;
      if (gap < lig - EPS) add("HOLES_TOO_CLOSE", `${a.label} and ${b.label} leave ${gap.toFixed(3)} mm between them`, { feature: a.id, feature2: b.id, fatal: gap <= 0.01 });
    }
    return out;
  }

  function stats(st) {
    const lay = layout(st), bp = lay.bp, fl = lay.flanges;
    const holeA = st.holes.reduce((a, h) => a + Math.PI * (h.d / 2) ** 2, 0);
    const [fx0, fy0, fx1, fy1] = lay.flat;
    let vol = (fx1 - fx0) * (fy1 - fy0) * st.t - holeA * st.t;
    let top = st.t;
    for (const f of Object.values(fl)) {
      const len = f.span[1] - f.span[0];
      vol += (Math.PI / 4) * (bp.s ** 2 - bp.r ** 2) * len + st.t * (f.h - bp.s) * len;
      top = Math.max(top, f.h);
    }
    const b = blank(lay);
    return { size: [st.w, st.h, top], vol, massKg: (vol / 1e6) * 7.85, blank: b, blankAreaNet: b.area - holeA, bp, flanged: Object.keys(fl).length > 0, lay };
  }

  function toDefinition(st) {
    const src = st.src || {};
    const keep = (id) => (src.features || []).find((f) => f.id === id)?.source_measurements;
    const datum = (src.datums && src.datums[0]) || { id: "datum.part.origin", type: "point", x_mm: 0, y_mm: 0, z_mm: 0, label: "Part origin" };
    const base = { id: "base", type: "rectangular_base", datum: datum.id, x_min_mm: st.x0, y_min_mm: st.y0, width_mm: st.w, height_mm: st.h };
    if (keep("base")) base.source_measurements = keep("base");
    const feats = [base];
    const fid = { "-x": "flange.mx", "+x": "flange.px", "-y": "flange.my", "+y": "flange.py" };
    for (const s of SIDES) if (st.flanges[s].on) feats.push({ id: fid[s], type: "edge_flange", parent: "base", datum: datum.id, edge: s, height_mm: st.flanges[s].h, angle_deg: 90, direction: "up", corner: "open_relief" });
    for (const h of st.holes) { const f = { id: h.id, type: "circular_hole", parent: "base", datum: datum.id, x_mm: h.x, y_mm: h.y, diameter_mm: h.d, label: h.label }; if (keep(h.id)) f.source_measurements = keep(h.id); feats.push(f); }
    const oldC = Object.fromEntries((src.constraints || []).map((c) => [c.feature, c]));
    const cons = st.holes.filter((h) => h.lock).map((h) => { const c = { id: "lock." + h.id, type: "lock_position", feature: h.id, datum: datum.id, x_mm: h.lock.x, y_mm: h.lock.y }; if (oldC[h.id]?.source_measurements) c.source_measurements = oldC[h.id].source_measurements; return c; });
    const def = { schema: "shopforge.part_definition/1", units: "mm", frame: "right-handed-z-up", part_id: st.part_id, name: st.name, datums: src.datums || [datum], material: { name: st.material, thickness_mm: st.t }, features: feats, constraints: cons, rules: { min_hole_edge_ligament_mm: st.lig } };
    if (st.toBend != null) def.rules.min_hole_to_bend_mm = st.toBend;
    if (SIDES.some((s) => st.flanges[s].on)) def.bend_recipe = st.recipe || { id: "custom", version: 1 };
    return def;
  }

  return { SIDES, MM, parseLen, fmt, fromDefinition, bendParams, layout, blank, check, stats, toDefinition, activeFlanges };
})();
if (typeof module !== "undefined") module.exports = SF;
