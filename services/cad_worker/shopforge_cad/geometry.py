"""Exact geometry from a part definition, plus kernel-level checks.

Coordinates: millimetres, right-handed, Z-up part frame; the part datum is
the origin. The plate occupies z in [0, thickness].
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from build123d import Align, Box, Cylinder, GeomType, Part, Pos

from shopforge_contracts.model import base_feature, holes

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


def build(defn: dict) -> Part:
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


def tag_faces(part: Part, defn: dict) -> tuple[list[FaceTag], list[dict]]:
    """Map every kernel face to an application feature ID.

    Holes are matched by axis position and radius, never by face index. A hole
    with zero or several matching faces is reported as a conflict.
    """
    base = base_feature(defn)
    t = defn["material"]["thickness_mm"]
    hs = holes(defn)
    tags: list[FaceTag] = []
    conflicts: list[dict] = []
    matches: dict[str, int] = {h["id"]: 0 for h in hs}
    for f in part.faces():
        bb = f.bounding_box()
        if f.geom_type == GeomType.CYLINDER:
            cx, cy = (bb.min.X + bb.max.X) / 2, (bb.min.Y + bb.max.Y) / 2
            r = (bb.max.X - bb.min.X) / 2
            hit = [h for h in hs if abs(h["x_mm"] - cx) < 1e-4 and abs(h["y_mm"] - cy) < 1e-4 and abs(h["diameter_mm"] / 2 - r) < 1e-4]
            if len(hit) == 1:
                matches[hit[0]["id"]] += 1
                tags.append(FaceTag(hit[0]["id"], "bore", hit[0].get("label", hit[0]["id"])))
            else:
                conflicts.append({"code": "AMBIGUOUS_REFERENCE" if hit else "UNMAPPED_FACE", "message": f"cylindrical face at ({cx:.3f}, {cy:.3f}) r={r:.3f} matched {len(hit)} holes"})
                tags.append(FaceTag("unmapped", "cylinder", "unmapped face"))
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
            conflicts.append({"code": "UNMAPPED_FACE", "message": f"unsupported face type {f.geom_type}"})
    for hid, n in matches.items():
        if n != 1:
            conflicts.append({"code": "MISSING_REFERENCE" if n == 0 else "AMBIGUOUS_REFERENCE", "feature_id": hid, "message": f"{hid} resolved to {n} bore faces"})
    return tags, conflicts


def build_and_check(defn: dict) -> BuiltPart:
    part = build(defn)
    base = base_feature(defn)
    t = defn["material"]["thickness_mm"]
    hs = holes(defn)
    checks = []
    checks.append(_check("single_solid", len(part.solids()) == 1, solids=len(part.solids())))
    checks.append(_check("kernel_valid", part.is_valid))
    bb = part.bounding_box()
    exp = (base["x_min_mm"], base["y_min_mm"], 0.0, base["x_min_mm"] + base["width_mm"], base["y_min_mm"] + base["height_mm"], t)
    got = (bb.min.X, bb.min.Y, bb.min.Z, bb.max.X, bb.max.Y, bb.max.Z)
    checks.append(_check("bounding_box", all(abs(a - b) < TOL for a, b in zip(exp, got)), expected_mm=exp, actual_mm=[round(v, 9) for v in got]))
    exp_vol = base["width_mm"] * base["height_mm"] * t - sum(math.pi * (h["diameter_mm"] / 2) ** 2 * t for h in hs)
    checks.append(_check("volume", abs(part.volume - exp_vol) / exp_vol < 1e-7, expected_mm3=exp_vol, actual_mm3=part.volume))
    tags, conflicts = tag_faces(part, defn)
    top = [f for f in part.faces() if f.geom_type == GeomType.PLANE and f.normal_at().Z > 0.99]
    checks.append(_check("top_face_contours", len(top) == 1 and len(top[0].inner_wires()) == len(hs), inner_wires=len(top[0].inner_wires()) if top else None, holes=len(hs)))
    checks.append(_check("feature_references_resolved", not conflicts, conflicts=len(conflicts)))
    return BuiltPart(part, tags, checks, conflicts)
