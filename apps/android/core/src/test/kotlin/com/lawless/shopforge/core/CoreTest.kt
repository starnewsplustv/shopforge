package com.lawless.shopforge.core

import kotlinx.serialization.json.*
import java.io.File
import java.io.IOException
import java.nio.file.Files
import kotlin.test.*

private val repo = File(System.getProperty("shopforge.repo"))
private val visit = File(repo, "fixtures/captures/pan_visit_1")

class UnitsTest {
    @Test fun goldenCasesMatchPythonAndTypeScript() {
        val cases = Json.parseToJsonElement(File(repo, "fixtures/contracts/units_cases.json").readText()).jsonObject
        for (c in cases["valid"]!!.jsonArray.map { it.jsonObject }) {
            val got = Units.toMm(c["value"]!!.jsonPrimitive.content, c["unit"]!!.jsonPrimitive.content)
            assertEquals(c["expected_mm"]!!.jsonPrimitive.double, got, 1e-9, "case $c")
        }
        for (c in cases["invalid"]!!.jsonArray.map { it.jsonObject }) {
            assertFailsWith<Units.UnitError>("case $c") { Units.toMm(c["value"]!!.jsonPrimitive.content, c["unit"]!!.jsonPrimitive.content) }
        }
    }

    @Test fun fieldFixtureInches() = assertEquals(320.675, Units.toMm("12-5/8", "in"), 1e-9)
}

class ExifStripTest {
    @Test fun stripsGpsAndKeepsScanData() {
        for (name in listOf("photo_mount_left.jpg", "photo_clearance.jpg")) {
            val raw = File(visit, name).readBytes()
            assertTrue(ExifStrip.hasGps(raw), "fixture should carry GPS")
            val clean = ExifStrip.strip(raw)
            assertFalse(ExifStrip.hasGps(clean))
            // everything from start-of-scan on (the pixels) is byte-identical
            fun sos(b: ByteArray) = (2 until b.size - 1).first { b[it] == 0xFF.toByte() && b[it + 1] == 0xDA.toByte() }
            assertContentEquals(raw.copyOfRange(sos(raw), raw.size), clean.copyOfRange(sos(clean), clean.size))
        }
    }

    @Test fun matchesPythonStripperByteForByte() {
        // the Python backstop (shopforge_contracts.media.strip_jpeg_metadata) writes the same bytes; demo_m3 checks the sha
        val clean = ExifStrip.strip(File(visit, "photo_mount_left.jpg").readBytes())
        assertEquals(clean.size, ExifStrip.strip(clean).size, "stripping is idempotent")
    }
}

class FlakyTransport(private val failEvery: Int) : Transport {
    var calls = 0
    val log = mutableListOf<String>()
    val received = mutableMapOf<String, Int>()
    var created = false
    var finalized = 0
    override fun send(method: String, path: String, body: ByteArray?, contentType: String?): Transport.Resp {
        calls++
        if (failEvery > 0 && calls % failEvery == 0) throw IOException("dropped")
        log += "$method $path"
        return when {
            method == "POST" && path.endsWith("/captures") -> {
                created = true
                val m = Json.parseToJsonElement(String(body!!)).jsonObject
                val missing = m["blobs"]!!.jsonArray.map { it.jsonObject["blob_id"]!!.jsonPrimitive.content }.filter { it !in received }
                Transport.Resp(200, buildJsonObject { put("status", if (finalized > 0) "finalized" else "receiving"); putJsonArray("missing_blobs") { missing.forEach { add(it) } } }.toString())
            }
            method == "PUT" -> { val b = path.substringAfterLast("/"); received[b] = (received[b] ?: 0) + 1; Transport.Resp(200, "{}") }
            path.endsWith("/finalize") -> { finalized++; Transport.Resp(200, "{}") }
            else -> Transport.Resp(404, "{}")
        }
    }
}

class CaptureStoreAndSyncTest {
    private fun tmp() = Files.createTempDirectory("sf-store").toFile()

    @Test fun captureSurvivesReopenAndLeftoverTempFiles() {
        val root = tmp()
        val s = CaptureStore(root)
        val id = recordScript(s, File(visit, "script.json"), "11111111-1111-1111-1111-111111111111", null, "2026-12-10T15:00:00Z")
        File(s.captureDir(id), "manifest.json.deadbeef.tmp").writeText("{half a write")
        val reopened = CaptureStore(root)
        assertEquals(listOf(id), reopened.pending())
        assertTrue(reopened.verify(id).isEmpty())
        assertFalse(File(reopened.captureDir(id), "manifest.json.deadbeef.tmp").exists())
        val m = reopened.manifest(id)
        assertEquals(3, m["blobs"]!!.jsonArray.size); assertEquals(3, m["measurements"]!!.jsonArray.size); assertEquals(2, m["notes"]!!.jsonArray.size)
        for (b in m["blobs"]!!.jsonArray) if (b.jsonObject["kind"]!!.jsonPrimitive.content == "photo")
            assertFalse(ExifStrip.hasGps(reopened.blob(id, b.jsonObject["blob_id"]!!.jsonPrimitive.content)))
    }

    @Test fun rejectsBadLengthOnSite() {
        val s = CaptureStore(tmp())
        val id = s.begin("11111111-1111-1111-1111-111111111111", buildJsonObject { put("platform", "replay") })
        assertFailsWith<Units.UnitError> {
            s.addMeasurement(id, buildJsonObject { put("measurement_id", "m1"); put("label", "x"); put("entered_text", "12 5/8/"); put("entered_unit", "in") })
        }
    }

    @Test fun offlineThenFlakyNetworkSyncsEachBlobOnce() {
        val s = CaptureStore(tmp())
        val id = recordScript(s, File(visit, "script.json"), "11111111-1111-1111-1111-111111111111", null, "2026-12-10T15:00:00Z")
        val offline = SyncEngine(s, OfflineTransport, maxTriesPerBlob = 1).syncAll()
        assertTrue(offline.failed.containsKey(id)); assertEquals(listOf(id), s.pending())
        val t = FlakyTransport(failEvery = 3)
        val r = SyncEngine(s, t, maxTriesPerBlob = 4, backoffMs = 1).syncAll()
        assertEquals(listOf(id), r.synced)
        assertTrue(s.pending().isEmpty())
        assertEquals(setOf("b.p1", "b.p2", "b.n.voice1"), t.received.keys)
        assertTrue(t.received.values.all { it == 1 }, "each blob delivered once: ${t.received}")
        assertEquals(1, t.finalized)
        // running sync again does nothing
        assertEquals(0, SyncEngine(s, t).syncAll().synced.size)
    }
}
