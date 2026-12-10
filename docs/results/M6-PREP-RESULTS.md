# Milestone 6 prep results: Lawless pilot (dry run only)

**The Lawless pilot has not run.** It needs Lawless's data and written go-ahead. What ran is a dry run of
the whole pilot sequence on synthetic data with simulated AR sightings, in the Linux build container on
2026-12-10. No phone, waterjet, brake or install was involved. Runbook: `docs/pilot.md`.

## What was built

- **Pilot gate.** Real (non-synthetic) jobs refuse captures, releases and Claude prompts until a shop lead records Lawless's authorization with scopes `capture`, `release`, `external_model`. Revocable, can expire.
- **Typed vs voice-assisted entry.** Each field value can carry its entry method, seconds to confirm, edits, and what the recognizer heard. The phone core parses spoken lengths ("twelve and five eighths inches" becomes 12-5/8 in) with the shared unit parser; the Android screen has a mic button (not compiled).
- **Shop-lead checks.** Drawing verified, DXF imported into the cutting software, first article, each with measured vs expected values, on a published packet.
- **Fit corrections.** What had to change at install (shim, redrill, slot, trim, rebend, remake), or a clean fit.
- **Pilot report.** Measure-to-packet time, typed vs voice stats, second-technician AR results, failed reacquisitions, packet checks, fit results, and a criteria checklist. In the browser as the Pilot tracking card.

## What ran

| Suite | Result |
|---|---|
| Python (incl. pilot gate, scopes, revoke and expiry, release checks, fit corrections, report) | 114 passed |
| Kotlin field core (incl. 5 spoken-length tests) | 20 passed |
| Web unit + typecheck | 33 passed |
| Browser e2e (now pinned to one worker; one parallel-run race seen and fixed) | 6 passed |
| M6 dry run (`make demo-m6-dryrun`) | 10/10 |
| M1 to M5 demos re-run | 28/28, 32/32, 21/21, 15/15, 23/23 |

## Dry-run checks

| Check | Result |
|---|---|
| real job: capture refused until a pilot authorization is recorded | pass |
| field capture synced from the phone core | pass |
| shop lead verified every field value | pass |
| pan packet released | pass |
| drawing and cut-import checks recorded (DXF re-read by the independent reader as a stand-in for the waterjet CAM) | pass |
| second technician (did not capture) loads the released revision and verifies the overlay unaided | pass (simulated sightings) |
| fit result recorded | pass (synthetic: no install) |
| report: every criterion exercised; only the Lawless authorization stays open | pass |
| report: typed and voice-assisted entry compared | pass (fixture timings, not people) |
| report: measure-to-packet time measured | pass (0.0 min: software time only) |

Full report: `m6-dryrun-report.md`. Browser card: `m6-pilot-panel.png`.

## Still needed for the real pilot

- Lawless data: one completed pan with its drawing, material and tooling, a measured test bend, the waterjet CAM software name, two techs with Android phones.
- Android app built and device checks run (`docs/hardware-checks.md`).
- Real sign-in instead of dev tokens, Docker images built on the shop server, HTTPS.
- If Claude is used on real jobs: API key on the server, `external_model` scope recorded, shop commands replayed once against it.
