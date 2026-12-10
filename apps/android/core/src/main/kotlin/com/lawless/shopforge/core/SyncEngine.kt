package com.lawless.shopforge.core

import kotlinx.serialization.json.*
import java.io.IOException
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.time.Duration

/** HTTP seam so tests and the replay harness can cut the network. */
interface Transport {
    data class Resp(val status: Int, val body: String)
    fun send(method: String, path: String, body: ByteArray?, contentType: String?): Resp
}

class HttpTransport(private val base: String, private val token: String) : Transport {
    private val http = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).connectTimeout(Duration.ofSeconds(10)).proxy(java.net.ProxySelector.of(null)).build()
    override fun send(method: String, path: String, body: ByteArray?, contentType: String?): Transport.Resp {
        val b = HttpRequest.newBuilder(URI.create(base.trimEnd('/') + path)).timeout(Duration.ofSeconds(60))
            .header("Authorization", "Bearer $token")
        if (contentType != null) b.header("Content-Type", contentType)
        b.method(method, if (body != null) HttpRequest.BodyPublishers.ofByteArray(body) else HttpRequest.BodyPublishers.noBody())
        val r = http.send(b.build(), HttpResponse.BodyHandlers.ofString())
        return Transport.Resp(r.statusCode(), r.body())
    }
}

/** Airplane mode: every request fails like a dropped connection. */
object OfflineTransport : Transport {
    override fun send(method: String, path: String, body: ByteArray?, contentType: String?): Transport.Resp =
        throw IOException("network unreachable (airplane mode)")
}

/**
 * Pushes sealed captures to the server: create (idempotent on capture_id), upload each missing blob
 * (idempotent on blob_id + sha256), finalize (idempotent). Local state only records what the server
 * acknowledged, so a crash at any point is resumed by simply running sync again.
 */
class SyncEngine(
    private val store: CaptureStore,
    private val transport: Transport,
    private val maxTriesPerBlob: Int = 4,
    private val backoffMs: Long = 200,
    /** Test hook: called after the server accepted a blob and before local state records it. */
    private val afterBlobAccepted: (count: Int) -> Unit = {},
    private val log: (String) -> Unit = {},
) {
    data class Result(val synced: List<String>, val failed: Map<String, String>, val putRequests: Int)

    private val json = Json
    private var puts = 0
    private var accepted = 0

    fun syncAll(): Result {
        val ok = mutableListOf<String>()
        val failed = mutableMapOf<String, String>()
        for (id in store.pending()) {
            try {
                syncOne(id); ok += id
            } catch (e: Exception) {
                failed[id] = e.message ?: e.toString()
                store.saveSync(id, store.syncState(id).let { it.copy(lastError = failed[id], attempts = it.attempts + 1) })
                log("capture $id: ${failed[id]}")
                if (e is IOException) break  // network is down; stop and wait for connectivity
            }
        }
        return Result(ok, failed, puts)
    }

    private fun call(method: String, path: String, body: ByteArray?, ct: String?): Transport.Resp {
        var delay = backoffMs
        var last: IOException? = null
        repeat(maxTriesPerBlob) { attempt ->
            try {
                val r = transport.send(method, path, body, ct)
                if (r.status < 500) return r
                last = IOException("server ${r.status}")
            } catch (e: IOException) { last = e }
            if (attempt < maxTriesPerBlob - 1) { Thread.sleep(delay); delay *= 2 }
        }
        throw last!!
    }

    private fun syncOne(id: String) {
        val bad = store.verify(id)
        check(bad.isEmpty()) { "local files damaged: $bad" }
        val m = store.manifest(id)
        val jobId = m["job_id"]!!.jsonPrimitive.content
        val created = call("POST", "/api/jobs/$jobId/captures", store.manifestBytes(id), "application/json")
        if (created.status != 200) throw IllegalStateException("create refused ${created.status}: ${created.body}")
        var st = store.syncState(id).copy(created = true)
        store.saveSync(id, st)
        val cs = json.parseToJsonElement(created.body).jsonObject
        if (cs["status"]!!.jsonPrimitive.content != "finalized") {
            val missing = cs["missing_blobs"]!!.jsonArray.map { it.jsonPrimitive.content }
            val media = m["blobs"]!!.jsonArray.associate { it.jsonObject["blob_id"]!!.jsonPrimitive.content to it.jsonObject["media_type"]!!.jsonPrimitive.content }
            for (bid in missing) {
                puts++
                val r = call("PUT", "/api/captures/$id/blobs/$bid", store.blob(id, bid), media[bid])
                if (r.status != 200) throw IllegalStateException("upload $bid refused ${r.status}: ${r.body}")
                accepted++
                afterBlobAccepted(accepted)
                st = st.copy(uploaded = st.uploaded + bid)
                store.saveSync(id, st)
                log("uploaded $bid")
            }
            val f = call("POST", "/api/captures/$id/finalize", null, null)
            if (f.status != 200) throw IllegalStateException("finalize refused ${f.status}: ${f.body}")
        }
        store.saveSync(id, st.copy(finalized = true, lastError = null))
        log("capture $id finalized")
    }
}
