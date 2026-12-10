package com.lawless.shopforge.core

import kotlinx.serialization.json.*
import java.io.File
import kotlin.test.*

private val repo = File(System.getProperty("shopforge.repo"))

class FramesTest {
    private val doc = Json.parseToJsonElement(File(repo, "fixtures/contracts/transform_cases.json").readText()).jsonObject
    private fun mat(e: JsonElement) = Mat4.of(e.jsonArray.map { it.jsonPrimitive.double })
    private fun vec(e: JsonElement) = e.jsonArray.map { it.jsonPrimitive.double }.toDoubleArray()

    @Test fun goldenCasesMatchPythonAndTypeScript() {
        assertContentEquals(mat(doc["y_up_m_from_z_up_mm"]!!).m, Frames.Y_UP_M_FROM_Z_UP_MM.m)
        val pts = doc["points_job_mm"]!!.jsonObject
        for (c in (doc["hand_cases"]!!.jsonArray + doc["composite_cases"]!!.jsonArray).map { it.jsonObject }) {
            val sfj = Frames.sessionFromJob(mat(c["session_from_image"]!!), mat(c["marker_from_job"]!!))
            for ((k, want) in c["points_session_m"]!!.jsonObject) {
                val got = sfj.apply(vec(pts[k]!!))
                vec(want).forEachIndexed { i, w -> assertEquals(w, got[i], 1e-12, "${c["name"]} $k") }
            }
            assertEquals(0.1, Frames.dist(sfj.apply(vec(pts["origin"]!!)), sfj.apply(vec(pts["x100"]!!))), 1e-12)
        }
    }

    @Test fun glbModelMatrixPlacesGlbVerticesLikeJobPoints() {
        val sfj = Frames.sessionFromJob(Mat4.rigid(10.0, 20.0, 30.0, doubleArrayOf(1.0, 2.0, 3.0)), Mat4.rigid(rxDeg = 90.0, t = doubleArrayOf(-5.0, 7.0, 0.0)))
        val pJob = doubleArrayOf(20.0, 30.0, 3.0)
        val glbVertex = Frames.Y_UP_M_FROM_Z_UP_MM.apply(pJob)  // what the CAD worker writes into the GLB
        val a = Frames.glbModelMatrix(sfj).apply(glbVertex); val b = sfj.apply(pJob)
        for (i in 0 until 3) assertEquals(b[i], a[i], 1e-12)
    }

    @Test fun inverseRoundTrip() {
        val m = Frames.sessionFromJob(Mat4.rigid(3.0, -40.0, 12.0, doubleArrayOf(0.2, 1.0, -3.0)), Mat4.rigid(90.0, 0.0, -90.0, doubleArrayOf(10.0, 20.0, 30.0)))
        val id = m * m.inverseSimilarity()
        for (i in 0 until 16) assertEquals(Mat4.IDENTITY.m[i], id.m[i], 1e-12)
    }
}

class AlignmentTest {
    private val mfj = ArBenchmark.markerFromJob
    private val sfi = Mat4.rigid(5.0, 120.0, -3.0, doubleArrayOf(0.7, 0.1, -1.4))
    private val truth = Frames.sessionFromJob(sfi, mfj)
    private val obs = ArBenchmark.references.map { Alignment.Observation(it.id, truth.apply(it.jobMm)) }

    @Test fun cleanSightingsVerify() {
        val r = Alignment.check(List(3) { sfi }, mfj, Alignment.Tracking.NORMAL, ArBenchmark.references, obs)
        assertEquals(Alignment.Status.VERIFIED, r.status, r.reasons.toString())
        assertTrue(r.maxErrorMm!! < 1e-6)
    }

    @Test fun movedMarkerIsCaughtByIndependentReferences() {
        // marker bumped 12 mm after the origin was stored; it is still detected perfectly
        val bumped = Frames.sessionFromJob(sfi, Mat4.rigid(t = doubleArrayOf(12.0, 0.0, 0.0)) * mfj)
        val bumpedImage = bumped * mfj.inverseSimilarity() * Frames.Y_UP_M_FROM_Z_UP_MM.inverseSimilarity()
        val r = Alignment.check(List(3) { bumpedImage }, mfj, Alignment.Tracking.NORMAL, ArBenchmark.references, obs)
        assertEquals(Alignment.Status.UNVERIFIED, r.status)
        assertTrue(r.reasons.any { "off by" in it }, r.reasons.toString())
    }

    @Test fun degradedTrackingFewSightingsAndManualNeverVerify() {
        assertEquals(Alignment.Status.UNVERIFIED, Alignment.check(List(3) { sfi }, mfj, Alignment.Tracking.LIMITED, ArBenchmark.references, obs).status)
        assertEquals(Alignment.Status.UNVERIFIED, Alignment.check(listOf(sfi), mfj, Alignment.Tracking.NORMAL, ArBenchmark.references, obs).status)
        assertEquals(Alignment.Status.UNVERIFIED, Alignment.check(List(3) { sfi }, mfj, Alignment.Tracking.NORMAL, ArBenchmark.references, emptyList()).status)
        assertEquals(Alignment.Status.MANUAL, Alignment.check(emptyList(), mfj, Alignment.Tracking.NORMAL, ArBenchmark.references, obs, manual = truth).status)
    }

    @Test fun twoDevicesInSeparateSessionsAgreeInJobFrame() {
        // two phones, unrelated session origins, same physical marker
        val phones = listOf(sfi, Mat4.rigid(-8.0, -35.0, 2.0, doubleArrayOf(-3.0, 0.4, 2.2)))
        val inJob = phones.map { s ->
            val sfj = Frames.sessionFromJob(s, mfj)
            // a point each phone renders at job (300, 0, 50) -> back to job coordinates through that phone's own frame
            sfj.inverseSimilarity().apply(sfj.apply(doubleArrayOf(300.0, 0.0, 50.0)))
        }
        for (i in 0 until 3) assertEquals(inJob[0][i], inJob[1][i], 1e-9)
    }

    @Test fun simulatedBenchmarkBehavesAsExpected() {
        val res = ArBenchmark.run(trials = 30, seed = 3)["results"]!!.jsonArray.associateBy { it.jsonObject["setup"]!!.jsonPrimitive.content }
        val best = res["d0.5m-bright-matte"]!!.jsonObject
        assertTrue(best["verified_rate_of_acquired"]!!.jsonPrimitive.double > 0.9, best.toString())
        val moved = res["moved-marker-12mm"]!!.jsonObject
        assertEquals(0, moved["verified"]!!.jsonPrimitive.int, moved.toString())
        // the gate's job: never call an overlay verified when it is really off by more than the threshold
        assertEquals(0, res.values.sumOf { it.jsonObject["false_verified"]!!.jsonPrimitive.int })
    }
}
