"""Formed pan and flat pattern, checked against hand calculations (bend-deduction form),
for every supported bend orientation, through the independent DXF/STEP reader."""
import copy
import hashlib
import json
import math
import sys
from pathlib import Path

import pytest

from shopforge_cad.rebuild import run

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from verify_exports import verify  # noqa: E402

PAN = json.loads((ROOT / "fixtures/conveyor/pan_400x250/part_definition.json").read_text())
R1 = json.loads((ROOT / "fixtures/recipes/synthetic-a36-2mm.v1.json").read_text())
RBD = json.loads((ROOT / "fixtures/recipes/synthetic-a36-2mm-bd.v1.json").read_text())
PAN_HOLES = [(40, 40, 10), (360, 40, 10), (40, 210, 10), (360, 210, 10)]


def hand(L, W, H, sides, recipe):
    """Independent hand calculation using outside setback and bend deduction."""
    T, R = recipe["thickness_mm"], recipe["inside_radius_mm"]
    ossb = R + T
    bd = recipe["bend_deduction_90_mm"] if recipe["method"] == "bend_deduction" else 2 * ossb - math.pi / 2 * (R + recipe["k_factor"] * T)
    ba = 2 * ossb - bd
    grow = H - bd                      # how far the blank reaches past the outside line on a flanged side
    x0 = -grow if "-x" in sides else 0
    x1 = L + grow if "+x" in sides else L
    y0 = -grow if "-y" in sides else 0
    y1 = W + grow if "+y" in sides else W
    notch = ossb + grow                # open-relief corner square where two flanged sides meet
    corners = sum(1 for a in ("-x", "+x") for b in ("-y", "+y") if a in sides and b in sides)
    area = (x1 - x0) * (y1 - y0) - corners * notch ** 2
    fy0, fy1 = (ossb if "-y" in sides else 0), W - (ossb if "+y" in sides else 0)
    fx0, fx1 = (ossb if "-x" in sides else 0), L - (ossb if "+x" in sides else 0)
    lines = []
    if "+x" in sides: lines.append([[L - ossb + ba / 2, fy0], [L - ossb + ba / 2, fy1]])
    if "-x" in sides: lines.append([[ossb - ba / 2, fy0], [ossb - ba / 2, fy1]])
    if "+y" in sides: lines.append([[fx0, W - ossb + ba / 2], [fx1, W - ossb + ba / 2]])
    if "-y" in sides: lines.append([[fx0, ossb - ba / 2], [fx1, ossb - ba / 2]])
    return [x0, y0, x1, y1], area, lines


def pan_with(sides, L=200.0, W=100.0, H=30.0, holes=((50, 50, 8),)):
    d = copy.deepcopy(PAN)
    d["features"] = [{"id": "base", "type": "rectangular_base", "datum": "datum.part.origin", "x_min_mm": 0, "y_min_mm": 0, "width_mm": L, "height_mm": W}]
    for s in sides:
        d["features"].append({"id": "flange." + s.replace("+", "p").replace("-", "m").replace("x", "x"), "type": "edge_flange", "parent": "base",
                              "datum": "datum.part.origin", "edge": s, "height_mm": H, "angle_deg": 90, "direction": "up"})
    for i, (x, y, dia) in enumerate(holes):
        d["features"].append({"id": f"hole.{i}", "type": "circular_hole", "parent": "base", "datum": "datum.part.origin", "x_mm": x, "y_mm": y, "diameter_mm": dia})
    d["constraints"] = []
    return d


def build(defn, recipe, tmp, mode="release"):
    res = run({"definition": defn, "recipe": recipe, "out_dir": str(tmp), "label": "t", "mode": mode, "drawing_meta": {"revision_number": 1}})
    assert res["status"] == "succeeded", res["errors"]
    return res


@pytest.mark.parametrize("side", ["-x", "+x", "-y", "+y"])
def test_each_bend_orientation_matches_hand_calc(side, tmp_path):
    d = pan_with([side])
    res = build(d, R1, tmp_path)
    blank, area, lines = hand(200, 100, 30, [side], R1)
    hole_area = math.pi * 4 ** 2
    rep = verify(str(tmp_path / "part.step"), str(tmp_path / "profile.dxf"), [0, 0, 0, 200, 100, 30], [(50, 50, 8)],
                 blank=blank, blank_area=area, bend_lines=lines)
    assert rep["passed"], [c for c in rep["checks"] if not c["passed"]]
    assert math.isclose(res["flat"]["area_mm2"], area - hole_area, rel_tol=1e-9)


def test_pan_400x250_flat_and_formed(tmp_path):
    res = build(PAN, R1, tmp_path)
    blank, area, lines = hand(400, 250, 50, ["-x", "+x", "-y", "+y"], R1)
    assert [round(v, 6) for v in blank] == [-46.523893, -46.523893, 446.523893, 296.523893]   # expected_blank.md
    assert round(blank[2] - blank[0], 4) == 493.0478 and round(area, 3) == 158928.297
    rep = verify(str(tmp_path / "part.step"), str(tmp_path / "profile.dxf"), [0, 0, 0, 400, 250, 50], PAN_HOLES,
                 blank=blank, blank_area=area, bend_lines=lines)
    assert rep["passed"], [c for c in rep["checks"] if not c["passed"]]
    assert all(c["passed"] for c in res["checks"])
    assert (tmp_path / "drawing.pdf").read_bytes().startswith(b"%PDF")


def test_bend_deduction_recipe(tmp_path):
    d = copy.deepcopy(PAN)
    d["bend_recipe"] = {"id": RBD["id"], "version": RBD["version"]}
    build(d, RBD, tmp_path)
    blank, area, lines = hand(400, 250, 50, ["-x", "+x", "-y", "+y"], RBD)
    assert math.isclose(blank[2] - blank[0], 400 + 100 - 7.2)
    rep = verify(None, str(tmp_path / "profile.dxf"), [0, 0, 0, 400, 250, 50], PAN_HOLES, blank=blank, blank_area=area, bend_lines=lines)
    assert rep["passed"], [c for c in rep["checks"] if not c["passed"]]


def test_formed_step_reimport(tmp_path):
    from build123d import import_step
    res = build(PAN, R1, tmp_path)
    shape = import_step(tmp_path / "part.step")
    bb = shape.bounding_box()
    assert [round(v, 6) for v in (bb.min.X, bb.min.Y, bb.min.Z, bb.max.X, bb.max.Y, bb.max.Z)] == [0, 0, 0, 400, 250, 50]
    vol = next(c for c in res["checks"] if c["check"] == "volume")
    assert math.isclose(shape.volume, vol["expected_mm3"], rel_tol=1e-7)


def test_release_files_deterministic(tmp_path):
    build(PAN, R1, tmp_path / "a")
    build(PAN, R1, tmp_path / "b")
    for f in ("part.step", "profile.dxf", "drawing.pdf"):
        assert hashlib.sha256((tmp_path / "a" / f).read_bytes()).hexdigest() == hashlib.sha256((tmp_path / "b" / f).read_bytes()).hexdigest(), f


def test_pan_selection_map_tags_flanges(tmp_path):
    res = build(PAN, R1, tmp_path, mode="preview")
    fids = {(n["feature_id"], n["ref"]) for n in res["selection_map"]["nodes"]}
    for f in ("flange.mx", "flange.px", "flange.my", "flange.py"):
        assert (f, "bend") in fids and (f, "wall") in fids
    assert {("hole.ll", "bore"), ("base", "top")} <= fids and not any(f == "unmapped" for f, _ in fids)
