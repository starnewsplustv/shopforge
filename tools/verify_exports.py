#!/usr/bin/env python3
"""Independent STEP / DXF checker. Standard library only.

It does not import build123d, OpenCascade or ezdxf: it reads ISO 10303-21
entities and DXF group codes directly, so it can catch mistakes those
libraries would share with the writer.

    python3 tools/verify_exports.py --step part.step --dxf profile.dxf \
        --extents 0,0,0,360,140,3 --holes "25,25,10;275,25,10;25,115,10;275,115,10"

Prints a JSON report; exit code 1 if any check fails.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys

TOL = 1e-6


# ---------------------------------------------------------------- STEP
def _step_entities(text: str) -> dict[int, tuple[str, str]]:
    data = text.split("DATA;", 1)[1].rsplit("ENDSEC;", 1)[0]
    ents = {}
    for m in re.finditer(r"#(\d+)\s*=\s*(.*?);\s*(?=#\d+\s*=|$)", data, re.S):
        body = " ".join(m.group(2).split())
        name = body.split("(", 1)[0].strip() if not body.startswith("(") else "COMPLEX"
        ents[int(m.group(1))] = (name, body)
    return ents


def _args(body: str) -> str:
    return body[body.index("(") + 1: body.rindex(")")]


def _point(ents, ref: int) -> tuple[float, ...]:
    name, body = ents[ref]
    assert name == "CARTESIAN_POINT", name
    coords = re.search(r"\(\s*([-0-9.Ee+,\s]+)\)\s*\)?$", _args(body)).group(1)
    return tuple(float(c) for c in coords.split(","))


def _point_like(ents, ref: int) -> tuple[float, ...]:
    """CARTESIAN_POINT or DIRECTION coordinates."""
    name, body = ents[ref]
    coords = re.search(r"\(\s*([-0-9.Ee+,\s]+)\)\s*\)?$", _args(body)).group(1)
    return tuple(float(c) for c in coords.split(","))


def check_step(path: str) -> dict:
    text = open(path, encoding="latin-1").read()
    if not text.startswith("ISO-10303-21;"):
        return {"ok": False, "error": "not an ISO-10303-21 file"}
    ents = _step_entities(text)
    pts = []
    for name, body in ents.values():
        if name == "VERTEX_POINT":
            pts.append(_point(ents, int(re.search(r"#(\d+)", _args(body)).group(1))))
    mins = [min(p[i] for p in pts) for i in range(3)]
    maxs = [max(p[i] for p in pts) for i in range(3)]
    length_units = [b for n, b in ents.values() if n == "COMPLEX" and "LENGTH_UNIT" in b]
    mm = len(length_units) == 1 and "SI_UNIT(.MILLI.,.METRE.)" in length_units[0].replace(" ", "")
    def z_axis(ax_ref: int) -> bool:
        name, body = ents[ax_ref]
        if name != "AXIS2_PLACEMENT_3D":
            return False  # 2D placements belong to p-curves in parameter space
        refs = re.findall(r"#(\d+)", _args(body))
        d = _point_like(ents, int(refs[1]))
        return len(d) == 3 and abs(abs(d[2]) - 1) < 1e-9

    circles, cyl = [], []
    for name, body in ents.values():
        if name in ("CIRCLE", "CYLINDRICAL_SURFACE"):
            a = _args(body)
            refs = re.findall(r"#(\d+)", a)
            r = float(a.rsplit(",", 1)[1])
            if not z_axis(int(refs[0])):
                continue  # bend arcs and bend surfaces run along X or Y; holes run along Z
            if name == "CYLINDRICAL_SURFACE":
                cyl.append(r); continue
            c = _point(ents, int(re.findall(r"#(\d+)", _args(ents[int(refs[0])][1]))[0]))
            circles.append((round(c[0], 6), round(c[1], 6), round(r, 6)))
    cyl.sort()
    holes = sorted({(x, y, 2 * r) for x, y, r in circles})
    return {"ok": True, "extents_mm": mins + maxs, "length_unit_mm": mm, "solids": sum(1 for n, _ in ents.values() if n == "MANIFOLD_SOLID_BREP"),
            "cylindrical_surface_radii": cyl, "hole_circles_xy_d": holes, "circle_edges": len(circles), "entities": len(ents)}


# ---------------------------------------------------------------- DXF
def _dxf_pairs(path: str):
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    for i in range(0, len(lines) - 1, 2):
        yield int(lines[i].strip()), lines[i + 1].strip()


def check_dxf(path: str) -> dict:
    pairs = list(_dxf_pairs(path))
    header, section, ents = {}, None, []
    i = 0
    while i < len(pairs):
        code, val = pairs[i]
        if code == 0 and val == "SECTION":
            section = pairs[i + 1][1]; i += 2; continue
        if section == "HEADER" and code == 9:
            header[val] = pairs[i + 1][1]
        if section == "ENTITIES" and code == 0 and val not in ("ENDSEC",):
            ent = {"type": val, "codes": []}
            j = i + 1
            while pairs[j][0] != 0:
                ent["codes"].append(pairs[j]); j += 1
            ents.append(ent); i = j; continue
        i += 1
    out = {"acadver": header.get("$ACADVER"), "insunits": int(header.get("$INSUNITS", "0")), "measurement": header.get("$MEASUREMENT"), "entity_types": {}}
    circles, perimeters, other, lines = [], [], [], []
    for e in ents:
        out["entity_types"][e["type"]] = out["entity_types"].get(e["type"], 0) + 1
        d = {}
        for c, v in e["codes"]:
            d.setdefault(c, []).append(v)
        layer = d.get(8, ["0"])[0]
        if e["type"] == "CIRCLE":
            circles.append({"layer": layer, "x": float(d[10][0]), "y": float(d[20][0]), "r": float(d[40][0])})
        elif e["type"] == "LWPOLYLINE":
            vs = list(zip(map(float, d[10]), map(float, d[20])))
            perimeters.append({"layer": layer, "closed": bool(int(d.get(70, ["0"])[0]) & 1), "vertices": vs})
        elif e["type"] == "LINE":
            lines.append({"layer": layer, "a": (float(d[10][0]), float(d[20][0])), "b": (float(d[11][0]), float(d[21][0]))})
        else:
            other.append(e["type"])
    bend_lines = [ln for ln in lines if ln["layer"] == "BEND"]
    cut_lines = [ln for ln in lines if ln["layer"] != "BEND"]
    if cut_lines:
        perimeters.extend(_chain_lines(cut_lines))
    dup_circles = [(a, b) for k, a in enumerate(circles) for b in circles[k + 1:]
                   if abs(a["x"] - b["x"]) < TOL and abs(a["y"] - b["y"]) < TOL and abs(a["r"] - b["r"]) < TOL]
    def area(vs):
        return abs(sum(vs[k][0] * vs[(k + 1) % len(vs)][1] - vs[(k + 1) % len(vs)][0] * vs[k][1] for k in range(len(vs)))) / 2
    out.update({
        "circles": [{**c, "area_mm2": math.pi * c["r"] ** 2} for c in circles],
        "perimeters": [{"layer": p["layer"], "closed": p["closed"], "vertices": p["vertices"], "area_mm2": area(p["vertices"]),
                        "bbox": [min(v[0] for v in p["vertices"]), min(v[1] for v in p["vertices"]), max(v[0] for v in p["vertices"]), max(v[1] for v in p["vertices"])]}
                       for p in perimeters],
        "duplicate_circles": len(dup_circles),
        "duplicate_perimeter_vertices": sum(len(p["vertices"]) - len({(round(x, 6), round(y, 6)) for x, y in p["vertices"]}) for p in perimeters),
        "unexpected_entities": other,
        "bend_lines": [{"a": ln["a"], "b": ln["b"]} for ln in bend_lines],
    })
    return out


def _chain_lines(lines: list[dict]) -> list[dict]:
    """Join LINE entities end-to-start into loops. An open chain is reported with closed=False."""
    rest, loops = list(lines), []
    while rest:
        first = rest.pop(0)
        vs, layer = [first["a"], first["b"]], first["layer"]
        grew = True
        while grew:
            grew = False
            for i, ln in enumerate(rest):
                if math.dist(ln["a"], vs[-1]) < TOL:
                    vs.append(ln["b"]); rest.pop(i); grew = True; break
                if math.dist(ln["b"], vs[-1]) < TOL:
                    vs.append(ln["a"]); rest.pop(i); grew = True; break
        closed = math.dist(vs[0], vs[-1]) < TOL
        loops.append({"layer": layer, "closed": closed, "vertices": vs[:-1] if closed else vs})
    return loops


# ---------------------------------------------------------------- expectations
def verify(step: str | None, dxf: str | None, extents: list[float], holes: list[tuple[float, float, float]],
           blank: list[float] | None = None, blank_area: float | None = None, bend_lines: list | None = None) -> dict:
    """extents: formed/STEP extents. blank: flat DXF extents [x0,y0,x1,y1] (defaults to extents' XY).
    blank_area: expected outer area of the flat blank (defaults to the bounding rectangle).
    bend_lines: expected BEND-layer lines [[x0,y0],[x1,y1]] (defaults to none)."""
    checks = []
    def chk(name, ok, **detail):
        checks.append({"check": name, "passed": bool(ok), **detail})
    exp_holes = sorted((round(x, 6), round(y, 6), round(d, 6)) for x, y, d in holes)
    rep = {}
    if step:
        s = rep["step"] = check_step(step)
        chk("step.parsed", s["ok"])
        chk("step.length_unit_mm", s["length_unit_mm"])
        chk("step.single_solid", s["solids"] == 1, solids=s["solids"])
        chk("step.extents", all(abs(a - b) < TOL for a, b in zip(s["extents_mm"], extents)), expected=extents, actual=s["extents_mm"])
        chk("step.hole_circles", s["hole_circles_xy_d"] == exp_holes, expected=exp_holes, actual=s["hole_circles_xy_d"])
        chk("step.cylindrical_surfaces", len(s["cylindrical_surface_radii"]) == len(holes) and all(abs(r - d / 2) < TOL for r, (_, _, d) in zip(s["cylindrical_surface_radii"], sorted(holes, key=lambda h: h[2]))),
            radii=s["cylindrical_surface_radii"])
    if dxf:
        d = rep["dxf"] = check_dxf(dxf)
        chk("dxf.insunits_mm", d["insunits"] == 4, insunits=d["insunits"])
        chk("dxf.generic_cam_profile", d["acadver"] == "AC1015" and set(d["entity_types"]) <= {"LINE", "ARC", "CIRCLE"},
            acadver=d["acadver"], entity_types=d["entity_types"])
        chk("dxf.one_closed_perimeter", len(d["perimeters"]) == 1 and d["perimeters"][0]["closed"], perimeters=len(d["perimeters"]))
        if d["perimeters"]:
            p = d["perimeters"][0]
            exp_bb = blank or [extents[0], extents[1], extents[3], extents[4]]
            chk("dxf.perimeter_extents", all(abs(a - b) < TOL for a, b in zip(p["bbox"], exp_bb)), expected=exp_bb, actual=p["bbox"])
            exp_area = blank_area if blank_area is not None else (exp_bb[2] - exp_bb[0]) * (exp_bb[3] - exp_bb[1])
            chk("dxf.perimeter_area", abs(p["area_mm2"] - exp_area) < 1e-5, expected_mm2=exp_area, area_mm2=p["area_mm2"])
        got_b = sorted(tuple(sorted([tuple(round(v, 6) for v in l["a"]), tuple(round(v, 6) for v in l["b"])])) for l in d["bend_lines"])
        exp_b = sorted(tuple(sorted([tuple(round(v, 6) for v in a), tuple(round(v, 6) for v in b)])) for a, b in (bend_lines or []))
        chk("dxf.bend_lines_on_BEND_layer", got_b == exp_b, expected=exp_b, actual=got_b)
        got = sorted((round(c["x"], 6), round(c["y"], 6), round(2 * c["r"], 6)) for c in d["circles"])
        chk("dxf.hole_contours", got == exp_holes, expected=exp_holes, actual=got)
        chk("dxf.hole_areas_pi_r2", all(abs(c["area_mm2"] - math.pi * (dd / 2) ** 2) < 1e-9 for c, (_, _, dd) in zip(sorted(d["circles"], key=lambda c: (c["x"], c["y"])), sorted(holes))),
            areas_mm2=[round(c["area_mm2"], 6) for c in d["circles"]])
        chk("dxf.all_cuts_on_CUT_layer", all(c["layer"] == "CUT" for c in d["circles"]) and all(p["layer"] == "CUT" for p in d["perimeters"]))
        chk("dxf.contours_closed", all(p["closed"] for p in d["perimeters"]))
        chk("dxf.no_duplicate_cuts", d["duplicate_circles"] == 0 and d["duplicate_perimeter_vertices"] == 0 and not d["unexpected_entities"],
            duplicate_circles=d["duplicate_circles"], unexpected=d["unexpected_entities"])
    return {"passed": all(c["passed"] for c in checks), "checks": checks, "files": rep}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--step"); ap.add_argument("--dxf")
    ap.add_argument("--extents", required=True, help="xmin,ymin,zmin,xmax,ymax,zmax in mm")
    ap.add_argument("--holes", required=True, help="x,y,d;x,y,d;... in mm")
    ap.add_argument("--blank", help="flat DXF extents x0,y0,x1,y1 (sheet-metal parts)")
    ap.add_argument("--blank-area", type=float)
    ap.add_argument("--bend-lines", help="x0,y0,x1,y1;... expected BEND-layer lines")
    a = ap.parse_args(argv)
    ext = [float(v) for v in a.extents.split(",")]
    holes = [tuple(float(v) for v in h.split(",")) for h in a.holes.split(";") if h]
    blank = [float(v) for v in a.blank.split(",")] if a.blank else None
    bl = [[[float(v) for v in l.split(",")[:2]], [float(v) for v in l.split(",")[2:]]] for l in a.bend_lines.split(";")] if a.bend_lines else None
    res = verify(a.step, a.dxf, ext, holes, blank, a.blank_area, bl)
    print(json.dumps({"passed": res["passed"], "checks": res["checks"]}, indent=1))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
