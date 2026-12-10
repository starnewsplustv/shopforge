# AR benchmark

## Status

The harness, gate and log format are built. **Only a simulation has run.** No camera, ARCore or phone
was available; every number in `docs/results/m4-ar-benchmark-SIMULATED.json` comes from the assumed
noise model below, not from a device.

## Fixture (synthetic)

Job frame mm, Z up. Marker (AprilTag 36h11, 120 mm) on the front of a frame leg at (200, 0, 150), face
toward −Y. Four reference points measured by hand and never used for alignment:
R1 (0, 0, 0), R2 (600, 0, 0), R3 (600, 400, 40), R4 (80, 380, 300).

## Setups

Viewing distance 0.5 / 1 / 2 m × bright / dim × matte / reflective background, plus a marker bumped
12 mm and 2° after the origin was stored. Every trial is a cold start (new session origin and heading).

## What is logged per setup

Reacquisition rate (marker seen 3 times within 5 s), median time to reacquire, tracking degraded count,
median and worst overlay error at the independent references (residual as the tech measures it; the
simulation also reports the true error), verified count, **false verified** (verified while really off
by more than the limit), and the reasons for every unverified attempt.

## Assumed noise model (simulation only)

- marker position noise σ = 0.8 mm × d² × f, angle σ = 0.12° × d × f, with f = 2.5 for dim light and ×1.8 on reflective backgrounds
- reference tap noise σ = 1.5 mm × d
- per-frame detection probability 0.9 − 0.15 d, −0.25 reflective, −0.15 dim (33 ms frames)
- tracking LIMITED with probability 10 % in dim light, +10 % on reflective backgrounds

## Simulated result (100 trials per setup, seed 7)

The gate never verified an overlay whose true error exceeded the 10 mm limit, and never verified the
moved marker. At 2 m almost nothing verifies, mostly because the marker sightings disagree, which is
the gate doing its job. Those distances are where the device benchmark matters most.

## Device protocol (pending)

1. Mount the marker and measure R1–R4 with tape from the datum; record them with `PUT /markers`.
2. For each crew phone model and each setup above: cold-start the app, reacquire, tap each reference, let the app post the check. Repeat 10×.
3. Repeat with a second technician who did not set up the fixture.
4. Bump the marker deliberately and confirm every attempt reports UNVERIFIED.
5. Compare median and worst error per setup; set the pilot limit from those and Lawless's fit needs.
