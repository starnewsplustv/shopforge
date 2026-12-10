"""One deterministic rebuild. Run as a bounded child process:

    python -m shopforge_cad.rebuild < request.json > result.json

Request: {"definition": {...}, "out_dir": "...", "label": "job/rev"}
Result:  {"status": "succeeded"|"failed", "checks": [...], "conflicts": [...],
          "errors": [...], "files": {kind: filename}, "selection_map": {...},
          "profile": {...}, "timings_ms": {...}}
"""
from __future__ import annotations

import json
import math
import os
import sys
import time

from shopforge_contracts.model import check_definition


def run(req: dict) -> dict:
    """Build one revision. Modes: "preview" (STEP, DXF, GLB, selection map) and
    "release" (STEP, DXF, PDF; the caller writes the manifest)."""
    t0 = time.perf_counter()
    defn, out = req["definition"], req["out_dir"]
    recipe = req.get("recipe")
    mode = req.get("mode", "preview")
    label = req.get("label", defn["part_id"])
    errors = check_definition(defn, recipe)
    if errors:
        return {"status": "failed", "errors": errors, "checks": [], "conflicts": [], "files": {}}
    from shopforge_contracts.sheetmetal import bend_params, blank_area, blank_extents, flanges
    from .exports import write_dxf, write_glb, write_step
    from .geometry import build_and_check, build_flat
    t_import = time.perf_counter()
    bp = build_and_check(defn, recipe)
    flat_face, bend_lines, flat_info = None, [], None
    if flanges(defn):
        flat_face, lay = build_flat(defn, recipe)
        bpar = bend_params(recipe)
        r = recipe["inside_radius_mm"]
        bend_lines = [(lf["bend_line"][0], lf["bend_line"][1], f"{lf['id']} UP 90 R{r:g}") for side, lf in sorted(lay["flanges"].items())]
        ext = blank_extents(lay)
        fb = flat_face.bounding_box()
        hole_area = sum(math.pi * (h["diameter_mm"] / 2) ** 2 for h in defn["features"] if h["type"] == "circular_hole")
        exp_area = blank_area(lay) - hole_area
        flat_info = {"blank_extents_mm": [round(v, 9) for v in ext], "blank_size_mm": [round(ext[2] - ext[0], 9), round(ext[3] - ext[1], 9)],
                     "bend_allowance_mm": bpar.allowance, "bend_deduction_mm": bpar.deduction, "setback_mm": bpar.setback,
                     "recipe": {"id": recipe["id"], "version": recipe["version"]}, "area_mm2": flat_face.area}
        bp.checks.append({"check": "flat_blank_extents", "passed": all(abs(a - b) < 1e-6 for a, b in zip((fb.min.X, fb.min.Y, fb.max.X, fb.max.Y), ext)),
                          "expected_mm": ext, "actual_mm": [fb.min.X, fb.min.Y, fb.max.X, fb.max.Y]})
        bp.checks.append({"check": "flat_blank_area", "passed": abs(flat_face.area - exp_area) < 1e-6 * exp_area, "expected_mm2": exp_area, "actual_mm2": flat_face.area})
        bp.checks.append({"check": "flat_single_piece", "passed": len(flat_face.faces()) == 1, "pieces": len(flat_face.faces())})
    t_kernel = time.perf_counter()
    failed = [c for c in bp.checks if not c["passed"]]
    if failed or bp.conflicts:
        return {"status": "failed", "errors": [{"code": "GEOMETRY_CHECK_FAILED", "message": f"{c['check']} failed", **c} for c in failed],
                "conflicts": bp.conflicts, "checks": bp.checks, "files": {}}
    os.makedirs(out, exist_ok=True)
    meta = {"label": label, "part_id": defn["part_id"], "units": "mm"}
    write_step(bp, os.path.join(out, "part.step"), label)
    t_step = time.perf_counter()
    prof = write_dxf(bp, os.path.join(out, "profile.dxf"), meta, flat_face, bend_lines)
    t_dxf = time.perf_counter()
    files = {"step": "part.step", "dxf": "profile.dxf"}
    sel = None
    if mode == "preview":
        sel = write_glb(bp, os.path.join(out, "display.glb"), meta)
        with open(os.path.join(out, "selection_map.json"), "w") as fh:
            json.dump(sel, fh, sort_keys=True, indent=1)
        files.update({"glb": "display.glb", "selection_map": "selection_map.json"})
    t_glb = time.perf_counter()
    if mode == "release":
        if req.get("inject_failure") == "pdf" and os.environ.get("SHOPFORGE_ALLOW_FAULT_INJECTION") == "1":
            raise RuntimeError("injected PDF export failure (test)")
        from .drawing import write_pdf
        write_pdf(os.path.join(out, "drawing.pdf"), defn, recipe, {"outer_vertices": prof["outer"], "circles": prof["circles"], "bend_lines": prof["bend_lines"]}, req.get("drawing_meta", {}))
        files["pdf"] = "drawing.pdf"
    t_pdf = time.perf_counter()
    ms = lambda a, b: round((b - a) * 1000, 2)
    return {"status": "succeeded", "errors": [], "conflicts": [], "checks": bp.checks, "files": files, "selection_map": sel,
            "profile": {"outer_vertices": prof["outer"], "circles": prof["circles"], "bend_lines": prof["bend_lines"]}, "flat": flat_info,
            "timings_ms": {"import": ms(t0, t_import), "kernel_and_checks": ms(t_import, t_kernel), "step": ms(t_kernel, t_step),
                           "dxf": ms(t_step, t_dxf), "glb": ms(t_dxf, t_glb), "pdf": ms(t_glb, t_pdf), "total_in_process": ms(t0, t_pdf)}}


def safe_run(req: dict) -> dict:
    try:
        return run(req)
    except Exception as exc:  # report, never hang the parent
        return {"status": "failed", "errors": [{"code": "KERNEL_EXCEPTION", "message": f"{type(exc).__name__}: {exc}"}], "checks": [], "conflicts": [], "files": {}}


def serve_one() -> None:
    """Warm single-use child: import the kernel, signal READY, run one job, exit."""
    import build123d  # noqa: F401  (pay the ~2 s import before a job arrives)
    from . import exports, geometry  # noqa: F401
    sys.stdout.write("READY\n"); sys.stdout.flush()
    line = sys.stdin.readline()
    if not line:
        return
    res = safe_run(json.loads(line))
    res.setdefault("timings_ms", {}).pop("import", None)
    sys.stdout.write(json.dumps(res) + "\n"); sys.stdout.flush()


def main() -> None:
    if "--serve-one" in sys.argv:
        serve_one()
        return
    json.dump(safe_run(json.load(sys.stdin)), sys.stdout)


if __name__ == "__main__":
    main()
