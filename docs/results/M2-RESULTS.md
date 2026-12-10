# Milestone 2 results: formed pan and shop packet

Synthetic data only (demo jobs flagged `is_synthetic`). Run in the Linux build container, not on shop hardware. Ran at 2026-12-10T04:37:37+00:00 UTC.

## What ran

| Suite | Result |
|---|---|
| Python: contracts + sheet metal + geometry + exports + API + release | 79 passed (`make test-py`) |
| Web unit + typecheck | 27 passed |
| Browser e2e (plate + pan) | 2 passed: flange edit, shop lead approves, release, download PDF/DXF/STEP/manifest, checksums match manifest, independent reader vs hand calc, recipe change forces re-review |
| M2 acceptance demo (`scripts/demo_m2.py`) | 32/32 |
| M1 acceptance demo re-run | 28/28 |

## Acceptance checks

| Check | Result |
|---|---|
| seeded pan r1: flat blank equals hand calculation (493.0478 x 343.0478) | pass |
| r1 independent reader: step.parsed | pass |
| r1 independent reader: step.length_unit_mm | pass |
| r1 independent reader: step.single_solid | pass |
| r1 independent reader: step.extents | pass |
| r1 independent reader: step.hole_circles | pass |
| r1 independent reader: step.cylindrical_surfaces | pass |
| r1 independent reader: dxf.insunits_mm | pass |
| r1 independent reader: dxf.generic_cam_profile | pass |
| r1 independent reader: dxf.one_closed_perimeter | pass |
| r1 independent reader: dxf.perimeter_extents | pass |
| r1 independent reader: dxf.perimeter_area | pass |
| r1 independent reader: dxf.bend_lines_on_BEND_layer | pass |
| r1 independent reader: dxf.hole_contours | pass |
| r1 independent reader: dxf.hole_areas_pi_r2 | pass |
| r1 independent reader: dxf.all_cuts_on_CUT_layer | pass |
| r1 independent reader: dxf.contours_closed | pass |
| r1 independent reader: dxf.no_duplicate_cuts | pass |
| release before review is refused | pass |
| shop lead approves r1 | pass |
| forced PDF export failure leaves no release | pass |
| retry with the same request key publishes the same release | pass |
| packet files match manifest checksums | pass |
| packet DXF/STEP are byte-identical to the reviewed revision | pass |
| PDF drawing present | pass |
| manifest records recipe, reviewer, measurements, layers | pass |
| recipe change makes r2 draft; release refused until reviewed | pass |
| dimension change makes r3 draft; release refused until reviewed | pass |
| r1 packet stays current meanwhile | pass |
| r3 released; r1 packet superseded | pass |
| r3 packet (recipe v2, +X flange 60) matches hand calculation | pass |
| synthetic recipe cannot be approved in a non-demo job | pass |

## Flat vs folded: what it was compared against

- The code unrolls rectangles with the bend allowance; the hand calculation (`fixtures/conveyor/pan_400x250/expected_blank.md`, `hand()` in the tests and demo) uses outside setback and bend deduction: blank = L + 2H - 2BD per flanged axis, corner notch = OSSB + H - BD.
- Synthetic pan 400 x 250 x 50 outside, T = 2, R = 2, K = 0.44: blank **493.0478 x 343.0478 mm**, area 158928.297 mm2 before holes, BA 4.5239, BD 3.4761. The DXF read back by the stdlib reader matches to 1e-6 mm.
- One fixture per supported bend orientation (-X, +X, -Y, +Y flange, 90 deg up) passes the same comparison. A measured-deduction recipe (BD = 3.6) passes too.
- **Not yet compared with a physically measured or Lawless-approved blank.** That needs a test bend on Lawless's brake (see ../hardware-checks.md).

Release export round trip (POST release to published, warm worker): 432 ms.
