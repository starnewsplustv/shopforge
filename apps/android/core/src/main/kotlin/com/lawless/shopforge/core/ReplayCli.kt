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
 *   status  --store DIR
 *   sync    --store DIR --api URL --token TOKEN [--halt-after-blobs N]
 *       N > 0: die right after the server accepts blob N, before the phone records it
 */
fun main(args: Array<String>) {
    val cmd = args.firstOrNull() ?: usage()
    val flags = args.filter { it == "--halt" }.toSet()
    val opts = args.drop(1).filter { it !in flags }.chunked(2).associate { (k, v) -> k.removePrefix("--") to v }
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
