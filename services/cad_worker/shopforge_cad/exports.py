"""Shop files and display mesh, all generated from one exact BuiltPart.

STEP: kernel export, mm, fixed header timestamp so identical inputs give
identical bytes.
DXF: 1:1 profile of the exact top face, written for any waterjet/laser CAM:
AutoCAD R2000 (AC1015, oldest version with $INSUNITS), $INSUNITS=4 (mm),
LINE / ARC / CIRCLE entities only (no polylines, splines, blocks or text),
every contour closed, nominal geometry with no kerf offset. Cut contours on
layer CUT; non-cut marks such as bend lines go on layer BEND (none for a flat plate).
GLB: one node per (feature_id, ref) group; node extras carry the feature ID.
glTF is Y-up metres, so CAD (x, y, z) mm -> glTF (x, z, -y) / 1000.
"""
from __future__ import annotations

import io
import json
import math
import re
import struct

import ezdxf
import numpy as np
from build123d import GeomType, export_step

from .geometry import BuiltPart

STEP_TIMESTAMP = "2000-01-01T00:00:00"
# Fixed timestamps/GUIDs keep DXF bytes identical for identical input (the CAD
# child also runs with PYTHONHASHSEED=0 for stable object order). Must be set
# before ezdxf.new().
ezdxf.options.write_fixed_meta_data_for_testing = True


def write_step(bp: BuiltPart, path: str, product_name: str) -> None:
    export_step(bp.part, path, timestamp=STEP_TIMESTAMP)
    text = open(path, encoding="latin-1").read()
    safe = re.sub(r"[^A-Za-z0-9 ._:/-]", "_", product_name)[:120]
    text = text.replace("FILE_NAME('Open CASCADE Shape Model'", f"FILE_NAME('{safe}'", 1)
    open(path, "w", encoding="latin-1", newline="\n").write(text)


def _chain(edges: list[tuple[tuple[float, float], tuple[float, float]]]) -> list[tuple[float, float]]:
    """Order line segments end-to-start into a closed vertex loop."""
    remaining = list(edges)
    a, b = remaining.pop(0)
    loop = [a, b]
    while remaining:
        cur = loop[-1]
        for i, (p, q) in enumerate(remaining):
            if math.dist(p, cur) < 1e-6:
                loop.append(q); remaining.pop(i); break
            if math.dist(q, cur) < 1e-6:
                loop.append(p); remaining.pop(i); break
        else:
            raise ValueError("outer profile is not a closed chain")
    if math.dist(loop[0], loop[-1]) < 1e-6:
        loop.pop()
    # merge collinear neighbours so each straight side is one LINE
    i = 0
    while len(loop) > 3 and i < len(loop):
        a, b, c = loop[i - 1], loop[i], loop[(i + 1) % len(loop)]
        if abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) < 1e-9:
            loop.pop(i)
        else:
            i += 1
    return loop


def _r(v: float) -> float:
    return round(v, 9) + 0.0


def profile(bp: BuiltPart, face=None) -> dict:
    """Extract the cut profile from a planar face: the flat blank if given, else the plate's top face."""
    if face is None:
        top = [f for f in bp.part.faces() if f.geom_type == GeomType.PLANE and f.normal_at().Z > 0.99]
        if len(top) != 1:
            raise ValueError(f"expected one top face, found {len(top)}")
        face = top[0]
    faces = face.faces()
    if len(faces) != 1:
        raise ValueError(f"flat blank is {len(faces)} pieces, expected 1")
    top = faces[0]
    segs = []
    for e in top.outer_wire().edges():
        if e.geom_type != GeomType.LINE:
            raise ValueError(f"unsupported outer edge {e.geom_type}")
        s, t = e.start_point(), e.end_point()
        segs.append(((_r(s.X), _r(s.Y)), (_r(t.X), _r(t.Y))))
    circles = []
    for w in top.inner_wires():
        es = w.edges()
        if not all(e.geom_type == GeomType.CIRCLE for e in es):
            raise ValueError("unsupported inner contour")
        c, r = es[0].arc_center, es[0].radius
        if not all(math.dist((e.arc_center.X, e.arc_center.Y), (c.X, c.Y)) < 1e-6 and abs(e.radius - r) < 1e-6 for e in es):
            raise ValueError("inner wire is not one circle")
        if abs(sum(e.length for e in es) - 2 * math.pi * r) > 1e-6:
            raise ValueError("inner wire is not a full circle")
        circles.append({"center": (_r(c.X), _r(c.Y)), "radius": _r(r)})
    circles.sort(key=lambda c: (c["center"][1], c["center"][0]))
    return {"outer": _chain(segs), "circles": circles}


def write_dxf(bp: BuiltPart, path: str, meta: dict, flat_face=None, bend_lines: list | None = None) -> dict:
    prof = profile(bp, flat_face)
    prof["bend_lines"] = [[[_r(a[0]), _r(a[1])], [_r(b[0]), _r(b[1])], note] for a, b, note in (bend_lines or [])]
    doc = ezdxf.new("R2000", setup=False)
    doc.units = ezdxf.units.MM
    doc.header["$INSUNITS"] = 4
    doc.header["$MEASUREMENT"] = 1
    doc.header["$LUNITS"] = 2
    for k, v in meta.items():
        doc.header.custom_vars.append(f"SHOPFORGE_{k.upper()}", str(v))
    doc.layers.add("CUT", color=7)
    doc.layers.add("BEND", color=1, linetype="CONTINUOUS")
    msp = doc.modelspace()
    loop = prof["outer"]
    for a, b in zip(loop, loop[1:] + loop[:1]):  # closed chain of LINEs
        msp.add_line(a, b, dxfattribs={"layer": "CUT"})
    for c in prof["circles"]:
        msp.add_circle(c["center"], c["radius"], dxfattribs={"layer": "CUT"})
    for a, b, _note in prof["bend_lines"]:  # bend centre lines: marks only, never cut
        msp.add_line(a, b, dxfattribs={"layer": "BEND"})
    doc.saveas(path)
    return prof


def cad_to_gltf(p) -> tuple[float, float, float]:
    return (p[0] / 1000.0, p[2] / 1000.0, -p[1] / 1000.0)


def write_glb(bp: BuiltPart, path: str, meta: dict, tolerance: float = 0.02) -> dict:
    groups: dict[tuple[str, str], dict] = {}
    for face, tag in zip(bp.part.faces(), bp.face_tags):
        verts, tris = face.tessellate(tolerance, 0.1)
        g = groups.setdefault((tag.feature_id, tag.ref), {"label": tag.label, "pos": [], "idx": []})
        off = len(g["pos"])
        g["pos"].extend(cad_to_gltf((v.X, v.Y, v.Z)) for v in verts)
        g["idx"].extend(i + off for tri in tris for i in tri)
    bin_buf = io.BytesIO()
    gltf = {"asset": {"version": "2.0", "generator": "shopforge-cad-worker"}, "scene": 0,
            "scenes": [{"nodes": []}], "nodes": [], "meshes": [], "accessors": [], "bufferViews": [], "buffers": [],
            "extras": {**meta, "frame": "glTF Y-up metres; CAD (x,y,z) mm -> (x, z, -y)/1000"}}
    selection = []
    for (fid, ref), g in sorted(groups.items()):
        pos = np.asarray(g["pos"], dtype="<f4")
        idx = np.asarray(g["idx"], dtype="<u4")
        accs = []
        for arr, target, comp, typ in ((pos, 34962, 5126, "VEC3"), (idx, 34963, 5125, "SCALAR")):
            while bin_buf.tell() % 4:
                bin_buf.write(b"\0")
            start = bin_buf.tell()
            bin_buf.write(arr.tobytes())
            gltf["bufferViews"].append({"buffer": 0, "byteOffset": start, "byteLength": arr.nbytes, "target": target})
            acc = {"bufferView": len(gltf["bufferViews"]) - 1, "componentType": comp, "count": int(arr.shape[0] if typ == "VEC3" else arr.size), "type": typ}
            if typ == "VEC3":
                acc["min"] = pos.min(axis=0).astype(float).tolist()
                acc["max"] = pos.max(axis=0).astype(float).tolist()
            gltf["accessors"].append(acc)
            accs.append(len(gltf["accessors"]) - 1)
        gltf["meshes"].append({"name": f"{fid}:{ref}", "primitives": [{"attributes": {"POSITION": accs[0]}, "indices": accs[1], "mode": 4}]})
        node = {"name": f"{fid}:{ref}", "mesh": len(gltf["meshes"]) - 1, "extras": {"feature_id": fid, "ref": ref, "label": g["label"]}}
        gltf["nodes"].append(node)
        gltf["scenes"][0]["nodes"].append(len(gltf["nodes"]) - 1)
        selection.append({"node": node["name"], "feature_id": fid, "ref": ref, "label": g["label"], "triangles": int(idx.size // 3)})
    while bin_buf.tell() % 4:
        bin_buf.write(b"\0")
    bin_bytes = bin_buf.getvalue()
    gltf["buffers"].append({"byteLength": len(bin_bytes)})
    js = json.dumps(gltf, separators=(",", ":"), sort_keys=True).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    total = 12 + 8 + len(js) + 8 + len(bin_bytes)
    with open(path, "wb") as fh:
        fh.write(struct.pack("<4sII", b"glTF", 2, total))
        fh.write(struct.pack("<I4s", len(js), b"JSON")); fh.write(js)
        fh.write(struct.pack("<I4s", len(bin_bytes), b"BIN\0")); fh.write(bin_bytes)
    return {"schema": "shopforge.selection_map/1", "nodes": selection}
