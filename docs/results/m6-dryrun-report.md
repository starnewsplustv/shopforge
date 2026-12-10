# Pilot report: SYNTHETIC conveyor drip pan

**SYNTHETIC DRY RUN.** Generated 2026-12-10T06:17:19+00:00.
Synthetic data and simulated AR sightings; no Lawless data, phone, waterjet or install was involved.

## Pilot criteria

| | Item | Evidence |
|---|---|---|
| ○ | Lawless authorization on file (capture and release) | synthetic dry run: no real data |
| ✓ | Field capture synced | 1 finalized |
| ✓ | Field measurements verified by the shop lead | 3/3 verified |
| ✓ | Pan packet released | r1 |
| ✓ | Shop lead verified the drawing |  |
| ✓ | DXF imported into the cutting software | independent DXF reader (stand-in; waterjet CAM not available) |
| ✓ | Typed and voice-assisted entry both used | typed, voice_assisted |
| ✓ | Second technician verified the overlay | tech2 |
| ✓ | Fit result recorded (corrections or a clean fit) | 1 recorded |
| ✓ | Measure-to-packet time measured | 0.0 min |

## Measure to packet

Capture started 2026-12-10T06:17:16.142627+00:00, synced 2026-12-10T06:17:16.360321+00:00, reviewed 2026-12-10T06:17:16.746149+00:00, packet r1 published 2026-12-10T06:17:17.156781+00:00: **0.0 min** (dry run: steps ran back to back, so this is software time only).

## Typed vs voice-assisted entry

| Method | Values | Median s | Median edits | Verified | Rejected |
|---|---|---|---|---|---|
| typed | 2 | 15.5 | 0.0 | 2 | 0 |
| voice_assisted | 1 | 9.5 | 1 | 1 | 0 |

Entry times come from the recorded fixture, not from people. The pilot compares real times and how often the shop lead rejects a value.

## AR return visits

| User | Captured this job | Checks | Verified | Unverified | Median worst ref mm | Devices |
|---|---|---|---|---|---|---|
| tech | yes | 1 | 1 | 0 | 5.596 | replay (simulated sightings) |
| tech2 | no | 1 | 1 | 0 | 2.68 | replay (simulated sightings) |

## Packet checks

| Kind | Result | Tool | Measured |
|---|---|---|---|
| drawing_verified | pass |  |  |
| cut_import | pass | independent DXF reader (stand-in; waterjet CAM not available) | blank X (from DXF): 493.048 vs 493.048 (+0.0); blank Y (from DXF): 343.048 vs 343.048 (+0.0) |

## Fit corrections

- none: SYNTHETIC dry run: no physical install (tech2)

## Dry-run checks

| Check | Result |
|---|---|
| real job: capture refused until a pilot authorization is recorded | pass |
| field capture synced from the phone core | pass |
| shop lead verified every field value | pass |
| pan packet released | pass |
| drawing and cut-import checks recorded against the released packet | pass |
| second technician (did not capture) loads the released revision and verifies the overlay unaided | pass |
| fit result recorded | pass |
| report: every pilot criterion is exercised; only the Lawless authorization stays open (synthetic) | pass |
| report: typed and voice-assisted entry compared | pass |
| report: measure-to-packet time measured | pass |
