# Milestone 1 results

Synthetic data only. Run in a Linux build container (16 vCPU, 15 GB RAM), not on the shop PC. Ran at 2026-12-10T04:07:26+00:00 (UTC).

## What ran

| Suite | Command | Result |
|---|---|---|
| Contracts, units, geometry, exports, independent readers, frames, bounded worker | `pytest packages/contracts/python/tests services/cad_worker/tests` | 45 passed |
| API, access control, conflicts, signed URLs, DB immutability | `pytest services/api/tests` (Postgres 16) | 11 passed |
| TypeScript typecheck + golden fixtures through TS decoders | `tsc -b && vitest run` | 27 passed |
| Real browser (headless Chrome 158 + SwiftShader WebGL) | `playwright test` | 1 passed (click hole in 3D, numeric edit, apply, reload, download STEP+DXF, independent verify, 270 rejection, 5-1/2 in entry, edit conflict) |
| HTTP acceptance demo | `scripts/demo_m1.py` | 26/26 checks passed |

## Acceptance checks (scripts/demo_m1.py)

| Check | Result |
|---|---|
| seeded r1 is 300x140x3 with four locked holes | pass |
| source measurements attached | pass |
| preview: +X edge to X=360, -X datum fixed | pass |
| inch entry: 6 in normalizes to 152.4 mm | pass |
| apply -> r2 360x140, holes unchanged | pass |
| conflicting apply refused; r2 intact | pass |
| preview shrink to 270 mm fails (right-hand holes outside) | pass |
| r2 still current after rejected preview | pass |
| reloaded job shows r2 | pass |
| independent reader: step.parsed | pass |
| independent reader: step.length_unit_mm | pass |
| independent reader: step.single_solid | pass |
| independent reader: step.extents | pass |
| independent reader: step.hole_circles | pass |
| independent reader: step.cylindrical_surfaces | pass |
| independent reader: dxf.insunits_mm | pass |
| independent reader: dxf.generic_cam_profile | pass |
| independent reader: dxf.one_closed_perimeter | pass |
| independent reader: dxf.perimeter_extents | pass |
| independent reader: dxf.perimeter_area | pass |
| independent reader: dxf.hole_contours | pass |
| independent reader: dxf.hole_areas_pi_r2 | pass |
| independent reader: dxf.all_cuts_on_CUT_layer | pass |
| independent reader: dxf.no_duplicate_cuts | pass |
| downloaded bytes match revision manifest | pass |
| p95 preview round trip < 2000 ms (plate, warm worker) | pass |

## File checks that ran on the r2 exports

- STEP, independent stdlib reader: ISO-10303-21, length unit `SI_UNIT(.MILLI.,.METRE.)`, 1 solid, vertex extents 0,0,0 to 360,140,3 mm, four Ø10 circles at (25,25) (275,25) (25,115) (275,115), four cylindrical surfaces r = 5.
- STEP, second reader (OpenCascade re-import, test suite): volume (360·140 − 4π·25)·3 mm³, top face area 360·140 − 4π·5² mm², four bore faces of area 2π·5·3.
- DXF, independent stdlib reader: AC1015 (R2000), `$INSUNITS = 4`, only LINE and CIRCLE, one closed perimeter 0,0 to 360,140 (area 50400 mm²), four circles r = 5 (π·5² = 78.539816 mm² each) at the original centres, all on layer CUT, no duplicate cuts.
- DXF, second reader (ezdxf audit, test suite): no errors.
- The verifier was also shown to fail on a DXF switched to inches, a duplicated circle, a duplicated line and wrong extents.
- Downloaded bytes match the SHA-256 in the revision manifest; mesh and exports come from the same rebuild.

## Measured performance (plate, warm worker, this container)

| Measure | Value |
|---|---|
| Preview round trip (POST → succeeded), n = 20 | median 229 ms, p95 518 ms, max 528 ms |
| Worker breakdown (median) | queue wait 2.2 ms, kernel + checks 68 ms, STEP 16 ms, DXF 12 ms, GLB 63 ms, child total 177 ms |
| API `/healthz` while a rebuild runs | median 2.1 ms, max 16.0 ms |
| Worker cold start (kernel import) | ~2.0–2.5 s, excluded per the brief |
| Warm CAD child memory | ~340 MB RSS each, pool of 4 |

With a pool of 2 and previews every 0.4 s, p95 was 1782 ms because children were still importing; raising the pool to 4 brought it under 1 s. Browser rendering time was not measured separately yet.

## Not run

- Docker Compose image build: `deploy/Dockerfile` needs `libgl1` from Debian, and the Debian package host is blocked in this build container. The image built without it but OpenCascade failed to import, as expected. Needs one run on the shop server.
- Everything in [../hardware-checks.md](../hardware-checks.md).

Artifacts from the last run: `m1-acceptance.json`, `m1-files/r2.step`, `m1-files/r2.dxf`, `preview-360.png`, `after-conflict.png`.
