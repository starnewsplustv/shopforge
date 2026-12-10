# Device and hardware checks still open

None of these have run. They stay **pending** until they run on physical hardware.

| Check | Milestone | Device | Status |
|---|---|---|---|
| Browser workshop on the chosen shop PC (frame rate, WebGL 2, preview round trip) | 1 | shop PC | pending (CI ran headless Chrome with SwiftShader in a Linux container) |
| DXF import in Lawless's waterjet CAM software | 1–2 | shop CAM station | pending (brand unknown) |
| Bend a test blank on Lawless's brake with their tooling; compare measured flange heights to the drawing, then record a measured bend deduction as recipe v-next | 2 | press brake | pending |
| Print the PDF and check it at the shop | 2 | printer | pending |
| Shop lead reopens STEP in their CAD tool | 1 | shop PC | pending |
| Offline capture, airplane mode, force-quit, sync once | 3 | crew Android phone (no LiDAR) | pending: the Android shell is not compiled. The same capture store and sync engine passed the replay (separate JVM processes, real process kills) against the live API |
| CameraX photo has no GPS after strip; photo opens in the browser at full resolution | 3 | crew Android phone | pending |
| Voice note records and plays back in the browser (m4a from the phone) | 3 | crew Android phone | pending (replay used WAV) |
| WorkManager drains the queue after reboot with no app open | 3 | crew Android phone | pending |
| Marker detection, overlay error at independent points, degraded tracking | 4 | crew Android phone, ARCore | pending, app not built. The gate, transforms and logging ran with SIMULATED sightings (`docs/ar-benchmark.md`) |
| AR benchmark protocol on the real fixture: 3 distances, bright/dim, matte/reflective, moved marker, cold restarts, each crew phone model | 4 | crew phones + benchmark fixture | pending; the harness and log format exist, the numbers in `m4-ar-benchmark-SIMULATED.json` are not device data |
| AprilTag vs ARCore augmented image repeatability in the shop | 4 | crew phone | pending (both types accepted by the API) |
| Occlusion and clearance view with ARCore Depth on phones that support it | 4 | crew phone with Depth API | pending, not built |
| Two users open the same job in separate AR sessions | 4 | two phones | pending |
| Voice-assisted entry: speech recognizer on each crew phone (offline if available), shop noise, gloves | 6 | crew Android phones | pending; `SpokenLength` is tested on the JVM with recognizer-style text only |
| DXF from a released pan imported into the waterjet CAM software, blank size checked | 6 | shop CAM station | pending (dry run used the independent DXF reader as a stand-in) |
| Completed pan replay with Lawless data, field capture, return visit by a second technician, fit result | 6 | shop + site | pending: needs Lawless data and authorization (`docs/pilot.md`) |
