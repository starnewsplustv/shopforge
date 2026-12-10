// Frame conventions shared with Python (shopforge_contracts.frames) and Kotlin (Frames.kt).
// Column-major 4x4, column vectors. Job frame: mm, Z up. ARCore image/session and glTF: metres, Y up.
import { Matrix4, Vector3 } from "three";

/** (x, y, z) mm Z-up -> (x, z, -y) m Y-up. */
export const yUpMFromZUpMm = (): Matrix4 => new Matrix4().fromArray([0.001, 0, 0, 0, 0, 0, -0.001, 0, 0, 0.001, 0, 0, 0, 0, 0, 1]);

/** T_session_from_job = T_session_from_image × C × T_marker_from_job */
export function sessionFromJob(sessionFromImage: number[], markerFromJob: number[]): Matrix4 {
  return new Matrix4().fromArray(sessionFromImage).multiply(yUpMFromZUpMm()).multiply(new Matrix4().fromArray(markerFromJob));
}

export const applyPoint = (m: Matrix4, p: number[]): number[] => new Vector3(p[0], p[1], p[2]).applyMatrix4(m).toArray();
