import { describe, expect, it } from "vitest";
import { Matrix4, Object3D, Vector3 } from "three";
import cases from "../../../fixtures/contracts/transform_cases.json";
import { applyPoint, sessionFromJob, yUpMFromZUpMm } from "./frames";

describe("frame golden cases (same file as Python and Kotlin)", () => {
  it("axis-change matrix matches the fixture", () => {
    expect(yUpMFromZUpMm().toArray()).toEqual(cases.y_up_m_from_z_up_mm);
  });
  for (const c of [...cases.hand_cases, ...cases.composite_cases]) {
    it(c.name, () => {
      const m = sessionFromJob(c.session_from_image, c.marker_from_job);
      for (const [k, want] of Object.entries(c.points_session_m)) {
        const got = applyPoint(m, (cases.points_job_mm as Record<string, number[]>)[k]);
        got.forEach((g, i) => expect(g).toBeCloseTo((want as number[])[i], 12));
      }
      const a = new Vector3(...applyPoint(m, cases.points_job_mm.origin)), b = new Vector3(...applyPoint(m, cases.points_job_mm.x100));
      expect(a.distanceTo(b)).toBeCloseTo(0.1, 12);
      expect(new Matrix4().copy(m).multiplyScalar(1000).determinant()).toBeCloseTo(1000, 6); // rotation det +1 (scale row 4 aside)
    });
  }
  it("the browser viewer's GLB root transform is exactly the inverse axis change", () => {
    // Viewer.tsx: root.rotation.set(PI/2, 0, 0); root.scale.setScalar(1000)
    const root = new Object3D();
    root.rotation.set(Math.PI / 2, 0, 0);
    root.scale.setScalar(1000);
    root.updateMatrix();
    const roundTrip = new Matrix4().copy(root.matrix).multiply(yUpMFromZUpMm());
    roundTrip.toArray().forEach((v, i) => expect(v).toBeCloseTo(new Matrix4().identity().toArray()[i], 12));
  });
});
