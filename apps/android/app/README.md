# ShopForge Field (Android shell)

**Status: not compiled.** The build sandbox cannot download the Android SDK, so this module has never
been built or run. Everything it relies on for capture and sync is in `../core`, which is built and
tested on the JVM (`gradle :core:test`) and driven against the live API by `scripts/demo_m3.py`.

To build on a workstation with Android Studio: open `apps/android`, let it write `local.properties`
with `sdk.dir=...` (that is what makes `settings.gradle.kts` include `:app`), re-check the plugin and
library versions in `build.gradle.kts`, then run on a crew phone. Device checks are listed in
`docs/hardware-checks.md` and stay pending until they run on a physical phone.

What is here: Compose screen for start capture / enter measurement with live unit preview / Done;
a WorkManager job that drains the capture queue whenever the network is back (survives force quit
and reboot). Still to write: CameraX photo capture into `CaptureStore.addPhoto`, voice note
recording, photo tap-to-anchor, job QR scan, sign-in.
