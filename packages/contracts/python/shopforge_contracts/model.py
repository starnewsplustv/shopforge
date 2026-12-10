"""Pure-data semantics of the part definition and edit operations.

The API runs these checks before queueing a rebuild so invalid edits fail fast;
the CAD worker runs them again and then verifies the exact geometry it built.
Nothing here computes geometry for fabrication: shop files come from the CAD
backend only.
"""
from __future__ import annotations

import copy
import math
from typing import Any

from .schemas import schema_errors
from .sheetmetal import SIDES, bend_params, flanges, layout
from .units import UnitError, length_to_mm

RecipeLookup = "Callable[[str, int], dict | None]"

EPS = 1e-9
DEFAULT_LIGAMENT_MM = 3.0


class EditError(Exception):
    def __init__(self, errors: list[dict]):
        super().__init__("; ".join(e["message"] for e in errors))
        self.errors = errors


def _err(code: str, message: str, **kw) -> dict:
    return {"code": code, "message": message, **kw}


def features_by_id(defn: dict) -> dict[str, dict]:
    return {f["id"]: f for f in defn["features"]}


def base_feature(defn: dict) -> dict:
    bases = [f for f in defn["features"] if f["type"] == "rectangular_base"]
    if len(bases) != 1:
        raise EditError([_err("UNSUPPORTED_COMBINATION", f"expected exactly one rectangular_base, found {len(bases)}")])
    return bases[0]


def holes(defn: dict) -> list[dict]:
    return [f for f in defn["features"] if f["type"] == "circular_hole"]


def locks(defn: dict) -> dict[str, dict]:
    return {c["feature"]: c for c in defn["constraints"] if c["type"] == "lock_position"}


def recipe_problems(defn: dict, recipe: dict | None) -> list[dict]:
    fl = [f for f in defn["features"] if f["type"] == "edge_flange"]
    if not fl:
        return []
    ref = defn.get("bend_recipe")
    if not ref:
        return [_err("RECIPE_REQUIRED", "a part with bends needs a bend recipe")]
    if recipe is None:
        return [_err("RECIPE_UNAVAILABLE", f"bend recipe {ref['id']} v{ref['version']} is not available")]
    errs = schema_errors("bend_recipe.v1.json", recipe)
    if errs:
        return errs
    if (recipe["id"], recipe["version"]) != (ref["id"], ref["version"]):
        return [_err("RECIPE_MISMATCH", "recipe does not match the reference")]
    out = []
    if abs(recipe["thickness_mm"] - defn["material"]["thickness_mm"]) > EPS:
        out.append(_err("RECIPE_MISMATCH", f"recipe is for {recipe['thickness_mm']} mm but the part is {defn['material']['thickness_mm']} mm"))
    for f in fl:
        if f["angle_deg"] not in recipe["supported_angles_deg"]:
            out.append(_err("UNSUPPORTED_ANGLE", f"{f['id']}: {f['angle_deg']} deg is not in the recipe's supported set", feature_id=f["id"]))
    return out


def check_definition(defn: dict, recipe: dict | None = None) -> list[dict]:
    """Return a list of problems. Empty list means the definition is buildable.

    recipe: the bend recipe body referenced by defn["bend_recipe"], if the part has bends.
    """
    errors = schema_errors("part_definition.v1.json", defn)
    if errors:
        return errors
    ids = [f["id"] for f in defn["features"]] + [d["id"] for d in defn["datums"]] + [c["id"] for c in defn["constraints"]]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        errors.append(_err("DUPLICATE_ID", f"duplicate ids: {sorted(dup)}"))
    datums = {d["id"] for d in defn["datums"]}
    feats = features_by_id(defn)
    try:
        base = base_feature(defn)
    except EditError as e:
        return errors + e.errors
    for f in defn["features"]:
        if f["datum"] not in datums:
            errors.append(_err("CONFLICT_MISSING_REFERENCE", f"{f['id']} references missing datum {f['datum']}", feature_id=f["id"]))
        if f["type"] in ("circular_hole", "edge_flange") and feats.get(f["parent"], {}).get("type") != "rectangular_base":
            errors.append(_err("CONFLICT_MISSING_REFERENCE", f"{f['id']} references missing parent {f['parent']}", feature_id=f["id"]))
    edges = [f["edge"] for f in defn["features"] if f["type"] == "edge_flange"]
    for e in {e for e in edges if edges.count(e) > 1}:
        errors.append(_err("DUPLICATE_FLANGE", f"more than one flange on the {e} edge"))
    rp = recipe_problems(defn, recipe)
    errors += rp
    fl = flanges(defn)
    lay = None
    if fl and not rp:
        bp = bend_params(recipe)
        lay = layout(base, fl, bp)
        for side, f in fl.items():
            straight = f["height_mm"] - bp.setback
            if straight < 2 * bp.thickness - EPS:
                errors.append(_err("FLANGE_TOO_SHORT", f"{f['id']} straight length {straight:.3f} mm is under 2 x thickness", feature_id=f["id"]))
        fx0, fy0, fx1, fy1 = lay["base_flat"]
        if fx1 - fx0 <= 0 or fy1 - fy0 <= 0:
            errors.append(_err("BASE_TOO_SMALL", "the bends leave no flat base"))
    for c in defn["constraints"]:
        f = feats.get(c["feature"])
        if f is None:
            errors.append(_err("CONFLICT_MISSING_REFERENCE", f"constraint {c['id']} references missing feature {c['feature']}", constraint_id=c["id"]))
            continue
        if c["datum"] not in datums:
            errors.append(_err("CONFLICT_MISSING_REFERENCE", f"constraint {c['id']} references missing datum {c['datum']}", constraint_id=c["id"]))
        if abs(f["x_mm"] - c["x_mm"]) > EPS or abs(f["y_mm"] - c["y_mm"]) > EPS:
            errors.append(_err("LOCK_VIOLATED", f"{f['id']} at ({f['x_mm']}, {f['y_mm']}) but locked at ({c['x_mm']}, {c['y_mm']})", feature_id=f["id"], constraint_id=c["id"]))
    lig = defn.get("rules", {}).get("min_hole_edge_ligament_mm", DEFAULT_LIGAMENT_MM)
    x0, y0 = base["x_min_mm"], base["y_min_mm"]
    x1, y1 = x0 + base["width_mm"], y0 + base["height_mm"]
    hs = holes(defn)
    to_bend = defn.get("rules", {}).get("min_hole_to_bend_mm", 2 * defn["material"]["thickness_mm"])
    for h in hs:
        r = h["diameter_mm"] / 2
        margins = {"-x": h["x_mm"] - r - x0, "+x": x1 - (h["x_mm"] + r), "-y": h["y_mm"] - r - y0, "+y": y1 - (h["y_mm"] + r)}
        for edge, m in margins.items():
            if lay is not None and edge in fl:
                fx0, fy0, fx1, fy1 = lay["base_flat"]
                tm = {"-x": h["x_mm"] - r - fx0, "+x": fx1 - (h["x_mm"] + r), "-y": h["y_mm"] - r - fy0, "+y": fy1 - (h["y_mm"] + r)}[edge]
                if tm < to_bend - EPS:
                    errors.append(_err("HOLE_BEND_INTERFERENCE", f"{h['id']} edge is {tm:.3f} mm from the {edge} bend tangent; rule minimum is {to_bend} mm",
                                       feature_id=h["id"], edge=edge, margin_mm=round(tm, 6)))
                continue
            if m < -EPS:
                errors.append(_err("HOLE_OUTSIDE_BOUNDARY", f"{h['id']} extends {(-m):.3f} mm past the {edge} edge of the base", feature_id=h["id"], edge=edge, margin_mm=round(m, 6)))
            elif m < lig - EPS:
                errors.append(_err("HOLE_LIGAMENT_TOO_SMALL", f"{h['id']} leaves {m:.3f} mm to the {edge} edge; rule minimum is {lig} mm", feature_id=h["id"], edge=edge, margin_mm=round(m, 6)))
    for i, a in enumerate(hs):
        for b in hs[i + 1:]:
            gap = math.hypot(a["x_mm"] - b["x_mm"], a["y_mm"] - b["y_mm"]) - (a["diameter_mm"] + b["diameter_mm"]) / 2
            if gap < lig - EPS:
                errors.append(_err("HOLES_TOO_CLOSE", f"{a['id']} and {b['id']} leave {gap:.3f} mm between them", feature_ids=[a["id"], b["id"]]))
    return errors


def apply_operations(defn: dict, operations: list[dict], recipe_lookup=None) -> tuple[dict, list[dict]]:
    """Apply typed operations to a copy of defn.

    Returns (new_definition, normalized_inputs). Raises EditError for invalid
    operations or a result that violates constraints.
    """
    new = copy.deepcopy(defn)
    normalized: list[dict] = []
    errors: list[dict] = []
    for i, op in enumerate(operations):
        se = schema_errors("operation.v1.json", op)
        if se:
            raise EditError([{**e, "operation_index": i} for e in se])
        feats = features_by_id(new)
        target = feats.get(op["feature_id"])
        if target is None:
            raise EditError([_err("UNKNOWN_FEATURE", f"operation {i} references unknown feature {op['feature_id']!r}", operation_index=i)])
        try:
            if op["op"] == "resize_base":
                if target["type"] != "rectangular_base":
                    raise EditError([_err("WRONG_FEATURE_TYPE", f"{op['feature_id']} is not a rectangular_base", operation_index=i)])
                axis, edge = op["axis"], op["fixed_edge"]
                if edge[1] != axis:
                    raise EditError([_err("AMBIGUOUS_DIRECTION", f"fixed_edge {edge} does not bound the {axis} axis; choose -{axis} or +{axis}", operation_index=i)])
                size = length_to_mm(op["size"])
                normalized.append({"operation_index": i, "field": "size", "entered": op["size"], "normalized_mm": size})
                if size <= 0:
                    raise EditError([_err("INVALID_LENGTH", "base size must be positive", operation_index=i)])
                key_min, key_len = ("x_min_mm", "width_mm") if axis == "x" else ("y_min_mm", "height_mm")
                if edge[0] == "+":
                    far = target[key_min] + target[key_len]
                    target[key_min] = round(far - size, 9)
                target[key_len] = size
            elif op["op"] == "set_hole_diameter":
                if target["type"] != "circular_hole":
                    raise EditError([_err("WRONG_FEATURE_TYPE", f"{op['feature_id']} is not a circular_hole", operation_index=i)])
                d = length_to_mm(op["diameter"])
                normalized.append({"operation_index": i, "field": "diameter", "entered": op["diameter"], "normalized_mm": d})
                if d <= 0:
                    raise EditError([_err("INVALID_LENGTH", "diameter must be positive", operation_index=i)])
                target["diameter_mm"] = d
            elif op["op"] == "move_hole":
                if target["type"] != "circular_hole":
                    raise EditError([_err("WRONG_FEATURE_TYPE", f"{op['feature_id']} is not a circular_hole", operation_index=i)])
                x, y = length_to_mm(op["x"]), length_to_mm(op["y"])
                normalized.append({"operation_index": i, "field": "x", "entered": op["x"], "normalized_mm": x})
                normalized.append({"operation_index": i, "field": "y", "entered": op["y"], "normalized_mm": y})
                if op["feature_id"] in locks(new):
                    raise EditError([_err("LOCKED_DIMENSION", f"{op['feature_id']} position is locked to its mounting datum; unlock it before moving", operation_index=i, feature_id=op["feature_id"])])
                target["x_mm"], target["y_mm"] = x, y
            elif op["op"] == "set_flange_height":
                if target["type"] != "edge_flange":
                    raise EditError([_err("WRONG_FEATURE_TYPE", f"{op['feature_id']} is not an edge_flange", operation_index=i)])
                h = length_to_mm(op["height"])
                normalized.append({"operation_index": i, "field": "height", "entered": op["height"], "normalized_mm": h})
                if h <= 0:
                    raise EditError([_err("INVALID_LENGTH", "flange height must be positive", operation_index=i)])
                target["height_mm"] = h
            elif op["op"] == "set_bend_recipe":
                if target["type"] != "rectangular_base":
                    raise EditError([_err("WRONG_FEATURE_TYPE", "set_bend_recipe targets the base feature", operation_index=i)])
                rec = recipe_lookup(op["recipe_id"], op["version"]) if recipe_lookup else None
                if rec is None:
                    raise EditError([_err("RECIPE_UNAVAILABLE", f"bend recipe {op['recipe_id']} v{op['version']} not found", operation_index=i)])
                new["bend_recipe"] = {"id": op["recipe_id"], "version": op["version"]}
                new["material"] = {"name": rec["material"], "thickness_mm": rec["thickness_mm"]}
        except UnitError as e:
            raise EditError([_err(e.code, str(e), operation_index=i)])
    ref = new.get("bend_recipe")
    rec = recipe_lookup(ref["id"], ref["version"]) if (ref and recipe_lookup) else None
    errors = check_definition(new, rec)
    if errors:
        raise EditError(errors)
    return new, normalized


def dimension_diff(before: dict, after: dict) -> list[dict]:
    out = []
    fb, fa = features_by_id(before), features_by_id(after)
    for fid in sorted(set(fb) | set(fa)):
        b, a = fb.get(fid), fa.get(fid)
        if b is None or a is None:
            out.append({"feature_id": fid, "field": "*", "before": None if b is None else "present", "after": None if a is None else "present"})
            continue
        for k in sorted(set(b) | set(a)):
            if k.endswith("_mm") and b.get(k) != a.get(k):
                out.append({"feature_id": fid, "field": k, "before_mm": b.get(k), "after_mm": a.get(k)})
    if before.get("bend_recipe") != after.get("bend_recipe"):
        out.append({"feature_id": "*", "field": "bend_recipe", "before": before.get("bend_recipe"), "after": after.get("bend_recipe")})
    if before["material"] != after["material"]:
        out.append({"feature_id": "*", "field": "material", "before": before["material"], "after": after["material"]})
    return out


def lock_report(defn: dict) -> list[dict]:
    feats = features_by_id(defn)
    rep = []
    for c in defn["constraints"]:
        f = feats.get(c["feature"])
        held = f is not None and abs(f["x_mm"] - c["x_mm"]) <= EPS and abs(f["y_mm"] - c["y_mm"]) <= EPS
        rep.append({"constraint_id": c["id"], "feature_id": c["feature"], "datum": c["datum"], "locked_x_mm": c["x_mm"], "locked_y_mm": c["y_mm"],
                    "actual_x_mm": None if f is None else f["x_mm"], "actual_y_mm": None if f is None else f["y_mm"], "held": held})
    return rep


def measurement_refs(defn: dict) -> list[str]:
    """Every source measurement the definition depends on (features and constraints)."""
    refs = {m for c in defn.get("constraints", []) for m in c.get("source_measurements", [])}
    refs |= {m for f in defn["features"] for m in f.get("source_measurements", [])}
    return sorted(refs)
