package com.lawless.shopforge.core

import kotlinx.serialization.json.*
import kotlin.math.*
import kotlin.random.Random

/**
 * SIMULATED AR benchmark. It exercises the alignment gate (Alignment.check) and the logging and
 * statistics the brief asks for, using a noise model that is an ASSUMPTION, not a measurement.
 * The same setups and log format are what the device benchmark will fill with real sightings.
 *
 * Fixture (job mm, Z up): marker on the front face of a frame at (200, 0, 150), 4 independent
 * reference points measured by hand and never used for alignment.
 */
object ArBenchmark {
    val markerFromJob: Mat4 = Mat4.rigid(rxDeg = 90.0, t = doubleArrayOf(-200.0, -150.0, 0.0))  // marker origin at job (200, 0, 150), face toward -Y
    val references = listOf(
        Alignment.Reference("R1", doubleArrayOf(0.0, 0.0, 0.0)),
        Alignment.Reference("R2", doubleArrayOf(600.0, 0.0, 0.0)),
        Alignment.Reference("R3", doubleArrayOf(600.0, 400.0, 40.0)),
        Alignment.Reference("R4", doubleArrayOf(80.0, 380.0, 300.0)),
    )

    data class Setup(val name: String, val distanceM: Double, val light: String, val background: String, val markerMovedMm: Double = 0.0)

    val setups = buildList {
        for (d in listOf(0.5, 1.0, 2.0)) for (l in listOf("bright", "dim")) for (b in listOf("matte", "reflective")) add(Setup("d${d}m-$l-$b", d, l, b))
        add(Setup("moved-marker-12mm", 1.0, "bright", "matte", markerMovedMm = 12.0))
    }

    private fun gauss(r: Random) = sqrt(-2 * ln(1 - r.nextDouble())) * cos(2 * PI * r.nextDouble())

    /** Assumed noise model (documented in docs/ar-benchmark.md): grows with distance, dim light and reflective background. */
    private fun factors(s: Setup) = (if (s.light == "dim") 2.5 else 1.0) * (if (s.background == "reflective") 1.8 else 1.0)

    private fun noisy(r: Random, sigmaMm: Double, sigmaDeg: Double) =
        Mat4.rigid(gauss(r) * sigmaDeg, gauss(r) * sigmaDeg, gauss(r) * sigmaDeg, doubleArrayOf(gauss(r) * sigmaMm, gauss(r) * sigmaMm, gauss(r) * sigmaMm))

    fun run(trials: Int = 40, seed: Int = 7, t: Alignment.Thresholds = Alignment.Thresholds()): JsonObject {
        val r = Random(seed)
        val results = buildJsonArray {
            for (s in setups) {
                val f = factors(s)
                val trueErr = mutableListOf<Double>(); val resid = mutableListOf<Double>()
                var acquired = 0; var verified = 0; var falseVerified = 0; var degraded = 0; val reacquireMs = mutableListOf<Double>()
                val failures = mutableMapOf<String, Int>()
                repeat(trials) {
                    // cold restart: a new session with an arbitrary origin and heading
                    val sessionFromImageTrue = Mat4.rigid(r.nextDouble(-20.0, 20.0), r.nextDouble(-180.0, 180.0), r.nextDouble(-20.0, 20.0),
                        doubleArrayOf(r.nextDouble(-2.0, 2.0), r.nextDouble(-0.5, 0.5), r.nextDouble(-2.0, 2.0)))
                    // sessionFromImageTrue is the pose of the PHYSICAL marker. Moved setup: the marker was bumped
                    // by markerMovedMm and 2 deg after the job origin was stored, so the stored markerFromJob is stale.
                    val physicalMarkerFromJob = if (s.markerMovedMm > 0) Mat4.rigid(rzDeg = 2.0, t = doubleArrayOf(s.markerMovedMm, 0.0, 0.0)) * markerFromJob else markerFromJob
                    val trueSessionFromJob = Frames.sessionFromJob(sessionFromImageTrue, physicalMarkerFromJob)
                    // detection: each 33 ms frame succeeds with probability p
                    val p = (0.9 - 0.15 * s.distanceM - (if (s.background == "reflective") 0.25 else 0.0) - (if (s.light == "dim") 0.15 else 0.0)).coerceIn(0.05, 0.95)
                    var frames = 0; var hits = 0
                    val sightings = mutableListOf<Mat4>()
                    while (frames < 150 && hits < t.minSightings) {  // give up after 5 s
                        frames++
                        if (r.nextDouble() < p) {
                            hits++
                            val pos = 0.8 * s.distanceM * s.distanceM * f  // mm
                            val ang = 0.12 * s.distanceM * f              // deg
                            // noise is applied in the image frame (metres): convert mm sigma
                            sightings += sessionFromImageTrue * noisy(r, pos / 1000, ang)
                        }
                    }
                    if (hits < t.minSightings) { failures["no reacquisition in 5 s"] = (failures["no reacquisition in 5 s"] ?: 0) + 1; return@repeat }
                    acquired++; reacquireMs += frames * 33.3
                    val tracking = if (r.nextDouble() < (if (s.light == "dim") 0.10 else 0.0) + (if (s.background == "reflective") 0.10 else 0.0))
                        Alignment.Tracking.LIMITED.also { degraded++ } else Alignment.Tracking.NORMAL
                    // the tech taps each physical reference point; it is fixed to the machine (job frame)
                    val obs = references.map { ref ->
                        val hitSigma = 1.5 * s.distanceM / 1000
                        val p0 = trueSessionFromJob.apply(ref.jobMm)
                        Alignment.Observation(ref.id, DoubleArray(3) { p0[it] + gauss(r) * hitSigma })
                    }
                    val res = Alignment.check(sightings, markerFromJob, tracking, references, obs, t)
                    // true overlay error: predicted reference position vs where it really is
                    val te = references.maxOf { Frames.dist(res.sessionFromJob.apply(it.jobMm), trueSessionFromJob.apply(it.jobMm)) * 1000 }
                    trueErr += te
                    if (res.status == Alignment.Status.VERIFIED && te > t.residualMm) falseVerified++
                    resid += res.maxErrorMm ?: Double.NaN
                    if (res.status == Alignment.Status.VERIFIED) verified++
                    else res.reasons.forEach { reason -> val k = reason.substringBefore(" off by").substringBefore(" by ").take(40); failures[k] = (failures[k] ?: 0) + 1 }
                }
                fun med(x: List<Double>) = x.sorted().let { if (it.isEmpty()) null else it[it.size / 2] }
                addJsonObject {
                    put("setup", s.name); put("distance_m", s.distanceM); put("light", s.light); put("background", s.background)
                    put("marker_moved_mm", s.markerMovedMm); put("trials", trials)
                    put("reacquisition_rate", acquired.toDouble() / trials)
                    put("median_time_to_reacquire_ms", med(reacquireMs)?.roundTo(0))
                    put("tracking_degraded", degraded)
                    put("median_true_overlay_error_mm", med(trueErr)?.roundTo(2)); put("worst_true_overlay_error_mm", trueErr.maxOrNull()?.roundTo(2))
                    put("median_reference_residual_mm", med(resid)?.roundTo(2)); put("worst_reference_residual_mm", resid.maxOrNull()?.roundTo(2))
                    put("verified", verified); put("false_verified", falseVerified); put("verified_rate_of_acquired", if (acquired > 0) (verified.toDouble() / acquired).roundTo(3) else 0.0)
                    putJsonObject("not_verified_reasons") { failures.toSortedMap().forEach { (k, v) -> put(k, v) } }
                }
            }
        }
        return buildJsonObject {
            put("kind", "SIMULATION (assumed noise model, not device data)")
            put("seed", seed); put("threshold_residual_mm", t.residualMm); put("threshold_drift_mm", t.driftMm)
            put("results", results)
        }
    }

    private fun Double.roundTo(n: Int): Double { val p = 10.0.pow(n); return Math.round(this * p) / p }
}
