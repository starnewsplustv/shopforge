package com.lawless.shopforge.core

import kotlinx.serialization.json.*
import java.io.File
import java.io.FileOutputStream
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.time.Instant
import java.util.UUID

/**
 * Durable, file-based capture queue. Everything the tech records is on disk before the UI
 * confirms it, so airplane mode, a force quit or a dead battery loses nothing that was saved.
 *
 * Layout (one directory per capture):
 *   captures/<capture_id>/manifest.json   capture manifest v1 (rewritten atomically after each change)
 *   captures/<capture_id>/blobs/<blob_id> photo/audio bytes (written atomically, sha256 in the manifest)
 *   captures/<capture_id>/sync.json       what the server has acknowledged
 * Every write goes to a temp file, is fsynced, then atomically renamed over the target.
 */
class CaptureStore(val root: File) {
    private val json = Json { prettyPrint = false; encodeDefaults = true }
    private val dir get() = File(root, "captures").also { it.mkdirs() }

    init { cleanTemps() }

    private fun cleanTemps() {
        root.walkTopDown().filter { it.isFile && it.name.endsWith(".tmp") }.forEach { it.delete() }
    }

    fun captureDir(id: String) = File(dir, id)

    fun list(): List<String> = (dir.listFiles() ?: emptyArray()).filter { File(it, "manifest.json").exists() }.map { it.name }.sorted()

    fun manifest(id: String): JsonObject = json.parseToJsonElement(File(captureDir(id), "manifest.json").readText()).jsonObject
    fun manifestBytes(id: String): ByteArray = File(captureDir(id), "manifest.json").readBytes()
    fun blob(id: String, blobId: String): ByteArray = File(captureDir(id), "blobs/$blobId").readBytes()

    fun syncState(id: String): SyncState {
        val f = File(captureDir(id), "sync.json")
        if (!f.exists()) return SyncState()
        val o = json.parseToJsonElement(f.readText()).jsonObject
        return SyncState(
            sealed = o["sealed"]?.jsonPrimitive?.boolean ?: false,
            created = o["created"]?.jsonPrimitive?.boolean ?: false,
            uploaded = o["uploaded"]?.jsonArray?.map { it.jsonPrimitive.content }?.toSet() ?: emptySet(),
            finalized = o["finalized"]?.jsonPrimitive?.boolean ?: false,
            lastError = o["last_error"]?.jsonPrimitive?.contentOrNull,
            attempts = o["attempts"]?.jsonPrimitive?.int ?: 0,
        )
    }

    fun saveSync(id: String, s: SyncState) {
        val o = buildJsonObject {
            put("sealed", s.sealed); put("created", s.created); put("finalized", s.finalized); put("attempts", s.attempts)
            putJsonArray("uploaded") { s.uploaded.sorted().forEach { add(it) } }
            if (s.lastError != null) put("last_error", s.lastError)
        }
        atomicWrite(File(captureDir(id), "sync.json"), json.encodeToString(JsonObject.serializer(), o).toByteArray())
    }

    /** Pending = sealed by the tech and not yet finalized on the server. */
    fun pending(): List<String> = list().filter { syncState(it).let { s -> s.sealed && !s.finalized } }

    // ---------------------------------------------------------------- capture session (the phone UI calls these)
    fun begin(jobId: String, device: JsonObject, captureId: String = UUID.randomUUID().toString(), startedAt: String = Instant.now().toString()): String {
        val m = buildJsonObject {
            put("schema", "shopforge.capture_manifest/1"); put("capture_id", captureId); put("job_id", jobId)
            put("device", device); put("started_at", startedAt); put("coordinate_convention", "shopforge.job_frame/1")
            put("location_recorded", false)
            putJsonArray("blobs") {}; putJsonArray("photos") {}; putJsonArray("notes") {}
            putJsonArray("marked_features") {}; putJsonArray("measurements") {}
        }
        File(captureDir(captureId), "blobs").mkdirs()
        writeManifest(captureId, m)
        saveSync(captureId, SyncState())
        return captureId
    }

    private fun writeManifest(id: String, m: JsonObject) =
        atomicWrite(File(captureDir(id), "manifest.json"), json.encodeToString(JsonObject.serializer(), m).toByteArray())

    private fun append(id: String, key: String, item: JsonObject, extraBlob: JsonObject? = null) {
        check(!syncState(id).sealed) { "capture $id is sealed" }
        val m = manifest(id).toMutableMap()
        if (extraBlob != null) m["blobs"] = JsonArray(m["blobs"]!!.jsonArray + extraBlob)
        m[key] = JsonArray(m[key]!!.jsonArray + item)
        writeManifest(id, JsonObject(m))
    }

    private fun putBlob(id: String, blobId: String, bytes: ByteArray, mediaType: String, kind: String): JsonObject {
        atomicWrite(File(captureDir(id), "blobs/$blobId"), bytes)
        return buildJsonObject {
            put("blob_id", blobId); put("sha256", sha256(bytes)); put("bytes", bytes.size); put("media_type", mediaType); put("kind", kind)
        }
    }

    /** Store a photo. GPS/EXIF is stripped here, before the bytes ever reach disk or the network. */
    fun addPhoto(id: String, photoId: String, jpeg: ByteArray, width: Int, height: Int, takenAt: String, extra: JsonObject = JsonObject(emptyMap())) {
        val clean = ExifStrip.strip(jpeg)
        val blobId = "b.$photoId"
        val blob = putBlob(id, blobId, clean, "image/jpeg", "photo")
        append(id, "photos", JsonObject(buildJsonObject {
            put("photo_id", photoId); put("blob_id", blobId); put("width", width); put("height", height); put("taken_at", takenAt)
        } + extra), blob)
    }

    fun addVoiceNote(id: String, noteId: String, audio: ByteArray, mediaType: String, transcript: String?, anchor: JsonObject?, createdAt: String) {
        val blobId = "b.$noteId"
        val blob = putBlob(id, blobId, audio, mediaType, "audio")
        append(id, "notes", buildJsonObject {
            put("note_id", noteId); put("kind", "voice"); put("audio_blob_id", blobId); put("created_at", createdAt)
            if (transcript != null) put("transcript", transcript)
            if (anchor != null) put("anchor", anchor)
        }, blob)
    }

    fun addTextNote(id: String, noteId: String, text: String, anchor: JsonObject?, createdAt: String) =
        append(id, "notes", buildJsonObject {
            put("note_id", noteId); put("kind", "text"); put("text", text); put("created_at", createdAt)
            if (anchor != null) put("anchor", anchor)
        })

    fun addMark(id: String, mark: JsonObject) = append(id, "marked_features", mark)

    /** Validates the entered length with the shared parser before saving, so a typo is caught on site. */
    fun addMeasurement(id: String, m: JsonObject) {
        val unit = m["entered_unit"]!!.jsonPrimitive.content
        Units.toMm(m["entered_text"]!!.jsonPrimitive.content, unit)
        m["tolerance_text"]?.let { Units.toMm(it.jsonPrimitive.content, unit) }
        append(id, "measurements", m)
    }

    /** The tech taps "Done": the manifest is frozen and the capture joins the sync queue. */
    fun seal(id: String, finishedAt: String = Instant.now().toString()) {
        val m = manifest(id).toMutableMap()
        m["finished_at"] = JsonPrimitive(finishedAt)
        writeManifest(id, JsonObject(m))
        saveSync(id, syncState(id).copy(sealed = true))
    }

    /** Re-hash every blob against the manifest (run on reopen and before upload). */
    fun verify(id: String): List<String> = manifest(id)["blobs"]!!.jsonArray.mapNotNull { b ->
        val o = b.jsonObject
        val bid = o["blob_id"]!!.jsonPrimitive.content
        val f = File(captureDir(id), "blobs/$bid")
        when {
            !f.exists() -> "$bid missing"
            sha256(f.readBytes()) != o["sha256"]!!.jsonPrimitive.content -> "$bid corrupt"
            else -> null
        }
    }

    companion object {
        fun sha256(b: ByteArray): String = MessageDigest.getInstance("SHA-256").digest(b).joinToString("") { "%02x".format(it) }

        fun atomicWrite(target: File, bytes: ByteArray) {
            target.parentFile.mkdirs()
            val tmp = File(target.parentFile, target.name + "." + UUID.randomUUID() + ".tmp")
            FileOutputStream(tmp).use { it.write(bytes); it.fd.sync() }
            Files.move(tmp.toPath(), target.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
        }
    }
}

data class SyncState(
    val sealed: Boolean = false,
    val created: Boolean = false,
    val uploaded: Set<String> = emptySet(),
    val finalized: Boolean = false,
    val lastError: String? = null,
    val attempts: Int = 0,
)
