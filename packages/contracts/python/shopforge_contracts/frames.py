"""Coordinate frames shared by CAD, browser and mobile AR.

Matrices are 4x4, column vectors (p' = M @ p), stored flat in COLUMN-MAJOR order (glTF, ARCore
Pose.toMatrix, Three.js Matrix4.elements all use column-major). Translations carry the unit of the
frame they map INTO.

Frames
  J  job frame: millimetres, right-handed, Z up. Part datum and all CAD values live here.
  M  marker frame: millimetres, origin at the marker centre, X to the marker's right, Y to the
     marker's top, Z out of the printed face (right-handed). Defined in job coordinates by
     T_marker_from_job, which is stored with the job when the origin is set.
  I  marker image frame as ARCore reports it (AugmentedImage.getCenterPose): metres, X right,
     Y out of the image (normal), Z toward the image bottom. I = Y_UP_M_FROM_Z_UP_MM @ M.
  S  AR session (world) frame: metres, Y up (gravity), right-handed. Changes every session.

  T_session_from_marker = T_session_from_image @ Y_UP_M_FROM_Z_UP_MM
  T_session_from_job    = T_session_from_marker @ T_marker_from_job

The same axis change is the glTF convention, so the display GLB (vertices = C @ p_job) is placed
in the session with model matrix T_session_from_job @ inv(C).
"""
from __future__ import annotations

import math

# (x, y, z) mm, Z up  ->  (x, z, -y) m, Y up
Y_UP_M_FROM_Z_UP_MM = [
    [0.001, 0.0, 0.0, 0.0],
    [0.0, 0.0, 0.001, 0.0],
    [0.0, -0.001, 0.0, 0.0],
    [0.0, 0.0, 0.0, 1.0],
]


def matmul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def apply(m, p):
    v = [p[0], p[1], p[2], 1.0]
    return [sum(m[i][k] * v[k] for k in range(4)) for i in range(3)]


def to_col_major(m) -> list[float]:
    return [m[r][c] for c in range(4) for r in range(4)]


def from_col_major(f) -> list[list[float]]:
    return [[f[c * 4 + r] for c in range(4)] for r in range(4)]


def rigid(rx_deg=0.0, ry_deg=0.0, rz_deg=0.0, t=(0.0, 0.0, 0.0)):
    """R = Rz @ Ry @ Rx, then translate."""
    def rx(a):
        c, s = math.cos(a), math.sin(a); return [[1, 0, 0], [0, c, -s], [0, s, c]]

    def ry(a):
        c, s = math.cos(a), math.sin(a); return [[c, 0, s], [0, 1, 0], [-s, 0, c]]

    def rz(a):
        c, s = math.cos(a), math.sin(a); return [[c, -s, 0], [s, c, 0], [0, 0, 1]]

    def mm3(a, b):
        return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    r = mm3(rz(math.radians(rz_deg)), mm3(ry(math.radians(ry_deg)), rx(math.radians(rx_deg))))
    return [r[0] + [t[0]], r[1] + [t[1]], r[2] + [t[2]], [0, 0, 0, 1]]


def session_from_job(session_from_image, marker_from_job):
    return matmul(matmul(session_from_image, Y_UP_M_FROM_Z_UP_MM), marker_from_job)


def det3(m) -> float:
    return (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
            + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
