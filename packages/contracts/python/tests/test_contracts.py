import copy
import json
from pathlib import Path

import pytest

from shopforge_contracts.model import EditError, apply_operations, check_definition, dimension_diff, lock_report
from shopforge_contracts.schemas import schema_errors
from shopforge_contracts.units import UnitError, to_mm

ROOT = Path(__file__).resolve().parents[4]
UNITS = json.loads((ROOT / "fixtures/contracts/units_cases.json").read_text())
OPS = json.loads((ROOT / "fixtures/contracts/operation_cases.json").read_text())
PLATE = json.loads((ROOT / "fixtures/conveyor/plate_300x140/part_definition.json").read_text())


@pytest.mark.parametrize("case", UNITS["valid"], ids=lambda c: f"{c['value']}{c['unit']}")
def test_golden_lengths(case):
    assert abs(to_mm(case["value"], case["unit"]) - case["expected_mm"]) < 1e-9


@pytest.mark.parametrize("case", UNITS["invalid"], ids=lambda c: f"{c['value']}{c['unit']}")
def test_golden_invalid_lengths(case):
    with pytest.raises(UnitError):
        to_mm(case["value"], case["unit"])


def test_known_100mm_in_each_unit():
    assert to_mm(100, "mm") == 100 and to_mm(10, "cm") == 100 and to_mm(0.1, "m") == 100
    assert to_mm("3-15/16", "in") == 100.0125  # nearest sixteenth, not 100: exact conversion, no rounding to a "nice" value


@pytest.mark.parametrize("op", OPS["valid"], ids=lambda o: o["op"])
def test_golden_valid_operations(op):
    assert schema_errors("operation.v1.json", op) == []


@pytest.mark.parametrize("op", OPS["invalid"], ids=lambda o: o["op"])
def test_golden_invalid_operations(op):
    assert schema_errors("operation.v1.json", op)


def test_fixture_is_buildable():
    assert check_definition(PLATE) == []


def resize(size, unit="mm", axis="x", edge="-x"):
    return {"op": "resize_base", "feature_id": "base", "axis": axis, "size": {"value": size, "unit": unit}, "fixed_edge": edge}


def test_widen_to_360_keeps_holes():
    new, norm = apply_operations(PLATE, [resize(360)])
    base = new["features"][0]
    assert (base["x_min_mm"], base["width_mm"]) == (0, 360)
    assert [(h["x_mm"], h["y_mm"]) for h in new["features"][1:]] == [(25, 25), (275, 25), (25, 115), (275, 115)]
    assert all(r["held"] for r in lock_report(new))
    assert dimension_diff(PLATE, new) == [{"feature_id": "base", "field": "width_mm", "before_mm": 300, "after_mm": 360}]
    assert PLATE["features"][0]["width_mm"] == 300  # input untouched


def test_shrink_to_270_fails_for_right_holes():
    with pytest.raises(EditError) as e:
        apply_operations(PLATE, [resize(270)])
    out = [(x["code"], x["feature_id"]) for x in e.value.errors if x["code"] == "HOLE_OUTSIDE_BOUNDARY"]
    assert sorted(out) == [("HOLE_OUTSIDE_BOUNDARY", "hole.lr"), ("HOLE_OUTSIDE_BOUNDARY", "hole.ur")]


def test_fixed_plus_x_edge_grows_toward_minus_x():
    new, _ = apply_operations(PLATE, [resize(360, edge="+x")])
    base = new["features"][0]
    assert (base["x_min_mm"], base["width_mm"]) == (-60, 360)


def test_edge_must_bound_axis():
    with pytest.raises(EditError) as e:
        apply_operations(PLATE, [resize(360, axis="x", edge="-y")])
    assert e.value.errors[0]["code"] == "AMBIGUOUS_DIRECTION"


def test_inch_entry_normalizes():
    new, norm = apply_operations(PLATE, [resize("5-1/2", "in", axis="y", edge="-y")])
    assert norm[0]["normalized_mm"] == 139.7 and norm[0]["entered"] == {"value": "5-1/2", "unit": "in"}
    assert new["features"][0]["height_mm"] == 139.7


def test_locked_hole_cannot_move():
    op = {"op": "move_hole", "feature_id": "hole.ll", "x": {"value": 30, "unit": "mm"}, "y": {"value": 25, "unit": "mm"}}
    with pytest.raises(EditError) as e:
        apply_operations(PLATE, [op])
    assert e.value.errors[0]["code"] == "LOCKED_DIMENSION"


def test_unknown_feature_and_missing_reference_are_conflicts():
    with pytest.raises(EditError) as e:
        apply_operations(PLATE, [{"op": "set_hole_diameter", "feature_id": "hole.zz", "diameter": {"value": 8, "unit": "mm"}}])
    assert e.value.errors[0]["code"] == "UNKNOWN_FEATURE"
    broken = copy.deepcopy(PLATE)
    broken["features"] = [f for f in broken["features"] if f["id"] != "hole.ur"]
    assert any(x["code"] == "CONFLICT_MISSING_REFERENCE" for x in check_definition(broken))


def test_ligament_rule():
    with pytest.raises(EditError) as e:
        apply_operations(PLATE, [resize(282)])  # 2 mm between hole edge and plate edge < 3 mm rule
    assert {x["code"] for x in e.value.errors} == {"HOLE_LIGAMENT_TOO_SMALL"}


# ---------------------------------------------------------------- sheet metal (milestone 2)
PAN = json.loads((ROOT / "fixtures/conveyor/pan_400x250/part_definition.json").read_text())
RECIPES = {(r["id"], r["version"]): r for r in (json.loads(p.read_text()) for p in (ROOT / "fixtures/recipes").glob("*.json"))}
look = lambda i, v: RECIPES.get((i, v))


def test_pan_fixture_buildable_only_with_recipe():
    assert check_definition(PAN, look("synthetic-a36-2mm", 1)) == []
    assert [e["code"] for e in check_definition(PAN)] == ["RECIPE_UNAVAILABLE"]


def test_recipe_schema_golden():
    for r in RECIPES.values():
        assert schema_errors("bend_recipe.v1.json", r) == []
    bad = dict(RECIPES[("synthetic-a36-2mm", 1)]); bad.pop("k_factor")
    assert schema_errors("bend_recipe.v1.json", bad)


def test_hole_bend_interference():
    d = copy.deepcopy(PAN)
    d["constraints"] = []
    d["features"][5]["x_mm"] = 10  # hole edge 5 mm from the outside, 1 mm from the -x bend tangent (4 mm)
    codes = {(e["code"], e.get("edge")) for e in check_definition(d, look("synthetic-a36-2mm", 1))}
    assert ("HOLE_BEND_INTERFERENCE", "-x") in codes


def test_recipe_thickness_mismatch_and_short_flange():
    d = copy.deepcopy(PAN)
    d["material"]["thickness_mm"] = 3
    assert "RECIPE_MISMATCH" in {e["code"] for e in check_definition(d, look("synthetic-a36-2mm", 1))}
    with pytest.raises(EditError) as e:
        apply_operations(PAN, [{"op": "set_flange_height", "feature_id": "flange.px", "height": {"value": 7, "unit": "mm"}}], look)
    assert "FLANGE_TOO_SHORT" in {x["code"] for x in e.value.errors}


def test_set_bend_recipe_is_a_tracked_change():
    new, _ = apply_operations(PAN, [{"op": "set_bend_recipe", "feature_id": "base", "recipe_id": "synthetic-a36-2mm", "version": 2}], look)
    assert new["bend_recipe"] == {"id": "synthetic-a36-2mm", "version": 2}
    assert {"feature_id": "*", "field": "bend_recipe", "before": {"id": "synthetic-a36-2mm", "version": 1}, "after": {"id": "synthetic-a36-2mm", "version": 2}} in dimension_diff(PAN, new)
    with pytest.raises(EditError) as e:
        apply_operations(PAN, [{"op": "set_bend_recipe", "feature_id": "base", "recipe_id": "nope", "version": 1}], look)
    assert e.value.errors[0]["code"] == "RECIPE_UNAVAILABLE"


def test_flange_height_in_inches():
    new, norm = apply_operations(PAN, [{"op": "set_flange_height", "feature_id": "flange.px", "height": {"value": "2-1/4", "unit": "in"}}], look)
    assert norm[0]["normalized_mm"] == 57.15 and next(f for f in new["features"] if f["id"] == "flange.px")["height_mm"] == 57.15


# ---------------------------------------------------------------- milestone 3: capture manifest and media
def _visit_manifest(strip=True):
    import json as _json
    from pathlib import Path as _P
    from shopforge_contracts.capture import manifest_from_script
    from shopforge_contracts.media import strip_jpeg_metadata
    d = _P(__file__).resolve().parents[4] / "fixtures" / "captures" / "pan_visit_1"
    s = _json.loads((d / "script.json").read_text())
    files = {p["file"]: (strip_jpeg_metadata if strip else bytes)((d / p["file"]).read_bytes()) for p in s["photos"]}
    files["note_drain.wav"] = (d / "note_drain.wav").read_bytes()
    return s, manifest_from_script(s, files, job_id="00000000-0000-4000-8000-000000000001",
                                   capture_id="00000000-0000-4000-8000-000000000002", started_at="2026-12-10T15:00:00Z")


def test_capture_fixture_is_valid_and_normalizes_to_expected():
    from shopforge_contracts.capture import capture_problems, normalized_measurements
    s, (m, _) = _visit_manifest()
    assert capture_problems(m) == []
    got = {x["measurement_id"]: x["normalized_mm"] for x in normalized_measurements(m)}
    assert got == {k[:-3]: v for k, v in s["expected"].items()}


def test_capture_problems_catch_bad_references_and_lengths():
    from shopforge_contracts.capture import capture_problems
    _, (m, _) = _visit_manifest()
    m["notes"][0]["anchor"]["photo_id"] = "p9"
    m["measurements"][0]["entered_text"] = "1e3"
    m["blobs"].append(dict(m["blobs"][0]))
    codes = sorted(e["code"] for e in capture_problems(m))
    assert codes == ["BAD_REFERENCE", "DUPLICATE_ID", "INVALID_LENGTH"]


def test_strip_keeps_pixels_and_removes_gps():
    from pathlib import Path as _P
    from shopforge_contracts.media import jpeg_metadata, sniff_ok, strip_jpeg_metadata
    raw = (_P(__file__).resolve().parents[4] / "fixtures/captures/pan_visit_1/photo_mount_left.jpg").read_bytes()
    clean = strip_jpeg_metadata(raw)
    assert jpeg_metadata(raw)["gps"] and not jpeg_metadata(clean)["gps"]
    assert raw[raw.index(b"\xff\xda"):] == clean[clean.index(b"\xff\xda"):]
    assert strip_jpeg_metadata(clean) == clean and sniff_ok(clean, "image/jpeg") and not sniff_ok(clean, "audio/wav")


# ---------------------------------------------------------------- milestone 4: frames
def test_transform_golden_cases():
    import json as _json, math as _m
    from pathlib import Path as _P
    from shopforge_contracts.frames import apply, det3, from_col_major, session_from_job
    doc = _json.loads((_P(__file__).resolve().parents[4] / "fixtures/contracts/transform_cases.json").read_text())
    pts = doc["points_job_mm"]
    for case in doc["hand_cases"] + doc["composite_cases"]:
        sfj = session_from_job(from_col_major(case["session_from_image"]), from_col_major(case["marker_from_job"]))
        for k, want in case["points_session_m"].items():
            got = apply(sfj, pts[k])
            assert all(abs(g - w) < 1e-12 for g, w in zip(got, want)), (case["name"], k, got, want)
        a, b = apply(sfj, pts["origin"]), apply(sfj, pts["x100"])
        assert abs(_m.dist(a, b) - 0.1) < 1e-12                        # no 1000x error
        r = [[sfj[i][j] * 1000 for j in range(3)] for i in range(3)]
        assert abs(det3(r) - 1.0) < 1e-9                                 # no mirror
