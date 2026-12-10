import copy
import json
import math
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from shopforge_contracts.model import apply_operations
from shopforge_cad.exports import write_dxf, write_glb, write_step
from shopforge_cad.geometry import build_and_check
from shopforge_cad.runner import WarmRunner

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from verify_exports import verify  # noqa: E402

PLATE = json.loads((ROOT / "fixtures/conveyor/plate_300x140/part_definition.json").read_text())
HOLES = [(25, 25, 10), (275, 25, 10), (25, 115, 10), (275, 115, 10)]


def widened():
    return apply_operations(PLATE, [{"op": "resize_base", "feature_id": "base", "axis": "x", "size": {"value": 360, "unit": "mm"}, "fixed_edge": "-x"}])[0]


def export_all(defn, tmp_path):
    bp = build_and_check(defn)
    assert all(c["passed"] for c in bp.checks), bp.checks
    write_step(bp, tmp_path / "p.step", "test")
    write_dxf(bp, tmp_path / "p.dxf", {"label": "test"})
    sel = write_glb(bp, tmp_path / "p.glb", {"label": "test"})
    return bp, sel


def test_widened_plate_independent_readers(tmp_path):
    export_all(widened(), tmp_path)
    rep = verify(str(tmp_path / "p.step"), str(tmp_path / "p.dxf"), [0, 0, 0, 360, 140, 3], HOLES)
    assert rep["passed"], [c for c in rep["checks"] if not c["passed"]]


def test_kernel_reimport_of_step(tmp_path):
    """Second reader for STEP: reopen with OpenCascade and check volume and hole areas."""
    from build123d import GeomType, import_step
    export_all(widened(), tmp_path)
    shape = import_step(tmp_path / "p.step")
    bb = shape.bounding_box()
    assert [round(v, 6) for v in (bb.min.X, bb.min.Y, bb.min.Z, bb.max.X, bb.max.Y, bb.max.Z)] == [0, 0, 0, 360, 140, 3]
    assert math.isclose(shape.volume, (360 * 140 - 4 * math.pi * 25) * 3, rel_tol=1e-9)
    top = [f for f in shape.faces() if f.geom_type == GeomType.PLANE and f.normal_at().Z > 0.99][0]
    assert math.isclose(top.area, 360 * 140 - 4 * math.pi * 5 ** 2, rel_tol=1e-9)  # four pi*R^2 openings
    bores = [f for f in shape.faces() if f.geom_type == GeomType.CYLINDER]
    assert len(bores) == 4 and all(math.isclose(f.area, 2 * math.pi * 5 * 3, rel_tol=1e-9) for f in bores)


def test_verifier_catches_bad_files(tmp_path):
    export_all(widened(), tmp_path)
    dxf = (tmp_path / "p.dxf").read_text()
    # inch units
    (tmp_path / "inch.dxf").write_text(dxf.replace("$INSUNITS\n 70\n4", "$INSUNITS\n 70\n1"))
    bad = verify(None, str(tmp_path / "inch.dxf"), [0, 0, 0, 360, 140, 3], HOLES)
    assert not next(c for c in bad["checks"] if c["check"] == "dxf.insunits_mm")["passed"]
    # duplicate cut: copy one CIRCLE entity
    start = dxf.index("  0\nCIRCLE")
    end = dxf.index("  0\n", start + 5)
    (tmp_path / "dup.dxf").write_text(dxf[:end] + dxf[start:end] + dxf[end:])
    bad = verify(None, str(tmp_path / "dup.dxf"), [0, 0, 0, 360, 140, 3], HOLES)
    assert not next(c for c in bad["checks"] if c["check"] == "dxf.no_duplicate_cuts")["passed"]
    # duplicate cut: copy one LINE of the perimeter
    start = dxf.index("  0\nLINE")
    end = dxf.index("  0\n", start + 5)
    (tmp_path / "dupline.dxf").write_text(dxf[:end] + dxf[start:end] + dxf[end:])
    bad = verify(None, str(tmp_path / "dupline.dxf"), [0, 0, 0, 360, 140, 3], HOLES)
    assert not next(c for c in bad["checks"] if c["check"] == "dxf.one_closed_perimeter")["passed"]
    # wrong size
    bad = verify(str(tmp_path / "p.step"), None, [0, 0, 0, 300, 140, 3], HOLES)
    assert not bad["passed"]


def read_glb(path):
    data = Path(path).read_bytes()
    magic, ver, total = struct.unpack_from("<4sII", data, 0)
    jlen, _ = struct.unpack_from("<I4s", data, 12)
    js = json.loads(data[20:20 + jlen])
    blen, _ = struct.unpack_from("<I4s", data, 20 + jlen)
    binary = data[28 + jlen: 28 + jlen + blen]
    nodes = {}
    for node in js["nodes"]:
        prim = js["meshes"][node["mesh"]]["primitives"][0]
        acc = js["accessors"][prim["attributes"]["POSITION"]]
        bv = js["bufferViews"][acc["bufferView"]]
        pos = np.frombuffer(binary, dtype="<f4", count=acc["count"] * 3, offset=bv["byteOffset"]).reshape(-1, 3)
        nodes[node["extras"]["feature_id"] + ":" + node["extras"]["ref"]] = pos
    return js, nodes


def gltf_to_cad(p):
    # inverse of exports.cad_to_gltf: (x, y, z) m Y-up -> (x, -z, y) mm Z-up
    return np.stack([p[:, 0], -p[:, 2], p[:, 1]], axis=1) * 1000.0


def test_glb_frame_known_100mm_and_asymmetric_part(tmp_path):
    """A 100 mm plate with one off-centre hole: no mirroring, no 1000x error."""
    d = copy.deepcopy(PLATE)
    d["features"] = [{"id": "base", "type": "rectangular_base", "datum": "datum.part.origin", "x_min_mm": 0, "y_min_mm": 0, "width_mm": 100, "height_mm": 40},
                     {"id": "hole.a", "type": "circular_hole", "parent": "base", "datum": "datum.part.origin", "x_mm": 20, "y_mm": 30, "diameter_mm": 6}]
    d["constraints"] = []
    _, sel = export_all(d, tmp_path)
    js, nodes = read_glb(tmp_path / "p.glb")
    assert js["asset"]["version"] == "2.0"
    allp = gltf_to_cad(np.concatenate(list(nodes.values())))
    assert np.allclose(allp.min(axis=0), [0, 0, 0], atol=1e-3) and np.allclose(allp.max(axis=0), [100, 40, 3], atol=1e-3)
    bore = gltf_to_cad(nodes["hole.a:bore"])
    assert np.allclose((bore.min(axis=0) + bore.max(axis=0)) / 2, [20, 30, 1.5], atol=1e-3)  # hole stays lower-left/upper, not mirrored
    raw = np.concatenate(list(nodes.values()))
    assert np.isclose(raw[:, 0].max(), 0.1, atol=1e-6)  # metres in glTF
    assert {(n["feature_id"], n["ref"]) for n in sel["nodes"]} >= {("hole.a", "bore"), ("base", "top"), ("base", "side:+x")}


def test_selection_map_covers_all_features(tmp_path):
    _, sel = export_all(PLATE, tmp_path)
    fids = {n["feature_id"] for n in sel["nodes"]}
    assert fids == {"base", "hole.ll", "hole.lr", "hole.ul", "hole.ur"}
    assert "unmapped" not in fids


def test_rebuild_is_deterministic(tmp_path):
    r = WarmRunner(pool=1)
    try:
        a = r.run({"definition": PLATE, "out_dir": str(tmp_path / "a"), "label": "x"})
        b = r.run({"definition": PLATE, "out_dir": str(tmp_path / "b"), "label": "x"})
    finally:
        r.close()
    assert a["status"] == b["status"] == "succeeded"
    for f in ("part.step", "profile.dxf", "display.glb", "selection_map.json"):
        assert (tmp_path / "a" / f).read_bytes() == (tmp_path / "b" / f).read_bytes(), f


def test_runner_bounds_time_and_memory(tmp_path):
    r = WarmRunner(timeout_s=0.001, pool=1)
    try:
        assert r.run({"definition": PLATE, "out_dir": str(tmp_path / "t")})["errors"][0]["code"] == "REBUILD_TIMEOUT"
    finally:
        r.close()
    r = WarmRunner(mem_mb=150, pool=1)  # too small to import the kernel
    try:
        res = r.run({"definition": PLATE, "out_dir": str(tmp_path / "m")})
        assert res["status"] == "failed" and res["errors"][0]["code"] in ("WORKER_STARTUP_FAILED", "REBUILD_CRASHED")
    finally:
        r.close()


def test_dxf_second_reader_ezdxf_audit(tmp_path):
    """Second DXF reader: ezdxf loads the file and its auditor finds no errors."""
    import ezdxf
    export_all(widened(), tmp_path)
    doc = ezdxf.readfile(tmp_path / "p.dxf")
    assert doc.dxfversion == "AC1015" and doc.units == 4
    auditor = doc.audit()
    assert not auditor.has_errors, [str(e) for e in auditor.errors]
    msp = doc.modelspace()
    assert {e.dxftype() for e in msp} == {"LINE", "CIRCLE"}
    assert len(msp.query("LINE")) == 4 and len(msp.query("CIRCLE")) == 4
