package com.lawless.shopforge.core

import kotlinx.serialization.json.*
import java.io.File
import kotlin.system.exitProcess

/**
 * Replays a recorded field visit through the same CaptureStore and SyncEngine the Android app uses.
 * Each command is a separate JVM process, so "force quit" is a real process death (Runtime.halt,
 * no shutdown hooks, no flushing) and "reopen" is a fresh process reading the store from disk.
 *
 *   capture --store DIR --script script.json --job JOB [--capture-id ID] [--started-at TS] [--id-suffix S] [--halt]
 *       record the scripted visit with the network off (airplane mode), try to sync (fails), then
 *       optionally die with exit 137 like a force quit
 *   benchmark [--trials N] [--seed S]   SIMULATED AR benchmark (assumed noise model), JSON to stdout
 *   align   --store DIR --api URL --token T --job JOB --device ID --sightings N [--tracking NORMAL] [--bump-mm X] [--manual]
 *       simulate one return visit against the job's AR package and post the alignment check
 *   status  --store DIR
 *   sync    --store DIR --api URL --token TOKEN [--halt-after-blobs N]
 *       N > 0: die right after the server accepts blob N, before the phone records it
 */
fun main(args: Array<String>) {
    val cmd = args.firstOrNull() ?: usage()
    if (cmd == "benchmark") {  // simulated AR benchmark; no store needed
        val o = args.drop(1).chunked(2).associate { (k, v) -> k.removePrefix("--") to v }
        out(ArBenchmark.run(o["trials"]?.toInt() ?: 40, o["seed"]?.toInt() ?: 7)); return
    }
    val flags = args.filter { it == "--halt" }.toSet()
    val opts = args.drop(1).filter { it !in flags && it != "--manual" }.chunked(2).associate { (k, v) -> k.removePrefix("--") to v }
    if (cmd == "align") { out(align(opts, args.contains("--manual"))); return }
    val store = CaptureStore(File(opts["store"] ?: usage()))
    when (cmd) {
        "capture" -> {
            val id = recordScript(store, File(opts["script"]!!), opts["job"]!!, opts["capture-id"], opts["started-at"] ?: "2026-12-10T15:00:00Z", opts["id-suffix"] ?: "")
            val r = SyncEngine(store, OfflineTransport, maxTriesPerBlob = 1).syncAll()
            out(buildJsonObject {
                put("capture_id", id); put("sealed", store.syncState(id).sealed); put("offline_sync_failed", r.failed.containsKey(id))
                put("last_error", store.syncState(id).lastError)
            })
            if ("--halt" in flags) { System.out.flush(); Runtime.getRuntime().halt(137) }
        }
        "status" -> out(status(store))
        "sync" -> {
            val haltAt = opts["halt-after-blobs"]?.toInt() ?: 0
            val engine = SyncEngine(store, HttpTransport(opts["api"]!!, opts["token"]!!),
                afterBlobAccepted = { n -> if (n == haltAt) { System.out.flush(); Runtime.getRuntime().halt(137) } },
                log = { System.err.println(it) })
            val r = engine.syncAll()
            out(buildJsonObject {
                putJsonArray("synced") { r.synced.forEach { add(it) } }
                putJsonObject("failed") { r.failed.forEach { (k, v) -> put(k, v) } }
                put("put_requests", r.putRequests)
                put("still_pending", store.pending().size)
            })
            if (r.failed.isNotEmpty()) exitProcess(2)
        }
        else -> usage()
    }
}

private fun usage(): Nothing {
    System.err.println("usage: capture|status|sync --store DIR ...  (see ReplayCli.kt)"); exitProcess(64)
}

private fun out(o: JsonObject) = println(Json.encodeToString(JsonObject.serializer(), o))

fun status(store: CaptureStore) = buildJsonObject {
    putJsonArray("pending") { store.pending().forEach { add(it) } }
    putJsonArray("captures") {
        for (id in store.list()) {
            val s = store.syncState(id); val m = store.manifest(id)
            addJsonObject {
                put("capture_id", id); put("sealed", s.sealed); put("finalized", s.finalized); put("attempts", s.attempts)
                put("blobs", m["blobs"]!!.jsonArray.size); put("uploaded_acknowledged", s.uploaded.size)
                put("photos", m["photos"]!!.jsonArray.size); put("notes", m["notes"]!!.jsonArray.size)
                put("measurements", m["measurements"]!!.jsonArray.size)
                putJsonArray("integrity_problems") { store.verify(id).forEach { add(it) } }
                put("manifest_sha256", CaptureStore.sha256(store.manifestBytes(id)))
            }
        }
    }
}

/** Walk a fixtures/captures/<visit>/script.json the way a tech would: photos, marks, measurements, notes, Done. */
fun recordScript(store: CaptureStore, script: File, jobId: String, captureId: String?, startedAt: String, idSuffix: String = ""): String {
    val s = Json.parseToJsonElement(script.readText()).jsonObject
    val dir = script.parentFile
    val dev = s["device"]!!.jsonObject
    val device = buildJsonObject {
        put("platform", "replay"); dev.forEach { (k, v) -> if (k in setOf("model", "os_version", "app_version", "capabilities")) put(k, v) }
    }
    val id = if (captureId != null) store.begin(jobId, device, captureId, startedAt) else store.begin(jobId, device, startedAt = startedAt)
    for (p in s["photos"]!!.jsonArray.map { it.jsonObject }) {
        store.addPhoto(id, p.str("photo_id"), File(dir, p.str("file")).readBytes(), p.int("width"), p.int("height"), startedAt)
    }
    s["marked_features"]!!.jsonArray.forEach { store.addMark(id, it.jsonObject) }
    s["measurements"]!!.jsonArray.forEach {
        val mid = it.jsonObject.str("measurement_id") + idSuffix  // measurement ids are unique per job; the phone app uses UUIDs
        store.addMeasurement(id, JsonObject(it.jsonObject + ("created_at" to JsonPrimitive(startedAt)) + ("measurement_id" to JsonPrimitive(mid))))
    }
    for (n in s["notes"]!!.jsonArray.map { it.jsonObject }) {
        val anchor = n["anchor"]?.jsonObject
        if (n.str("kind") == "voice")
            store.addVoiceNote(id, n.str("note_id"), File(dir, n.str("audio_file")).readBytes(), "audio/wav", n["transcript"]?.jsonPrimitive?.content, anchor, startedAt)
        else store.addTextNote(id, n.str("note_id"), n.str("text"), anchor, startedAt)
    }
    store.seal(id, startedAt)
    return id
}

private fun JsonObject.str(k: String) = this[k]!!.jsonPrimitive.content
private fun JsonObject.int(k: String) = this[k]!!.jsonPrimitive.int


/**
 * Simulated return visit (no camera here): load the AR package exactly as the phone does, verify the GLB,
 * synthesise marker sightings and reference taps in a fresh session frame, run the alignment gate and post
 * the check. [--bump-mm] moves the physical marker after the origin was stored; [--tracking] sets tracking state.
 */
fun align(o: Map<String, String>, manual: Boolean): JsonObject {
    val t0 = System.nanoTime()
    val http = HttpTransport(o["api"]!!, o["token"]!!)
    val job = o["job"]!!
    val pkgResp = http.send("GET", "/api/jobs/$job/ar-package", null, null)
    check(pkgResp.status == 200) { "ar-package ${pkgResp.status}: ${pkgResp.body}" }
    val pkg = Json.parseToJsonElement(pkgResp.body).jsonObject
    val glbUrl = pkg["glb"]!!.jsonObject["url"]!!.jsonPrimitive.content
    val glb = java.net.http.HttpClient.newBuilder().version(java.net.http.HttpClient.Version.HTTP_1_1).proxy(java.net.ProxySelector.of(null)).build()
        .send(java.net.http.HttpRequest.newBuilder(java.net.URI.create(o["api"]!!.trimEnd('/') + glbUrl)).build(), java.net.http.HttpResponse.BodyHandlers.ofByteArray()).body()
    val glbOk = CaptureStore.sha256(glb) == pkg["glb"]!!.jsonObject["sha256"]!!.jsonPrimitive.content && String(glb, 0, 4) == "glTF"
    val marker = pkg["markers"]!!.jsonArray.first().jsonObject
    val mfj = Mat4.of(marker["marker_from_job"]!!.jsonArray.map { it.jsonPrimitive.double })
    val refs = marker["reference_points"]!!.jsonArray.map { r -> r.jsonObject.let { Alignment.Reference(it["id"]!!.jsonPrimitive.content, it["job_mm"]!!.jsonArray.map { v -> v.jsonPrimitive.double }.toDoubleArray()) } }
    val seed = o["seed"]?.toInt() ?: 1
    val rnd = kotlin.random.Random(seed)
    fun g() = kotlin.math.sqrt(-2 * kotlin.math.ln(1 - rnd.nextDouble())) * kotlin.math.cos(2 * Math.PI * rnd.nextDouble())
    // a new session: arbitrary origin and heading (cold start)
    val sessionFromImage = Mat4.rigid(rnd.nextDouble(-10.0, 10.0), rnd.nextDouble(-180.0, 180.0), rnd.nextDouble(-10.0, 10.0),
        doubleArrayOf(rnd.nextDouble(-2.0, 2.0), rnd.nextDouble(-0.3, 0.3), rnd.nextDouble(-2.0, 2.0)))
    val bump = o["bump-mm"]?.toDouble() ?: 0.0
    val physical = if (bump > 0) Mat4.rigid(rzDeg = 2.0, t = doubleArrayOf(bump, 0.0, 0.0)) * mfj else mfj
    val trueSfj = Frames.sessionFromJob(sessionFromImage, physical)
    val n = o["sightings"]?.toInt() ?: 4
    val sightings = List(n) { sessionFromImage * Mat4.rigid(g() * 0.1, g() * 0.1, g() * 0.1, doubleArrayOf(g() * 0.0007, g() * 0.0007, g() * 0.0007)) }
    val obs = refs.map { r -> trueSfj.apply(r.jobMm).let { p -> Alignment.Observation(r.id, DoubleArray(3) { p[it] + g() * 0.0015 }) } }
    val tracking = Alignment.Tracking.valueOf(o["tracking"] ?: "NORMAL")
    val res = Alignment.check(sightings, mfj, tracking, refs, obs, manual = if (manual) trueSfj else null)
    val ms = (System.nanoTime() - t0) / 1e6
    val body = buildJsonObject {
        put("check_id", java.util.UUID.randomUUID().toString()); put("revision_id", pkg["revision"]!!.jsonObject["id"]!!)
        put("marker_id", marker["marker_id"]!!); put("marker_version", marker["version"]!!)
        put("mode", if (manual) "manual" else "marker"); put("tracking", tracking.name); put("sightings", sightings.size)
        put("drift_mm", res.driftMm); put("drift_deg", res.driftDeg); put("status", res.status.name); put("time_to_acquire_ms", ms)
        putJsonArray("residuals") { res.residuals.forEach { addJsonObject { put("reference_id", it.referenceId); put("error_mm", it.errorMm) } } }
        putJsonObject("device") { put("id", o["device"] ?: "replay"); put("model", "replay (simulated sightings)") }
    }
    val posted = http.send("POST", "/api/jobs/$job/alignment-checks", body.toString().toByteArray(), "application/json")
    return buildJsonObject {
        put("revision", pkg["revision"]!!); put("glb_ok", glbOk); put("local_status", res.status.name)
        putJsonArray("local_reasons") { res.reasons.forEach { add(it) } }
        put("max_error_mm", res.maxErrorMm ?: -1.0); put("http", posted.status); put("server", Json.parseToJsonElement(posted.body))
    }
}
