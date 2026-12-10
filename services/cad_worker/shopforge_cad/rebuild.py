"""One deterministic rebuild. Run as a bounded child process:

    python -m shopforge_cad.rebuild < request.json > result.json

Request: {"definition": {...}, "out_dir": "...", "label": "job/rev"}
Result:  {"status": "succeeded"|"failed", "checks": [...], "conflicts": [...],
          "errors": [...], "files": {kind: filename}, "selection_map": {...},
          "profile": {...}, "timings_ms": {...}}
"""
from __future__ import annotations

import json
import os
import sys
import time

from shopforge_contracts.model import check_definition


def run(req: dict) -> dict:
    t0 = time.perf_counter()
    defn, out = req["definition"], req["out_dir"]
    label = req.get("label", defn["part_id"])
    errors = check_definition(defn)
    if errors:
        return {"status": "failed", "errors": errors, "checks": [], "conflicts": [], "files": {}}
    from .exports import write_dxf, write_glb, write_step
    from .geometry import build_and_check
    t_import = time.perf_counter()
    bp = build_and_check(defn)
    t_kernel = time.perf_counter()
    failed = [c for c in bp.checks if not c["passed"]]
    if failed or bp.conflicts:
        return {"status": "failed", "errors": [{"code": "GEOMETRY_CHECK_FAILED", "message": f"{c['check']} failed", **c} for c in failed],
                "conflicts": bp.conflicts, "checks": bp.checks, "files": {}}
    os.makedirs(out, exist_ok=True)
    meta = {"label": label, "part_id": defn["part_id"], "units": "mm"}
    write_step(bp, os.path.join(out, "part.step"), label)
    t_step = time.perf_counter()
    prof = write_dxf(bp, os.path.join(out, "profile.dxf"), meta)
    t_dxf = time.perf_counter()
    sel = write_glb(bp, os.path.join(out, "display.glb"), meta)
    with open(os.path.join(out, "selection_map.json"), "w") as fh:
        json.dump(sel, fh, sort_keys=True, indent=1)
    t_glb = time.perf_counter()
    ms = lambda a, b: round((b - a) * 1000, 2)
    return {"status": "succeeded", "errors": [], "conflicts": [], "checks": bp.checks,
            "files": {"step": "part.step", "dxf": "profile.dxf", "glb": "display.glb", "selection_map": "selection_map.json"},
            "selection_map": sel,
            "profile": {"outer_vertices": prof["outer"], "circles": prof["circles"]},
            "timings_ms": {"import": ms(t0, t_import), "kernel_and_checks": ms(t_import, t_kernel), "step": ms(t_kernel, t_step),
                           "dxf": ms(t_step, t_dxf), "glb": ms(t_dxf, t_glb), "total_in_process": ms(t0, t_glb)}}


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
