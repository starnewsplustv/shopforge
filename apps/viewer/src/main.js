import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

{
const FX = JSON.parse(document.getElementById("fixtures").textContent);
const PARTS = { plate: () => SF.fromDefinition(FX.plate, null), pan: () => SF.fromDefinition(FX.pan, FX.recipe) };
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const store = { get(k) { try { return JSON.parse(localStorage.getItem(k)); } catch { return null; } }, set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} } };
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

// ---------- state ----------
const saved = store.get("sf.viewer.v1") || {};
let partKey = PARTS[saved.part] || saved.part === "file" ? saved.part : "pan";
let unit = saved.unit === "in" ? "in" : "mm";
let st = (saved.states && saved.states[partKey]) ? revive(saved.states[partKey]) : fresh(partKey);
let mode = "formed", selected = null, showEdges = true, showDims = true, xray = false;
const undo = [], redo = [];

function fresh(key) { return key === "file" && saved.fileDef ? SF.fromDefinition(saved.fileDef.def, saved.fileDef.recipe) : PARTS[key === "file" ? "pan" : key](); }
function revive(o) { return o; }
function snap() { return JSON.stringify(st); }
function persist() {
  const s = store.get("sf.viewer.v1") || {};
  s.part = partKey; s.unit = unit; s.states = s.states || {}; s.states[partKey] = st;
  store.set("sf.viewer.v1", s);
}

// ---------- three ----------
THREE.Object3D.DEFAULT_UP.set(0, 0, 1);
const host = $("view");
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
host.prepend(renderer.domElement);
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0b2340);
const camera = new THREE.PerspectiveCamera(35, 1, 1, 50000);
camera.up.set(0, 0, 1);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.12;
controls.screenSpacePanning = true;
controls.touches = { ONE: THREE.TOUCH.ROTATE, TWO: THREE.TOUCH.DOLLY_PAN };
scene.add(new THREE.HemisphereLight(0xeaf4ff, 0x203040, 1.7));
const sun = new THREE.DirectionalLight(0xffffff, 2.2); sun.position.set(0.4, -0.7, 1); scene.add(sun);
const rim = new THREE.DirectionalLight(0x8fd3ff, 0.8); rim.position.set(-1, 0.6, 0.3); scene.add(rim);
const grid = new THREE.GridHelper(2000, 80, 0x2f5578, 0x173a5e);
grid.rotation.x = Math.PI / 2; grid.position.z = -0.05; scene.add(grid);
const axes = new THREE.AxesHelper(40); scene.add(axes);
const model = new THREE.Group(); scene.add(model);
const dimsGroup = new THREE.Group(); scene.add(dimsGroup);

const COL = { steel: 0xb9c6d3, bend: 0x9fb3c6, hole: 0xf2f6fa, locked: 0x8fd3ff, sel: 0xff5c8a, warn: 0xffb020, edge: 0x0a1a2c, flat: 0xc3ced9 };
const mat = (color, extra = {}) => new THREE.MeshStandardMaterial({ color, metalness: 0.35, roughness: 0.48, side: THREE.DoubleSide, transparent: xray, opacity: xray ? 0.38 : 1, depthWrite: !xray, ...extra });
const edgeMat = new THREE.LineBasicMaterial({ color: COL.edge, transparent: true, opacity: 0.55 });

function addMesh(geo, color, tag) {
  const m = new THREE.Mesh(geo, mat(color));
  m.userData = { ...tag, baseColor: color };
  model.add(m);
  if (showEdges) { const e = new THREE.LineSegments(new THREE.EdgesGeometry(geo, 25), edgeMat); e.userData.edge = true; m.add(e); }
  return m;
}
function rectShape(x0, y0, x1, y1) { const s = new THREE.Shape(); s.moveTo(x0, y0); s.lineTo(x1, y0); s.lineTo(x1, y1); s.lineTo(x0, y1); s.closePath(); return s; }
function holePaths(shape) { for (const h of st.holes) { const p = new THREE.Path(); p.absarc(h.x, h.y, h.d / 2, 0, Math.PI * 2, true); shape.holes.push(p); } }
const extrude = (shape, depth) => new THREE.ExtrudeGeometry(shape, { depth, bevelEnabled: false, curveSegments: 48 });

function bendGeo(side, f, lay) {
  const { r, s } = lay.bp, [a, b] = f.span, len = b - a, flat = lay.flat;
  const neg = side === "-x" || side === "-y";
  const shape = new THREE.Shape(), N = 16, pts = [];
  for (let i = 0; i <= N; i++) { const th = -Math.PI / 2 + (neg ? -1 : 1) * (Math.PI / 2) * (i / N); pts.push([s * Math.cos(th), s * Math.sin(th)]); }
  for (let i = N; i >= 0; i--) { const th = -Math.PI / 2 + (neg ? -1 : 1) * (Math.PI / 2) * (i / N); pts.push([r * Math.cos(th), r * Math.sin(th)]); }
  shape.moveTo(pts[0][0], pts[0][1]); for (const p of pts.slice(1)) shape.lineTo(p[0], p[1]); shape.closePath();
  const g = new THREE.ExtrudeGeometry(shape, { depth: len, bevelEnabled: false, curveSegments: 1 });
  const m = new THREE.Matrix4();
  if (side === "+x" || side === "-x") {
    const xc = side === "+x" ? flat[2] : flat[0];
    m.makeBasis(new THREE.Vector3(1, 0, 0), new THREE.Vector3(0, 0, 1), new THREE.Vector3(0, -1, 0)).setPosition(xc, b, s);
  } else {
    const yc = side === "+y" ? flat[3] : flat[1];
    m.makeBasis(new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, 0, 1), new THREE.Vector3(1, 0, 0)).setPosition(a, yc, s);
  }
  g.applyMatrix4(m);
  return g;
}
function boxGeo(x0, y0, z0, x1, y1, z1) { const g = new THREE.BoxGeometry(x1 - x0, y1 - y0, z1 - z0); g.translate((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2); return g; }

function holeMarks(zTop) {
  for (const h of st.holes) {
    const r = h.d / 2, tag = { feature: h.id, label: h.label, kind: "hole" };
    const bore = new THREE.CylinderGeometry(r * 0.998, r * 0.998, st.t, 48, 1, true); bore.rotateX(Math.PI / 2); bore.translate(h.x, h.y, zTop - st.t / 2);
    addMesh(bore, h.lock ? COL.locked : COL.hole, tag);
    const ring = new THREE.RingGeometry(r, r + Math.max(0.8, Math.min(3, r * 0.22)), 48); ring.translate(h.x, h.y, zTop + 0.04);
    const rm = new THREE.Mesh(ring, mat(h.lock ? COL.locked : COL.hole)); rm.userData = { ...tag, baseColor: h.lock ? COL.locked : COL.hole }; model.add(rm);
    const pick = new THREE.Mesh(new THREE.CircleGeometry(r + 2, 24).translate(h.x, h.y, zTop + 0.02), new THREE.MeshBasicMaterial({ visible: false })); pick.userData = { ...tag, pick: true }; model.add(pick);
  }
}

let lastGood = null, buildNote = "";
function rebuild(fit, quiet) {
  const issues = SF.check(st);
  const fatal = issues.filter((c) => c.fatal);
  buildNote = "";
  if (fatal.length) {
    buildNote = "The model is showing the last shape that could be drawn. Fix: " + fatal[0].msg + ".";
    if (lastGood) { paint(issues); (quiet ? renderInfo : renderUI)(issues); dirty = true; return; }
    st = JSON.parse(lastGood || JSON.stringify(PARTS[partKey === "file" ? "pan" : partKey]()));
  }
  for (const o of [...model.children]) { model.remove(o); o.traverse((c) => { c.geometry?.dispose(); }); }
  const lay = SF.layout(st), bp = lay.bp;
  if (mode === "flat") {
    const b = SF.blank(lay);
    const shape = new THREE.Shape(); shape.moveTo(...b.outline[0]); for (const p of b.outline.slice(1)) shape.lineTo(...p); shape.closePath();
    holePaths(shape);
    addMesh(extrude(shape, st.t), COL.flat, { feature: "base", label: "Flat blank", kind: "base" });
    holeMarks(st.t);
    const lines = [];
    for (const f of Object.values(lay.flanges)) {
      const [x0, y0, x1, y1] = f.bend;
      const zone = new THREE.Mesh(new THREE.PlaneGeometry(x1 - x0, y1 - y0).translate((x0 + x1) / 2, (y0 + y1) / 2, st.t + 0.03), new THREE.MeshBasicMaterial({ color: 0xff5c8a, transparent: true, opacity: 0.28, depthWrite: false, side: THREE.DoubleSide }));
      model.add(zone);
      lines.push(new THREE.Vector3(f.line[0][0], f.line[0][1], st.t + 0.06), new THREE.Vector3(f.line[1][0], f.line[1][1], st.t + 0.06));
    }
    if (lines.length) {
      const g = new THREE.BufferGeometry().setFromPoints(lines);
      const l = new THREE.LineSegments(g, new THREE.LineDashedMaterial({ color: 0xff5c8a, dashSize: 6, gapSize: 4 })); l.computeLineDistances(); model.add(l);
    }
  } else {
    const [fx0, fy0, fx1, fy1] = lay.flat;
    const base = rectShape(fx0, fy0, fx1, fy1); holePaths(base);
    addMesh(extrude(base, st.t), COL.steel, { feature: "base", label: "Base", kind: "base" });
    const [x0, y0, x1, y1] = lay.outside, t = st.t, s = bp.s;
    for (const [side, f] of Object.entries(lay.flanges)) {
      const tag = { feature: "flange" + side, label: side.toUpperCase() + " flange", kind: "flange" };
      if (bp.r >= 0 && s > 0) addMesh(bendGeo(side, f, lay), COL.bend, tag);
      const [a, b] = f.span, hh = f.h;
      const g = { "+x": [x1 - t, a, s, x1, b, hh], "-x": [x0, a, s, x0 + t, b, hh], "+y": [a, y1 - t, s, b, y1, hh], "-y": [a, y0, s, b, y0 + t, hh] }[side];
      addMesh(boxGeo(...g), COL.steel, tag);
    }
    holeMarks(st.t);
  }
  lastGood = JSON.stringify(st);
  drawDims(lay);
  paint(issues);
  (quiet ? renderInfo : renderUI)(issues);
  if (fit) fitView(fit === true ? "iso" : fit, !reduced && fit !== "now");
  dirty = true;
}

function paint(issues) {
  const bad = new Set(); for (const c of issues || SF.check(st)) { if (c.feature) bad.add(c.feature); if (c.feature2) bad.add(c.feature2); }
  model.traverse((o) => {
    if (!o.isMesh || o.userData.pick || o.userData.baseColor == null) return;
    const f = o.userData.feature;
    let c = o.userData.baseColor;
    if (bad.has(f)) c = COL.warn;
    if (f && f === selected) c = COL.sel;
    o.material.color.setHex(c);
    o.material.transparent = xray; o.material.opacity = xray ? 0.38 : 1; o.material.depthWrite = !xray; o.material.needsUpdate = true;
  });
  dirty = true;
}

// ---------- dimensions ----------
const labels = [];
function drawDims(lay) {
  for (const o of [...dimsGroup.children]) { dimsGroup.remove(o); o.geometry?.dispose(); }
  for (const l of labels) l.el.remove(); labels.length = 0;
  if (!showDims) return;
  let x0, y0, x1, y1, top;
  if (mode === "flat") { [x0, y0, x1, y1] = SF.blank(lay).ext; top = st.t; }
  else { [x0, y0, x1, y1] = lay.outside; top = Math.max(st.t, ...Object.values(lay.flanges).map((f) => f.h)); }
  const big = Math.max(x1 - x0, y1 - y0), off = big * 0.09, tick = big * 0.025;
  const pts = [];
  const seg = (a, b) => pts.push(new THREE.Vector3(...a), new THREE.Vector3(...b));
  const dim = (a, b, ext, text) => {
    seg(a, b);
    const n = new THREE.Vector3(...ext).multiplyScalar(tick);
    for (const p of [a, b]) seg([p[0] - n.x, p[1] - n.y, p[2] - n.z], [p[0] + n.x, p[1] + n.y, p[2] + n.z]);
    const el = document.createElement("div"); el.className = "dim"; el.textContent = text; $("labels").append(el);
    labels.push({ el, at: new THREE.Vector3((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2) });
  };
  const u = (v) => SF.fmt(v, unit, unit === "in" ? 3 : 1) + (unit === "in" ? " in" : "");
  dim([x0, y0 - off, 0], [x1, y0 - off, 0], [0, 1, 0], u(x1 - x0));
  dim([x1 + off, y0, 0], [x1 + off, y1, 0], [1, 0, 0], u(y1 - y0));
  if (top > st.t + 1e-6) dim([x1 + off, y0 - off, 0], [x1 + off, y0 - off, top], [1, -1, 0], u(top));
  const g = new THREE.BufferGeometry().setFromPoints(pts);
  dimsGroup.add(new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color: 0x8fd3ff })));
}
const v3 = new THREE.Vector3();
function placeLabels() {
  const w = host.clientWidth, h = host.clientHeight;
  for (const l of labels) {
    v3.copy(l.at).project(camera);
    const off = v3.z > 1 || Math.abs(v3.x) > 1.1 || Math.abs(v3.y) > 1.1;
    l.el.style.display = off ? "none" : "";
    l.el.style.transform = `translate(-50%,-50%) translate(${((v3.x + 1) / 2) * w}px,${((1 - v3.y) / 2) * h}px)`;
  }
}

// ---------- camera ----------
const DIRS = { iso: [0.55, -0.95, 0.8], top: [0, -0.002, 1], front: [0, -1, 0.04], side: [1, 0, 0.04], under: [0.4, -0.6, -0.7] };
let tween = null;
function fitView(dir = "iso", animate = true) {
  const box = new THREE.Box3().setFromObject(model);
  if (box.isEmpty()) return;
  const c = box.getCenter(new THREE.Vector3()), rad = box.getSize(new THREE.Vector3()).length() / 2;
  const fov = (camera.fov * Math.PI) / 180, fit = Math.max(rad / Math.sin(fov / 2), rad / Math.sin(Math.atan(Math.tan(fov / 2) * camera.aspect)));
  const d = new THREE.Vector3(...(DIRS[dir] || DIRS.iso)).normalize();
  const to = c.clone().addScaledVector(d, fit * 1.08);
  camera.near = Math.max(0.5, fit / 500); camera.far = fit * 40; camera.updateProjectionMatrix();
  if (!animate) { camera.position.copy(to); controls.target.copy(c); controls.update(); dirty = true; return; }
  tween = { t0: performance.now(), fromP: camera.position.clone(), fromT: controls.target.clone(), toP: to, toT: c };
}

// ---------- picking ----------
const ray = new THREE.Raycaster();
let down = null;
renderer.domElement.addEventListener("pointerdown", (e) => { down = { x: e.clientX, y: e.clientY }; });
renderer.domElement.addEventListener("pointerup", (e) => {
  if (!down || Math.hypot(e.clientX - down.x, e.clientY - down.y) > 6) return;
  const r = renderer.domElement.getBoundingClientRect();
  ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), camera);
  const hits = ray.intersectObject(model, true).filter((h) => h.object.isMesh && h.object.userData.feature);
  const hole = hits.find((h) => h.object.userData.kind === "hole");
  select((hole || hits[0])?.object.userData.feature || null, true);
});
function select(id, fromView) {
  selected = id; paint(); renderChip();
  document.querySelectorAll(".hrow").forEach((row) => row.classList.toggle("on", row.dataset.id === id));
  if (fromView && id) { const row = document.querySelector(`.hrow[data-id="${CSS.escape(id)}"]`); if (row) row.scrollIntoView({ block: "nearest", behavior: reduced ? "auto" : "smooth" }); }
}
function renderChip() {
  const chip = $("chip");
  if (!selected) { chip.hidden = true; return; }
  const h = st.holes.find((x) => x.id === selected);
  let text;
  if (h) text = `${h.label}: X ${SF.fmt(h.x, unit)}, Y ${SF.fmt(h.y, unit)}, diameter ${SF.fmt(h.d, unit)} ${unit}${h.lock ? " (locked)" : ""}`;
  else if (selected === "base") text = mode === "flat" ? "Flat blank" : `Base ${SF.fmt(st.w, unit)} x ${SF.fmt(st.h, unit)} x ${SF.fmt(st.t, unit)} ${unit}`;
  else { const side = selected.replace("flange", ""); text = `${side.toUpperCase()} flange, ${SF.fmt(st.flanges[side].h, unit)} ${unit} tall, 90 degree bend`; }
  chip.textContent = text; chip.hidden = false;
}

// ---------- loop ----------
let dirty = true;
function resize() {
  const w = host.clientWidth, h = host.clientHeight;
  if (!w || !h) return;
  renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix(); dirty = true;
}
new ResizeObserver(resize).observe(host);
controls.addEventListener("change", () => { dirty = true; });
function loop(now) {
  requestAnimationFrame(loop);
  if (tween) {
    const k = Math.min(1, (now - tween.t0) / 420), e = 1 - (1 - k) ** 3;
    camera.position.lerpVectors(tween.fromP, tween.toP, e); controls.target.lerpVectors(tween.fromT, tween.toT, e);
    if (k >= 1) tween = null; dirty = true;
  }
  controls.update();
  if (!dirty) return;
  dirty = false;
  renderer.render(scene, camera);
  placeLabels();
}

// ---------- UI ----------
const ui = $("panel");
function lenInput(key, val, label, extra = "") {
  return `<label class="f"><span>${esc(label)}</span><input inputmode="decimal" autocomplete="off" data-k="${key}" value="${esc(SF.fmt(val, unit))}" ${extra}><em>${unit}</em></label>`;
}
function renderUI(issues) {
  const S = SF.stats(st), flanged = S.flanged;
  const keep = document.activeElement?.dataset?.k;
  const rows = st.holes.map((h) => `<div class="hrow${h.id === selected ? " on" : ""}" data-id="${esc(h.id)}">
      <button class="hname" data-act="sel" data-id="${esc(h.id)}" aria-label="Select ${esc(h.label)}">${esc(h.label)}</button>
      ${lenInput("hx:" + h.id, h.x, "X")}${lenInput("hy:" + h.id, h.y, "Y")}${lenInput("hd:" + h.id, h.d, "Dia")}
      <div class="hbtn"><button data-act="lock" data-id="${esc(h.id)}" class="${h.lock ? "locked" : ""}" aria-pressed="${!!h.lock}">${h.lock ? "Locked" : "Lock"}</button>
      <button data-act="del" data-id="${esc(h.id)}" aria-label="Remove ${esc(h.label)}">Remove</button></div></div>`).join("");
  const fl = SF.SIDES.map((s) => `<div class="frow"><label class="tog"><input type="checkbox" data-flange="${s}" ${st.flanges[s].on ? "checked" : ""}><span>${s.toUpperCase()} edge</span></label>${lenInput("fh:" + s, st.flanges[s].h, "Height", st.flanges[s].on ? "" : "disabled")}</div>`).join("");
  const recipeEdited = st.recipe && FX.recipe && st.recipe.id === FX.recipe.id && (Math.abs(st.r - FX.recipe.inside_radius_mm) > 1e-9 || Math.abs(st.k - FX.recipe.k_factor) > 1e-9 || Math.abs(st.t - FX.recipe.thickness_mm) > 1e-9);
  ui.innerHTML = `
  <section><h2>Size</h2><div class="g3">${lenInput("w", st.w, "Width X")}${lenInput("h", st.h, "Depth Y")}${lenInput("t", st.t, "Thickness")}</div>
    <p class="note">${esc(st.material)}. Outside dimensions from the lower-left datum.</p></section>
  <section><h2>Bends</h2>${fl}
    <div class="g3">${lenInput("r", st.r, "Inside radius")}<label class="f"><span>K-factor</span><input inputmode="decimal" data-k="k" value="${esc(String(+st.k.toFixed(4)))}"><em></em></label></div>
    <p class="note">${flanged ? `90 degree bends, open corners. Recipe ${st.recipe ? esc(st.recipe.id + " v" + st.recipe.version) : "custom"}${recipeEdited ? ", edited here" : ""} (synthetic).` : "Tick an edge to fold a flange up."}</p></section>
  <section><h2>Holes <small>${st.holes.length}</small></h2>${rows || '<p class="note">No holes.</p>'}<button class="wide" data-act="add">Add hole</button></section>
  <section><h2>Checks</h2><div id="checksBox"></div></section>
  <section><h2>Numbers</h2><dl class="nums" id="numsBox"></dl></section>
  <section><h2>Part file</h2><p class="note">Copy the part definition to load these edits into ShopForge on the shop server. This page makes no cutting files.</p>
    <div class="row"><button data-act="copy">Copy part definition</button><label class="filebtn">Open part file<input type="file" id="file" accept=".json,application/json"></label></div><p class="note" id="copied" role="status"></p></section>`;
  renderInfo(issues);
  if (keep) { const el = ui.querySelector(`[data-k="${CSS.escape(keep)}"]`); if (el) { el.focus(); const n = el.value.length; try { el.setSelectionRange(n, n); } catch {} } }
}
function renderInfo(issues) {
  const S = SF.stats(st), b = S.blank;
  $("checksBox").innerHTML = issues.length ? `<ul class="checks">${issues.map((c) => `<li class="${c.fatal ? "bad" : "warn"}"><b>${c.fatal ? "Blocks" : "Fix"}</b>${esc(c.msg)}</li>`).join("")}</ul>` : '<p class="ok">All shop rules pass: hole edge distance, hole spacing, hole to bend, flange length, locked positions.</p>';
  $("numsBox").innerHTML = `<dt>Overall</dt><dd>${S.size.map((v) => SF.fmt(v, unit, 2)).join(" x ")} ${unit}</dd>
    <dt>Weight</dt><dd>${S.massKg.toFixed(2)} kg (${(S.massKg * 2.20462).toFixed(2)} lb), A36 steel</dd>
    ${S.flanged ? `<dt>Flat blank</dt><dd>${b.size.map((v) => SF.fmt(v, unit, 3)).join(" x ")} ${unit}</dd><dt>Blank area</dt><dd>${unit === "in" ? (S.blankAreaNet / 645.16).toFixed(2) + " sq in" : (S.blankAreaNet / 100).toFixed(1) + " sq cm"} after holes</dd><dt>Bend deduction</dt><dd>${SF.fmt(S.bp.bd, unit)} ${unit}</dd>` : ""}`;
  $("banner").textContent = buildNote; $("banner").hidden = !buildNote;
  const ok = !issues.length;
  $("status").textContent = ok ? "Checks pass" : `${issues.length} check${issues.length > 1 ? "s" : ""} to fix`;
  $("status").className = ok ? "pill good" : "pill warn";
  $("undo").disabled = !undo.length; $("redo").disabled = !redo.length;
  renderChip();
}

// live edits: apply on input without re-rendering the panel (keeps the caret), rebuild model
let before = null;
ui.addEventListener("focusin", (e) => { if (e.target.dataset?.k) before = snap(); });
ui.addEventListener("input", (e) => {
  const k = e.target.dataset?.k; if (!k) return;
  const v = k === "k" ? (/^\s*\d*\.?\d+\s*$/.test(e.target.value) ? +e.target.value : null) : SF.parseLen(e.target.value, unit);
  e.target.classList.toggle("bad", v == null);
  if (v == null) return;
  const [kind, id] = k.split(":");
  const h = id && st.holes.find((x) => x.id === id);
  if (kind === "hx") h.x = v; else if (kind === "hy") h.y = v; else if (kind === "hd") h.d = v;
  else if (kind === "fh") st.flanges[id].h = v;
  else st[kind] = v;
  rebuildSoft();
});
ui.addEventListener("change", (e) => {
  if (e.target.dataset?.k) {
    commit();
    const v = valueOf(e.target.dataset.k);
    if (v != null) { e.target.value = e.target.dataset.k === "k" ? String(+v.toFixed(4)) : SF.fmt(v, unit); e.target.classList.remove("bad"); }
    renderInfo(SF.check(st)); return;
  }
  if (e.target.dataset?.flange) { const b = snap(); st.flanges[e.target.dataset.flange].on = e.target.checked; push(b); rebuild(false); fitView(mode === "flat" ? "top" : "iso", !reduced); return; }
  if (e.target.id === "file") openFile(e.target.files[0]);
});
function valueOf(k) {
  const [kind, id] = k.split(":"), h = id && st.holes.find((x) => x.id === id);
  return kind === "hx" ? h?.x : kind === "hy" ? h?.y : kind === "hd" ? h?.d : kind === "fh" ? st.flanges[id].h : st[kind];
}
function rebuildSoft() { rebuild(false, true); }
function commit() { if (before && before !== snap()) { undo.push(before); redo.length = 0; } before = null; persist(); }
function push(b) { undo.push(b); redo.length = 0; persist(); }
ui.addEventListener("click", (e) => {
  const btn = e.target.closest("button"); if (!btn) return;
  const act = btn.dataset.act, id = btn.dataset.id;
  if (act === "sel") return select(selected === id ? null : id, false);
  if (act === "lock") { const b = snap(); const h = st.holes.find((x) => x.id === id); h.lock = h.lock ? null : { x: h.x, y: h.y }; push(b); rebuild(false); return; }
  if (act === "del") { const b = snap(); st.holes = st.holes.filter((x) => x.id !== id); if (selected === id) selected = null; push(b); rebuild(false); return; }
  if (act === "add") {
    const b = snap(); const lay = SF.layout(st); let n = 1; while (st.holes.some((x) => x.id === "hole.n" + n)) n++;
    st.holes.push({ id: "hole.n" + n, label: "New hole " + n, x: +((lay.flat[0] + lay.flat[2]) / 2).toFixed(3), y: +((lay.flat[1] + lay.flat[3]) / 2).toFixed(3), d: 10, lock: null });
    selected = "hole.n" + n; push(b); rebuild(false); select(selected, true); return;
  }
  if (act === "copy") {
    const text = JSON.stringify(SF.toDefinition(st), null, 2);
    Promise.resolve().then(() => navigator.clipboard.writeText(text)).then(() => { $("copied").textContent = "Copied. Paste it into a .json file or the ShopForge import."; }).catch(() => { $("copied").textContent = "Copy was blocked here. The text is shown below."; showJson(text); });
  }
});
function showJson(text) { const pre = document.createElement("pre"); pre.className = "json"; pre.textContent = text; $("copied").after(pre); }
function openFile(file) {
  if (!file) return;
  file.text().then((txt) => {
    const def = JSON.parse(txt);
    if (def.schema !== "shopforge.part_definition/1" || !Array.isArray(def.features)) throw new Error("not a ShopForge part definition");
    const recipe = def.bend_recipe ? { ...FX.recipe, id: def.bend_recipe.id, version: def.bend_recipe.version, thickness_mm: def.material.thickness_mm } : null;
    const s = store.get("sf.viewer.v1") || {}; s.fileDef = { def, recipe }; store.set("sf.viewer.v1", s); saved.fileDef = { def, recipe };
    partKey = "file"; ensureFileOption(def.name); $("part").value = "file";
    st = SF.fromDefinition(def, recipe); undo.length = redo.length = 0; selected = null; lastGood = null; persist(); rebuild(true);
  }).catch((err) => { $("copied").textContent = "That file didn't open: " + err.message; });
}
function ensureFileOption(name) {
  let o = $("part").querySelector('option[value="file"]');
  if (!o) { o = document.createElement("option"); o.value = "file"; $("part").append(o); }
  o.textContent = "Opened: " + (name || "part file").slice(0, 40);
}

// toolbar
$("part").addEventListener("change", (e) => {
  persist(); partKey = e.target.value;
  const s = store.get("sf.viewer.v1") || {};
  st = s.states?.[partKey] || fresh(partKey);
  undo.length = redo.length = 0; selected = null; lastGood = null; persist(); rebuild(true);
});
$("unit").addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; unit = b.dataset.u; syncSeg(); persist(); rebuild(false); });
$("mode").addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; mode = b.dataset.m; syncSeg(); rebuild(mode === "flat" ? "top" : "iso"); });
for (const bar of [$("views"), $("toggles")]) bar.addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.v) fitView(b.dataset.v, !reduced);
  if (b.dataset.t === "edges") { showEdges = !showEdges; b.setAttribute("aria-pressed", showEdges); rebuild(false); }
  if (b.dataset.t === "dims") { showDims = !showDims; b.setAttribute("aria-pressed", showDims); drawDims(SF.layout(st)); dirty = true; }
  if (b.dataset.t === "xray") { xray = !xray; b.setAttribute("aria-pressed", xray); paint(); }
});
$("undo").addEventListener("click", () => { if (!undo.length) return; redo.push(snap()); st = JSON.parse(undo.pop()); persist(); rebuild(false); });
$("redo").addEventListener("click", () => { if (!redo.length) return; undo.push(snap()); st = JSON.parse(redo.pop()); persist(); rebuild(false); });
$("reset").addEventListener("click", () => { const b = snap(); st = fresh(partKey); push(b); selected = null; rebuild(true); });
addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && !e.target.closest("input")) { e.preventDefault(); $(e.shiftKey ? "redo" : "undo").click(); }
  if (e.key === "Escape") select(null);
});
function syncSeg() {
  for (const b of $("unit").querySelectorAll("button")) b.setAttribute("aria-pressed", b.dataset.u === unit);
  for (const b of $("mode").querySelectorAll("button")) b.setAttribute("aria-pressed", b.dataset.m === mode);
}

// start
if (saved.fileDef) ensureFileOption(saved.fileDef.def?.name);
$("part").value = partKey;
syncSeg();
resize();
rebuild("now");
fitView("iso", false);
$("loading").remove();
requestAnimationFrame(loop);
window.__sf = { state: () => st, box: () => { const b = new THREE.Box3().setFromObject(model); return [b.min.x, b.min.y, b.min.z, b.max.x, b.max.y, b.max.z]; } };
}
