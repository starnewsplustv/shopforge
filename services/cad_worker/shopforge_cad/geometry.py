"""Exact geometry from a part definition, plus kernel-level checks.

Coordinates: millimetres, right-handed, Z-up part frame; the part datum is
the origin. The plate occupies z in [0, thickness].
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from build123d import Align, Box, Cylinder, GeomType, Part, Pos, Rot

from shopforge_contracts.model import base_feature, holes
from shopforge_contracts.sheetmetal import bend_params, flanges, layout

TOL = 1e-6


@dataclass
class FaceTag:
    feature_id: str
    ref: str          # e.g. "top", "side:+x", "bore"
    label: str


@dataclass
class BuiltPart:
    part: Part
    face_tags: list[FaceTag]
    checks: list[dict] = field(default_factory=list)
    conflicts: list[dict] = field(default_factory=list)


def _box(x0, y0, z0, x1, y1, z1):
    return Pos(x0, y0, z0) * Box(x1 - x0, y1 - y0, z1 - z0, align=(Align.MIN, Align.MIN, Align.MIN))


def _bend(side: str, lay_f: dict, flat: tuple, r: float, t: float):
    """Quarter tube (inner radius r, outer r+t) joining the base to a flange on `side`."""
    s = r + t
    a, b = lay_f["span"]
    length = b - a
    tube = Cylinder(s, length) - Cylinder(r, length)  # axis along Z, centred
    if side in ("+x", "-x"):
        tube = Rot(90, 0, 0) * tube                      # axis along Y
        xc = flat[2] if side == "+x" else flat[0]
        tube = Pos(xc, (a + b) / 2, s) * tube
        quad = _box(xc, a, 0, xc + s, b, s) if side == "+x" else _box(xc - s, a, 0, xc, b, s)
    else:
        tube = Rot(0, 90, 0) * tube                      # axis along X
        yc = flat[3] if side == "+y" else flat[1]
        tube = Pos((a + b) / 2, yc, s) * tube
        quad = _box(a, yc, 0, b, yc + s, s) if side == "+y" else _box(a, yc - s, 0, b, yc, s)
    return tube & quad


def build_formed(defn: dict, recipe: dict) -> Part:
    base = base_feature(defn)
    bp = bend_params(recipe)
    t, r, s = bp.thickness, bp.inside_radius, bp.setback
    fl = flanges(defn)
    lay = layout(base, fl, bp)
    flat = lay["base_flat"]
    x0, y0, x1, y1 = lay["outside"]
    solid = _box(flat[0], flat[1], 0, flat[2], flat[3], t)
    for side, f in fl.items():
        lf = lay["flanges"][side]
        a, b = lf["span"]
        h = f["height_mm"]
        wall = {"+x": _box(x1 - t, a, s, x1, b, h), "-x": _box(x0, a, s, x0 + t, b, h),
                "+y": _box(a, y1 - t, s, b, y1, h), "-y": _box(a, y0, s, b, y0 + t, h)}[side]
        solid = solid + _bend(side, lf, flat, r, t) + wall
    for hole in holes(defn):
        solid = solid - Pos(hole["x_mm"], hole["y_mm"], t / 2) * Cylinder(hole["diameter_mm"] / 2, t * 3)
    return solid


def build_flat(defn: dict, recipe: dict):
    """Flat blank as a planar face at z=0 (bend zones unrolled with BA)."""
    from build123d import Circle, Rectangle
    base = base_feature(defn)
    bp = bend_params(recipe)
    lay = layout(base, flanges(defn), bp)
    rects = [lay["base_flat"]] + [r for f in lay["flanges"].values() for r in (f["flat_bend"], f["flat_flange"])]
    face = None
    for (a, b, c, d) in rects:
        rect = Pos((a + c) / 2, (b + d) / 2) * Rectangle(c - a, d - b)
        face = rect if face is None else face + rect
    for hole in holes(defn):
        face = face - Pos(hole["x_mm"], hole["y_mm"]) * Circle(hole["diameter_mm"] / 2)
    return face, lay


def build(defn: dict, recipe: dict | None = None) -> Part:
    if flanges(defn):
        return build_formed(defn, recipe)
    base = base_feature(defn)
    t = defn["material"]["thickness_mm"]
    solid = Pos(base["x_min_mm"], base["y_min_mm"], 0) * Box(
        base["width_mm"], base["height_mm"], t, align=(Align.MIN, Align.MIN, Align.MIN)
    )
    for h in holes(defn):
        solid = solid - Pos(h["x_mm"], h["y_mm"], t / 2) * Cylinder(h["diameter_mm"] / 2, t * 3)
    return solid


def _check(name: str, ok: bool, **detail) -> dict:
    return {"check": name, "passed": bool(ok), **detail}


def tag_faces(part: Part, defn: dict, recipe: dict | None = None) -> tuple[list[FaceTag], list[dict]]:
    """Map every kernel face to an application feature ID.

    Holes are matched by axis position and radius, never by face index. Bend
    and flange faces are matched by the region they lie in. A hole with zero or
    several matching faces is reported as a conflict.
    """
    base = base_feature(defn)
    t = defn["material"]["thickness_mm"]
    hs = holes(defn)
    fl = flanges(defn)
    lay = layout(base, fl, bend_params(recipe)) if fl else None
    tags: list[FaceTag] = []
    conflicts: list[dict] = []
    matches: dict[str, int] = {h["id"]: 0 for h in hs}
    e = 1e-6

    def flange_side(c) -> str | None:
        if not lay:
            return None
        fx0, fy0, fx1, fy1 = lay["base_flat"]
        for side, lf in lay["flanges"].items():
            a, b = lf["span"]
            if side == "+x" and c.X > fx1 + e and a - e <= c.Y <= b + e: return side
            if side == "-x" and c.X < fx0 - e and a - e <= c.Y <= b + e: return side
            if side == "+y" and c.Y > fy1 + e and a - e <= c.X <= b + e: return side
            if side == "-y" and c.Y < fy0 - e and a - e <= c.X <= b + e: return side
        return None

    for f in part.faces():
        bb = f.bounding_box()
        c = bb.center()
        if f.geom_type == GeomType.CYLINDER and abs(bb.min.Z) < e and abs(bb.max.Z - t) < e and abs(bb.size.X - bb.size.Y) < 1e-4:
            r = bb.size.X / 2
            hit = [h for h in hs if abs(h["x_mm"] - c.X) < 1e-4 and abs(h["y_mm"] - c.Y) < 1e-4 and abs(h["diameter_mm"] / 2 - r) < 1e-4]
            if len(hit) == 1:
                matches[hit[0]["id"]] += 1
                tags.append(FaceTag(hit[0]["id"], "bore", hit[0].get("label", hit[0]["id"])))
                continue
            if hit or not fl:
                conflicts.append({"code": "AMBIGUOUS_REFERENCE" if hit else "UNMAPPED_FACE", "message": f"cylindrical face at ({c.X:.3f}, {c.Y:.3f}) r={r:.3f} matched {len(hit)} holes"})
                tags.append(FaceTag("unmapped", "cylinder", "unmapped face"))
                continue
        side = flange_side(c)
        if side:
            fid = lay["flanges"][side]["id"]
            ref = "bend" if f.geom_type == GeomType.CYLINDER else "wall"
            tags.append(FaceTag(fid, ref, f"{side} flange {ref}"))
        elif f.geom_type == GeomType.PLANE:
            n = f.normal_at()
            if n.Z > 0.99:
                tags.append(FaceTag(base["id"], "top", "top face"))
            elif n.Z < -0.99:
                tags.append(FaceTag(base["id"], "bottom", "bottom face"))
            elif abs(n.X) > 0.99:
                tags.append(FaceTag(base["id"], "side:+x" if n.X > 0 else "side:-x", "+X edge" if n.X > 0 else "-X edge"))
            elif abs(n.Y) > 0.99:
                tags.append(FaceTag(base["id"], "side:+y" if n.Y > 0 else "side:-y", "+Y edge" if n.Y > 0 else "-Y edge"))
            else:
                tags.append(FaceTag("unmapped", "plane", "unmapped face"))
                conflicts.append({"code": "UNMAPPED_FACE", "message": f"planar face with normal {n}"})
        else:
            tags.append(FaceTag("unmapped", str(f.geom_type), "unmapped face"))
            conflicts.append({"code": "UNMAPPED_FACE", "message": f"unsupported face {f.geom_type} at {c}"})
    for hid, n in matches.items():
        if n != 1:
            conflicts.append({"code": "MISSING_REFERENCE" if n == 0 else "AMBIGUOUS_REFERENCE", "feature_id": hid, "message": f"{hid} resolved to {n} bore faces"})
    return tags, conflicts


def build_and_check(defn: dict, recipe: dict | None = None) -> BuiltPart:
    part = build(defn, recipe)
    base = base_feature(defn)
    t = defn["material"]["thickness_mm"]
    hs = holes(defn)
    fl = flanges(defn)
    checks = []
    checks.append(_check("single_solid", len(part.solids()) == 1, solids=len(part.solids())))
    checks.append(_check("kernel_valid", part.is_valid))
    bb = part.bounding_box()
    top_z = max([t] + [f["height_mm"] for f in fl.values()])
    exp = (base["x_min_mm"], base["y_min_mm"], 0.0, base["x_min_mm"] + base["width_mm"], base["y_min_mm"] + base["height_mm"], top_z)
    got = (bb.min.X, bb.min.Y, bb.min.Z, bb.max.X, bb.max.Y, bb.max.Z)
    checks.append(_check("bounding_box", all(abs(a - b) < TOL for a, b in zip(exp, got)), expected_mm=exp, actual_mm=[round(v, 9) for v in got]))
    hole_vol = sum(math.pi * (h["diameter_mm"] / 2) ** 2 * t for h in hs)
    if fl:
        bp = bend_params(recipe)
        lay = layout(base, fl, bp)
        fx0, fy0, fx1, fy1 = lay["base_flat"]
        exp_vol = (fx1 - fx0) * (fy1 - fy0) * t - hole_vol
        for side, f in fl.items():
            a, b = lay["flanges"][side]["span"]
            exp_vol += (math.pi / 4) * ((bp.setback) ** 2 - bp.inside_radius ** 2) * (b - a) + t * (f["height_mm"] - bp.setback) * (b - a)
    else:
        exp_vol = base["width_mm"] * base["height_mm"] * t - hole_vol
    checks.append(_check("volume", abs(part.volume - exp_vol) / exp_vol < 1e-7, expected_mm3=exp_vol, actual_mm3=part.volume))
    tags, conflicts = tag_faces(part, defn, recipe)
    if not fl:
        top = [f for f in part.faces() if f.geom_type == GeomType.PLANE and f.normal_at().Z > 0.99]
        checks.append(_check("top_face_contours", len(top) == 1 and len(top[0].inner_wires()) == len(hs), inner_wires=len(top[0].inner_wires()) if top else None, holes=len(hs)))
    else:
        bends = sum(1 for tg in tags if tg.ref == "bend")
        checks.append(_check("bend_faces", bends == 2 * len(fl), bend_faces=bends, flanges=len(fl)))
    checks.append(_check("feature_references_resolved", not conflicts, conflicts=len(conflicts)))
    return BuiltPart(part, tags, checks, conflicts)
