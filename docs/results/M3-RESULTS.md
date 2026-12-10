# Milestone 3 results: job capture (Android-first)

Synthetic data only. Run in the Linux build container at 2026-12-10T05:13:03+00:00 UTC. **No physical phone was used.**
The phone side is the Kotlin field core (`apps/android/core`), the same capture store and sync engine
the Android app wraps, run on the JVM as separate processes so that "force quit" is a real process kill
(`Runtime.halt`, exit 137) and "reopen" is a fresh process reading the store from disk. The Android UI
shell (`apps/android/app`) is written but **not compiled**: the Android SDK download host is blocked here.

## What ran

| Suite | Result |
|---|---|
| Python: contracts + geometry + sheet metal + API + release + capture | 88 passed (`make test-py`) |
| Kotlin field core (`make test-android`) | 7 passed: units on the shared golden cases (third decoder), EXIF strip, store survives reopen and half-written temp files, offline then flaky network syncs each file once |
| Web unit + typecheck | 27 passed |
| Browser e2e (plate, pan, capture) | 3 passed |
| M3 acceptance demo (`scripts/demo_m3.py`) | 21/21 |
| M1 and M2 acceptance demos re-run | 28/28, 32/32 |

## Acceptance: airplane mode, force quit, reopen, reconnect, sync once

| Check | Result |
|---|---|
| tech has capture role on the synthetic pan job | pass |
| offline capture saved and sealed; sync attempt failed with no network | pass |
| app force-quit after capture (process killed, exit 137) | pass |
| server has nothing yet | pass |
| reopen: capture still queued with all files | pass |
| GPS stripped on the phone before storing (fixture photos had it) | pass |
| crash mid-upload (exit 137 after 2nd file accepted) | pass |
| server holds 2 of 3 files; phone has acknowledged only 1 | pass |
| reopen + sync finishes | pass |
| another sync is a no-op | pass |
| one capture, finalized once | pass |
| every file stored exactly once; the unacknowledged file was not re-sent | pass |
| 3 measurements created once, all unverified | pass |
| every note shows its original photo (bytes match the phone's) | pass |
| voice note audio is the original recording; transcript marked unverified | pass |
| inch fraction kept as entered and normalized exactly | pass |
| every measurement carries unit, source and photo anchor | pass |
| prompt-like note text stored verbatim as data; nothing was reviewed or released | pass |
| served photos carry no GPS | pass |
| server refuses a photo that still has GPS metadata | pass |
| tech cannot verify; shop lead can | pass |

Sync after reconnect (one capture, 2 photos about 49 KB each, one WAV note, 3 measurements): 845 ms including JVM start.

## Screenshots

- `m3-evidence-panel.png`: the browser evidence panel (every note with the photo it was anchored on, measurements with entered value, unit, tolerance, source, model value and status).
- `m3-photo-pins.png`: a photo opened with all its pins (notes, measurements, marked holes).

## Not done or pending

- All device checks in `docs/hardware-checks.md` (camera, real force quit, reboot, voice recording format) are pending until the app is built and run on a crew phone.
- CameraX photo capture, voice recording, tap-to-anchor and sign-in in the Android shell are still to write.
- Voice transcripts are whatever the phone sends; they are labelled unverified and not re-transcribed on the server.
