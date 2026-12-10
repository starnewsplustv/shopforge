# Decisions (milestone 1)

1. **Feature set.** Milestone 1 implements `rectangular_base` and `circular_hole` with `lock_position` constraints. Slot, hole pattern, flat outline and edge flange are in the brief's feature list but not in the schema yet; unsupported types fail schema validation instead of being ignored.
2. **Explicit growth direction.** `resize_base` requires `fixed_edge`. There is no default, so "make it wider" cannot silently pick a side. Holes keep absolute coordinates (`hole_policy: retain_absolute`, the only policy so far).
3. **Constraint checks run twice.** The API checks the edited definition (pure data, fast) before queueing so a 270 mm shrink is rejected immediately with `HOLE_OUTSIDE_BOUNDARY`. The worker re-checks, then verifies the exact solid (validity, bounding box, volume, contour count, every hole resolved to exactly one bore face).
4. **Ligament rule.** Hole edge to plate edge must be ≥ 3 mm (`rules.min_hole_edge_ligament_mm`, default = plate thickness). Placeholder until Lawless gives its own rule.
5. **Rejected previews are stored** (`status = rejected`, HTTP 201) so the attempt and its errors are auditable. Schema errors are HTTP 422 and not stored.
6. **Stale edits.** A preview on a base that is no longer current is refused (`409 STALE_BASE`). Applying a preview whose base moved returns `409 STALE_PREVIEW` with the current revision and the proposed operations, marks the preview `superseded`, and changes nothing else.
7. **Same build for display and exports.** One rebuild writes STEP, DXF, GLB and the selection map. The applied revision points at those exact content hashes.
8. **Deterministic output.** Fixed STEP header timestamp, ezdxf fixed metadata, `PYTHONHASHSEED=0` in the CAD child. Identical input gives byte-identical files (tested).
9. **Bounded CAD process, kept warm.** Each rebuild runs in its own child with `RLIMIT_AS` (default 2 GB) and a wall-clock timeout (default 60 s). Importing build123d takes ~2 s, so the worker keeps a pool of pre-started single-use children (default 4, ~340 MB RSS each). Cost: ~1.4 GB idle memory on the shop server.
10. **Queue.** PostgreSQL table `build_queue`, claimed with `FOR UPDATE SKIP LOCKED`, woken by `LISTEN/NOTIFY`, stale `running` items requeued after 2× timeout, abandoned after 3 attempts.
11. **Object storage.** Local filesystem backend, content addressed and job scoped (`jobs/{job}/artifacts/{sha256}.{ext}`), behind a 3-method interface. The S3-compatible backend (MinIO) is not built yet.
12. **Downloads.** Membership is checked when the URL is issued; the URL is an HMAC-signed token valid 5 minutes. Non-members get 404 (no job-ID leaks), members without the role get 403.
13. **Auth is a placeholder.** Opaque bearer tokens stored as SHA-256. Replace with the shop's identity provider before the pilot.
14. **DXF profile for any waterjet/laser CAM** (Shawn: waterjet, brand unknown, "support all"): AutoCAD R2000 (the oldest version that carries `$INSUNITS`), mm, LINE/ARC/CIRCLE only, closed contours, nominal geometry with no kerf offset, cuts on layer `CUT`, non-cut marks on `BEND`. Must still be checked in Lawless's actual CAM importer.
15. **Field app platform** (Shawn: crew phones are Android without LiDAR, no Mac). Milestone 3/4 should start with Kotlin + ARCore on the crew's phones, using photo + manual measurement capture and marker alignment; depth is optional. The iOS/SwiftUI path in the brief needs a Mac to build and is deferred. `apps/ios/` is left empty.
16. **External model provider.** Shawn confirmed sending text or photos is acceptable. Not used in milestone 1; the numeric editor is the only edit path.
17. **Logs.** Events record operation names, statuses, error codes and timings, not operation values, prompts or photos.
18. **TypeScript 7** (native compiler) and Vite 8 were current at scaffold time; pinned exactly in `package-lock.json`.

# Decisions (milestone 2)

19. **Bend set.** 90 deg, flange up, open-relief corners only (flange ends stop one outside setback short of a flanged neighbour). Other angles, hems, and closed/welded corners are rejected by the schema.
20. **Dimension basis.** Pan length/width and flange heights are outside (mold-line) dimensions; holes are centres from the datum. The flat pattern keeps the base flat region at its formed X/Y, so base holes have the same coordinates flat and formed.
21. **Recipe.** Versioned and immutable in `bend_recipes`; a part references `id@version`. Methods: K-factor or measured bend deduction for 90 deg. Recipe thickness must equal part thickness. A recipe change is an edit (`set_bend_recipe`) and makes a new draft revision. The seeded recipes are synthetic placeholders.
22. **Release checks.** Rebuild succeeds, kernel checks pass, flat blank equals its expected extents and area and is one piece, no duplicate contours, hole-to-bend tangent clearance (default 2T; synthetic pan uses 4 mm), all referenced measurements verified, approval binds revision + definition hash + measurement snapshot + recipe body hash + STEP/DXF hashes. Release re-checks that binding and refuses with `REVIEW_STALE` if anything moved.
23. **Packet = reviewed bytes.** The release export rebuilds STEP and DXF and refuses (`RELEASE_MISMATCH`) unless they are byte-identical to the reviewed revision's files. PDF and manifest are added.
24. **Atomic publish.** Files go to content-addressed storage first; one transaction flips the release to `published`, supersedes the previous release and revision. A failed export leaves `failed` with no files served (409 on download). Retrying with the same `request_key` re-runs the same release row.
25. **Synthetic stays in demo.** Jobs carry `is_synthetic`; a synthetic recipe cannot be approved on a non-synthetic job, and the PDF and manifest say SYNTHETIC.
26. **Reviewer may be the author.** Not blocked yet; Lawless should say whether a second person must approve.
27. **PDF** is drawn with reportlab in invariant mode (deterministic bytes): flat pattern with overall blank dims, bend lines and notes, hole table from the datum, bend table (BA, BD, OSSB, tooling), formed section, title block with revision, state, recipe, reviewer, file hashes.

# Decisions (milestone 3)

28. **Capture manifest v1** (`packages/contracts/schemas/capture_manifest.v1.json`) is the one format for Android, iOS and replay. Lengths keep their entered text and unit; the server normalizes them with the shared parser. Photo anchors are normalized (u, v) from the top-left of the stored photo. Optional poses are 4x4 column-major `T_job_from_camera` in mm.
29. **Sync protocol.** Create (idempotent on `capture_id`; a different manifest under the same id is `CAPTURE_CONFLICT`), upload each blob (idempotent on `blob_id` + sha256; size, hash and file signature checked), finalize (needs every blob; creates the measurements once). The server's missing-blob list is the source of truth, so a phone that died after an upload but before recording it does not resend. Blobs live in the content-addressed store under `jobs/{job}/captures/`.
30. **Location.** The phone strips APP1-APP15 and COM segments (EXIF, GPS, XMP) without re-encoding, so pixels are unchanged. The server refuses a JPEG that still has a GPS IFD unless the capture says `location_recorded: true`. The app asks for no location permission.
31. **Field measurements start unverified.** Only the release role can verify or reject them. Any change to a measurement a revision uses invalidates that revision's review through the existing binding check.
32. **Notes are data.** Note text, transcripts and labels are stored and shown verbatim as plain text. Nothing reads them as instructions; milestone 5 will add the model path and test this again. Voice transcripts are labelled unverified.
33. **Measurement ids** must be new on the job. The app uses UUIDs; the replay fixture uses readable ids (with a suffix when replayed twice).
34. **Field app = Kotlin core + Android shell.** `apps/android/core` (pure JVM) holds everything that must be right: units (third decoder over the golden cases), EXIF strip, durable store with atomic fsync+rename writes, sync engine with per-request retry and backoff. The Android shell (`apps/android/app`) is not compiled here because the Android SDK host is blocked; device checks stay pending.

# Decisions (milestone 4)

35. **AR frames.** Column-major 4x4, column vectors everywhere. `T_session_from_job = T_session_from_image × C × T_marker_from_job`; `C` is the same mm-Z-up to m-Y-up change as glTF, so the browser, the GLB and ARCore share one matrix. Golden cases in `fixtures/contracts/transform_cases.json` are written partly by hand so a convention error cannot pass by agreeing with itself.
36. **Marker definition is versioned.** `PUT /api/jobs/{job}/markers/{id}` stores `T_marker_from_job` (must be rigid, det +1), size, type (AprilTag 36h11 or ARCore augmented image), placement note, independent reference points and the overlay limit. Re-mounting a marker makes a new version; checks keep the version they used.
37. **Alignment gate.** VERIFIED only when tracking is NORMAL, the marker was seen ≥3 times with sightings agreeing within 5 mm / 1 deg, and every independent reference the tech checked is within the job's limit (trial default 10 mm). Otherwise UNVERIFIED with reasons; manual alignment is always MANUAL. The server recomputes the status from the reported residuals; a client's claimed status is ignored and echoed back as `client_status_overridden`.
38. **AR package.** A phone loads the current released revision by default (else the draft, labelled "not a released packet"), with its GLB (sha checked), selection map, markers, gates, install notes from the revision's measurements, and last capture sync time.
39. **AR limits are preview gates.** They are not hole or fabrication tolerances. The 10 mm default is a placeholder until the device benchmark and Lawless's fit requirements set it.
40. **Simulation is labelled.** The benchmark's noise model is an assumption used to exercise the gate and the statistics. Its output file name says SIMULATED and its `kind` field says so.

# Decisions (milestone 5)

41. **Proposals, not edits.** A prompt returns `proposal`, `question` (with choices that each carry operations) or `rejected`. Operations use the direct-edit schema; the server validates them and checks feature ids exist before anything is previewed. Previews made from a prompt are recorded with `source: "prompt"`; apply is the same call and the same stale-preview check as a numeric edit.
42. **Ask, don't guess.** A number without a unit, a resize with no fixed edge, or a selection that does not fit the command (a flange selected for a hole edit) produces a question, not a best guess.
43. **Offline parser for CI.** The deterministic parser in `shopforge_contracts.prompting` handles the replayed shop commands in `fixtures/prompts/shop_commands.json`. CI and demos never call a model.
44. **Claude provider.** Structured JSON output against a flattened schema, unflattened and validated server-side. It receives only relevant feature ids, permitted ops, units, constraints and measurement values. A refusal, truncation or invalid output becomes `rejected`.
45. **Notes stay data.** Capture notes are never parsed for commands by the offline parser and are passed to Claude only as tagged data. Words like release, approve, publish, delete or unlock in a command are rejected; release is never an operation.
46. **Stale base.** A prompt names the revision it was written against; if the draft has moved, the API answers 409 `STALE_BASE` and the box asks the user to re-run on the current draft.

# Decisions (milestone 6 prep)

47. **Real jobs are gated.** A job with `is_synthetic = false` accepts captures, releases and external-model prompts only while an unrevoked, unexpired pilot authorization covers that scope (`capture`, `release`, `external_model`). Synthetic demo jobs are not gated. Only the release role records or revokes one. The offline parser needs no scope because no data leaves the server.
48. **Entry method is evidence.** Each field measurement may carry how it was entered (typed or voice-assisted), seconds to confirm, edits before confirming, and what speech recognition heard. Voice never saves a value on its own: the phone shows the parsed length and the tech confirms it.
49. **Spoken lengths** are parsed on the phone by `SpokenLength` (Kotlin core) into the same text and unit a tech would type, then checked by the shared unit parser. No unit heard means the app asks; mixed units or extra words mean it refuses.
50. **Pilot evidence is recorded, not inferred.** Drawing check, cut-software import and first article are release checks on a published packet (release role). Fit results, including a clean fit, are recorded per release by the capture or release role.
51. **The pilot report only reads.** It computes measure-to-packet time, typed vs voice stats, second-technician AR results and the criteria list from what the other routes recorded. On a synthetic job it says SYNTHETIC DRY RUN and the authorization line can never be ticked.
