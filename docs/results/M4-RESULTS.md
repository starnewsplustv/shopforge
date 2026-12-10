# Milestone 4 results: AR alignment (Android/ARCore path)

Synthetic data. Run in the Linux build container at 2026-12-10T05:27:50+00:00 UTC. **No phone, camera or ARCore was used.**
Marker sightings and reference taps were simulated by the Kotlin field core, one JVM process per session.
Everything a device must prove (detection, tracking, real overlay error, reacquisition) is still pending
in `docs/hardware-checks.md`.

## What ran

| Suite | Result |
|---|---|
| Python (contracts incl. frame golden cases, API incl. markers and alignment checks) | 90 passed |
| Kotlin field core | 15 passed (frames on the golden cases, GLB placement, alignment gate, moved marker, two devices agree in job frame, simulated benchmark has no false verifies) |
| Web unit + typecheck | 33 passed (frames on the golden cases; the browser viewer's root transform equals the inverse axis change) |
| Browser e2e (plate, pan, capture, AR log) | 4 passed |
| M4 acceptance demo (`scripts/demo_m4.py`) | 15/15 |
| M1, M2, M3 demos re-run | 28/28, 32/32, 21/21 |

## Acceptance checks (simulated sightings)

| Check | Result |
|---|---|
| pan r1 released (packet the crew will align) | pass |
| a mirrored marker transform is refused | pass |
| first visit: job origin stored as T_marker_from_job with 4 independent references | pass |
| AR package loads the released revision, its mesh, marker and install notes | pass |
| two users, separate sessions: both load the same released revision and the GLB hash matches | pass |
| both overlays verified against independent references | pass |
| cold restart: a new session reacquires and re-verifies | pass |
| marker bumped 12 mm: still detected, but the reference check marks the overlay unverified | pass |
| degraded tracking: overlay unverified, prompt to realign | pass |
| one marker sighting is not enough to verify | pass |
| manual alignment is labelled MANUAL, never verified | pass |
| every attempt is logged with device, revision, marker version, tracking and residuals | pass |
| re-set origin is versioned; old checks keep their marker version | pass |
| SIMULATED benchmark: no overlay is ever marked verified while really off by more than the limit | pass |
| SIMULATED benchmark: a moved marker is never verified | pass |

## SIMULATED benchmark (assumed noise model; not device data)

| Setup | Reacquired | Median ms | Median true error mm | Worst mm | Verified | False verified |
|---|---|---|---|---|---|---|
| d0.5m-bright-matte | 1.00 | 100 | 0.98 | 2.56 | 100/100 | 0 |
| d0.5m-bright-reflective | 1.00 | 167 | 1.84 | 3.47 | 94/100 | 0 |
| d0.5m-dim-matte | 1.00 | 133 | 2.34 | 5.65 | 86/100 | 0 |
| d0.5m-dim-reflective | 1.00 | 200 | 4.24 | 11.65 | 55/100 | 0 |
| d1.0m-bright-matte | 1.00 | 133 | 2.33 | 4.54 | 99/100 | 0 |
| d1.0m-bright-reflective | 1.00 | 200 | 4.09 | 9.31 | 61/100 | 0 |
| d1.0m-dim-matte | 1.00 | 167 | 5.88 | 11.63 | 16/100 | 0 |
| d1.0m-dim-reflective | 1.00 | 233 | 10.27 | 27.61 | 1/100 | 0 |
| d2.0m-bright-matte | 1.00 | 167 | 7.08 | 14.53 | 4/100 | 0 |
| d2.0m-bright-reflective | 1.00 | 266 | 11.98 | 24.91 | 0/100 | 0 |
| d2.0m-dim-matte | 1.00 | 200 | 16.58 | 37.02 | 0/100 | 0 |
| d2.0m-dim-reflective | 1.00 | 499 | 28.92 | 76.11 | 0/100 | 0 |
| moved-marker-12mm | 1.00 | 133 | 28.21 | 31.88 | 0/100 | 0 |

The noise model and the device protocol are in `docs/ar-benchmark.md`.

## Not done

- Android AR screens (ARCore session, marker detection, ghosted/solid/clearance views, screenshot labelling) are not written; the shell is still uncompiled.
- No scene mesh or occlusion yet (needs ARCore Depth on a supported phone).
- The 10 mm overlay limit is a placeholder until the device benchmark runs.
