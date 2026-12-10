"""Straight 90 degree bends: setbacks, bend allowance, flange spans and the flat blank.

Conventions (see docs/conventions.md):
- Base width/height are OUTSIDE dimensions of the formed pan.
- Flange height is OUTSIDE: bottom face of the base to the flange top edge.
- Outside setback for 90 deg: OSSB = R + T (R = inside radius, T = thickness).
- Bend allowance: k_factor method  BA = (pi/2) * (R + K*T)
                  bend_deduction   BA = 2*OSSB - BD  (BD measured by the shop)
- Corner condition "open_relief": a flange's ends stop OSSB short of a
  neighbouring flanged edge, leaving an open square corner of OSSB x OSSB.
- Flat pattern keeps the base flat region at its formed X/Y coordinates, so
  holes in the base have the same coordinates flat and formed.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

SIDES = ("-x", "+x", "-y", "+y")


@dataclass(frozen=True)
class BendParams:
    thickness: float
    inside_radius: float
    setback: float          # OSSB = R + T
    allowance: float        # BA
    deduction: float        # BD = 2*OSSB - BA
    method: str


def bend_params(recipe: dict) -> BendParams:
    t, r = recipe["thickness_mm"], recipe["inside_radius_mm"]
    s = r + t
    if recipe["method"] == "k_factor":
        ba = math.pi / 2 * (r + recipe["k_factor"] * t)
    else:
        ba = 2 * s - recipe["bend_deduction_90_mm"]
    return BendParams(t, r, s, ba, 2 * s - ba, recipe["method"])


def flanges(defn: dict) -> dict[str, dict]:
    return {f["edge"]: f for f in defn["features"] if f["type"] == "edge_flange"}


def layout(base: dict, fl: dict[str, dict], bp: BendParams) -> dict:
    """Regions in the part frame (mm). Rectangles are (x0, y0, x1, y1)."""
    s = bp.setback
    x0, y0 = base["x_min_mm"], base["y_min_mm"]
    x1, y1 = x0 + base["width_mm"], y0 + base["height_mm"]
    flat = (x0 + (s if "-x" in fl else 0), y0 + (s if "-y" in fl else 0), x1 - (s if "+x" in fl else 0), y1 - (s if "+y" in fl else 0))
    out = {"outside": (x0, y0, x1, y1), "base_flat": flat, "flanges": {}}
    for side, f in fl.items():
        straight = f["height_mm"] - s  # flat length of the flange beyond the bend
        if side in ("-x", "+x"):
            span = (flat[1], flat[3])  # along Y, inset at flanged neighbours
            if side == "+x":
                bend = (flat[2], span[0], flat[2] + bp.allowance, span[1])
                flange = (bend[2], span[0], bend[2] + straight, span[1])
                line = ((flat[2] + bp.allowance / 2, span[0]), (flat[2] + bp.allowance / 2, span[1]))
            else:
                bend = (flat[0] - bp.allowance, span[0], flat[0], span[1])
                flange = (bend[0] - straight, span[0], bend[0], span[1])
                line = ((flat[0] - bp.allowance / 2, span[0]), (flat[0] - bp.allowance / 2, span[1]))
        else:
            span = (flat[0], flat[2])
            if side == "+y":
                bend = (span[0], flat[3], span[1], flat[3] + bp.allowance)
                flange = (span[0], bend[3], span[1], bend[3] + straight)
                line = ((span[0], flat[3] + bp.allowance / 2), (span[1], flat[3] + bp.allowance / 2))
            else:
                bend = (span[0], flat[1] - bp.allowance, span[1], flat[1])
                flange = (span[0], bend[1] - straight, span[1], bend[1])
                line = ((span[0], flat[1] - bp.allowance / 2), (span[1], flat[1] - bp.allowance / 2))
        out["flanges"][side] = {"id": f["id"], "span": span, "straight": straight, "flat_bend": bend, "flat_flange": flange, "bend_line": line}
    return out


def blank_extents(lay: dict) -> tuple[float, float, float, float]:
    rects = [lay["base_flat"]] + [r for f in lay["flanges"].values() for r in (f["flat_bend"], f["flat_flange"])]
    return (min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects))


def blank_area(lay: dict) -> float:
    rects = [lay["base_flat"]] + [r for f in lay["flanges"].values() for r in (f["flat_bend"], f["flat_flange"])]
    return sum((r[2] - r[0]) * (r[3] - r[1]) for r in rects)  # rectangles only touch along edges
