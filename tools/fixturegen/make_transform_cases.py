"""Write fixtures/contracts/transform_cases.json: golden frame cases for every decoder.

Hand cases are written out by hand (not computed). Composite cases are computed here with the
reference implementation and then checked by the Python, TypeScript and Kotlin decoders.
"""
import json
from pathlib import Path

from shopforge_contracts.frames import Y_UP_M_FROM_Z_UP_MM, apply, rigid, session_from_job, to_col_major

ROOT = Path(__file__).resolve().parents[2]
# 100 x 40 x 3 asymmetric plate with an off-centre hole at (20, 30): a mirror or a 1000x error shows.
POINTS = {"origin": [0, 0, 0], "x100": [100, 0, 0], "y40": [0, 40, 0], "top_far": [100, 40, 3], "hole": [20, 30, 3]}

composites = []
for name, mfj, sfi in [
    ("marker_on_front_face", rigid(rx_deg=90, t=(-150, 0, -60)), rigid(ry_deg=30, t=(0.4, -0.2, -1.1))),
    ("marker_tilted_on_side", rigid(rx_deg=90, rz_deg=-90, ry_deg=7, t=(12.5, -300, 41)), rigid(rx_deg=-12, ry_deg=-140, rz_deg=4, t=(-1.25, 0.03, 2.6))),
]:
    sfj = session_from_job(sfi, mfj)
    composites.append({"name": name, "marker_from_job": to_col_major(mfj), "session_from_image": to_col_major(sfi),
                       "expected_session_from_job": to_col_major(sfj),
                       "points_session_m": {k: apply(sfj, p) for k, p in POINTS.items()}})

doc = {
    "description": "Golden frame cases. Matrices are column-major 4x4, column vectors. Job frame mm Z-up; ARCore image/session metres Y-up. See docs/conventions.md.",
    "y_up_m_from_z_up_mm": to_col_major(Y_UP_M_FROM_Z_UP_MM),
    "points_job_mm": POINTS,
    "hand_cases": [
        {"name": "identity marker and image: axis change only",
         "marker_from_job": to_col_major(rigid()), "session_from_image": to_col_major(rigid()),
         "points_session_m": {"x100": [0.1, 0, 0], "y40": [0, 0, -0.04], "top_far": [0.1, 0.003, -0.04], "hole": [0.02, 0.003, -0.03]}},
        {"name": "image 1 m in front of the camera origin, marker 50 mm right of the job datum",
         "marker_from_job": to_col_major(rigid(t=(-50, 0, 0))), "session_from_image": to_col_major(rigid(t=(0, 0, -1))),
         "points_session_m": {"origin": [-0.05, 0, -1], "x100": [0.05, 0, -1], "hole": [-0.03, 0.003, -1.03]}},
    ],
    "composite_cases": composites,
    "invariants": {"length_x100_m": 0.1, "det_rotation": 1.0},
}
out = ROOT / "fixtures/contracts/transform_cases.json"
out.write_text(json.dumps(doc, indent=1) + "\n")
print("wrote", out)
