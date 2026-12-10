"""Dimensioned shop drawing (PDF) from the same profile and definition as the DXF/STEP.

Deterministic (reportlab invariant mode): identical inputs give identical bytes.
"""
from __future__ import annotations

from reportlab.lib.pagesizes import A3, landscape
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from shopforge_contracts.model import base_feature, holes
from shopforge_contracts.sheetmetal import bend_params, flanges

SCALES = [1, 2, 2.5, 5, 10, 20]


def _fmt(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _dim_h(c, x0, x1, y, text):
    c.line(x0, y, x1, y)
    for x in (x0, x1):
        c.line(x, y - 2 * mm, x, y + 2 * mm)
    c.drawCentredString((x0 + x1) / 2, y + 1.2 * mm, text)


def _dim_v(c, y0, y1, x, text):
    c.line(x, y0, x, y1)
    for y in (y0, y1):
        c.line(x - 2 * mm, y, x + 2 * mm, y)
    c.saveState(); c.translate(x - 1.2 * mm, (y0 + y1) / 2); c.rotate(90); c.drawCentredString(0, 0, text); c.restoreState()


def write_pdf(path: str, defn: dict, recipe: dict | None, prof: dict, meta: dict) -> None:
    W, H = landscape(A3)
    c = canvas.Canvas(path, pagesize=(W, H), invariant=1)
    c.setTitle(f"{defn['part_id']} r{meta.get('revision_number')}")
    c.setAuthor("ShopForge")
    margin = 12 * mm
    c.rect(margin, margin, W - 2 * margin, H - 2 * margin)
    if meta.get("synthetic", True):
        c.setFont("Helvetica-Bold", 13); c.setFillColorRGB(0.65, 0.35, 0)
        c.drawString(margin + 4 * mm, H - margin - 8 * mm, "SYNTHETIC DATA - NOT FOR PRODUCTION")
        c.setFillColorRGB(0, 0, 0)

    # ---------------- flat pattern view
    xs = [p[0] for p in prof["outer_vertices"]]; ys = [p[1] for p in prof["outer_vertices"]]
    bx0, by0, bx1, by1 = min(xs), min(ys), max(xs), max(ys)
    area_w, area_h = 205 * mm, 170 * mm
    scale = next(s for s in SCALES if (bx1 - bx0) * mm / s <= area_w and (by1 - by0) * mm / s <= area_h)
    ox, oy = margin + 25 * mm, H - margin - 30 * mm - area_h
    tx = lambda x: ox + (x - bx0) * mm / scale
    ty = lambda y: oy + (y - by0) * mm / scale
    c.setFont("Helvetica-Bold", 10)
    c.drawString(ox, oy + area_h + 8 * mm, f"FLAT PATTERN  scale 1:{_fmt(scale)}  (cut from the 1:1 DXF; do not scale this drawing)")
    c.setLineWidth(0.6)
    pts = prof["outer_vertices"]
    path_ = c.beginPath(); path_.moveTo(tx(pts[0][0]), ty(pts[0][1]))
    for p in pts[1:]:
        path_.lineTo(tx(p[0]), ty(p[1]))
    path_.close(); c.drawPath(path_)
    for h in prof["circles"]:
        (cx, cy), r = h["center"], h["radius"]
        c.circle(tx(cx), ty(cy), r * mm / scale)
        c.setLineWidth(0.2); c.line(tx(cx) - 2 * mm, ty(cy), tx(cx) + 2 * mm, ty(cy)); c.line(tx(cx), ty(cy) - 2 * mm, tx(cx), ty(cy) + 2 * mm); c.setLineWidth(0.6)
    c.setFont("Helvetica", 7)
    c.setDash(4, 2); c.setStrokeColorRGB(0.75, 0.1, 0.1)
    for a, b, note in prof.get("bend_lines", []):
        c.line(tx(a[0]), ty(a[1]), tx(b[0]), ty(b[1]))
        c.saveState(); c.setFillColorRGB(0.75, 0.1, 0.1)
        c.drawCentredString((tx(a[0]) + tx(b[0])) / 2 + (-4 * mm if a[0] == b[0] else 0), (ty(a[1]) + ty(b[1])) / 2 + 1.5 * mm, note)
        c.restoreState()
    c.setDash(); c.setStrokeColorRGB(0, 0, 0)
    c.setFont("Helvetica", 8); c.setLineWidth(0.3)
    _dim_h(c, tx(bx0), tx(bx1), ty(by0) - 10 * mm, f"{_fmt(bx1 - bx0)} blank")
    _dim_v(c, ty(by0), ty(by1), tx(bx0) - 10 * mm, f"{_fmt(by1 - by0)} blank")
    # datum marker
    c.setFont("Helvetica", 7)
    c.circle(tx(0), ty(0), 1.2 * mm, fill=1)
    c.drawString(tx(0) + 2 * mm, ty(0) - 4 * mm, "DATUM 0,0")

    # ---------------- tables (right column)
    col = W - margin - 140 * mm
    y = H - margin - 18 * mm
    def row(text, bold=False, size=8):
        nonlocal y
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size); c.drawString(col, y, text); y -= 4.6 * mm
    base = base_feature(defn)
    fl = flanges(defn)
    t = defn["material"]["thickness_mm"]
    row("FORMED DIMENSIONS (mm)", True, 10)
    row(f"Outside length X  {_fmt(base['width_mm'])}    Outside width Y  {_fmt(base['height_mm'])}")
    for side, f in sorted(fl.items()):
        row(f"Flange {f['id']} on {side} edge: outside height {_fmt(f['height_mm'])}, {f['angle_deg']} deg {f['direction'].upper()}, open relief corner")
    row(f"Thickness {_fmt(t)}" + (f"    Inside bend radius {_fmt(recipe['inside_radius_mm'])}" if fl else ""))
    row("Basis: base and flange dimensions are OUTSIDE (mold line); hole positions are centres from the datum.")
    y -= 2 * mm
    row("HOLES (from datum, on the base)", True, 10)
    row("ID              X          Y          DIA")
    for h in holes(defn):
        row(f"{h['id']:<14}{_fmt(h['x_mm']):>8}   {_fmt(h['y_mm']):>8}   {_fmt(h['diameter_mm']):>8}")
    if fl:
        bp = bend_params(recipe)
        y -= 2 * mm
        row("BENDS", True, 10)
        row(f"Recipe {recipe['id']} v{recipe['version']}  ({recipe['status']}), method {recipe['method']}"
            + (f", K = {recipe['k_factor']}" if recipe['method'] == 'k_factor' else f", BD(90) = {recipe['bend_deduction_90_mm']}"))
        row(f"BA = {bp.allowance:.4f}   BD = {bp.deduction:.4f}   OSSB = {bp.setback:.4f}   per 90 deg bend")
        row(f"Tooling: punch {recipe['tooling']['punch']}; die {recipe['tooling']['die']}")
        for a, b, note in prof.get("bend_lines", []):
            row(f"  {note}: line ({_fmt(a[0])}, {_fmt(a[1])}) to ({_fmt(b[0])}, {_fmt(b[1])})")
        # formed section along X
        y -= 4 * mm
        row("SECTION A-A (formed, through Y centre, looking +Y)", True, 9)
        sx = 110 * mm / max(base["width_mm"], 1)
        hmax = max(f["height_mm"] for f in fl.values())
        sy0 = y - hmax * sx - 4 * mm
        X0 = col
        c.setLineWidth(0.6)
        hx_m = fl.get("-x", {}).get("height_mm", t); hx_p = fl.get("+x", {}).get("height_mm", t)
        outer = [(0, hx_m), (0, 0), (base["width_mm"], 0), (base["width_mm"], hx_p)]
        inner = [(t, hx_m), (t, t), (base["width_mm"] - t, t), (base["width_mm"] - t, hx_p)]
        for poly in (outer, inner):
            pth = c.beginPath(); pth.moveTo(X0 + poly[0][0] * sx, sy0 + poly[0][1] * sx)
            for px, py in poly[1:]:
                pth.lineTo(X0 + px * sx, sy0 + py * sx)
            c.drawPath(pth)
        c.setFont("Helvetica", 7); c.setLineWidth(0.3)
        _dim_h(c, X0, X0 + base["width_mm"] * sx, sy0 - 6 * mm, f"{_fmt(base['width_mm'])} OUTSIDE")
        y = sy0 - 12 * mm

    # ---------------- title block
    tbw, tbh = 180 * mm, 52 * mm
    tx0, ty0 = W - margin - tbw, margin
    c.setLineWidth(0.8); c.rect(tx0, ty0, tbw, tbh)
    lines = [
        (f"{defn['name']}", True),
        (f"Part {defn['part_id']}    Job {meta.get('job_label', '')}", False),
        (f"Revision r{meta.get('revision_number')}  ({meta.get('revision_id', '')[:8]})    State: {meta.get('state', 'draft').upper()}", True),
        (f"Material {defn['material']['name']}, {_fmt(t)} mm" + (f"    Recipe {recipe['id']} v{recipe['version']}" if fl else ""), False),
        (f"Reviewed/approved by {meta.get('reviewer', '-')} on {meta.get('reviewed_at', '-')}", False),
        (f"Release {meta.get('release_id', '-')}    Units: millimetres    Third angle", False),
        (f"DXF sha256 {meta.get('dxf_sha256', '-')[:16]}   STEP sha256 {meta.get('step_sha256', '-')[:16]}", False),
        ("Fabrication is governed by verified measurements and this released revision only.", False),
    ]
    yy = ty0 + tbh - 7 * mm
    for text, bold in lines:
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 8.5 if bold else 7.5)
        c.drawString(tx0 + 3 * mm, yy, text[:120]); yy -= 5.8 * mm
    c.showPage()
    c.save()
