package com.lawless.shopforge.core

/**
 * Return-visit alignment gate. Detecting the marker is not enough: a marker that was bumped is still
 * detected. The overlay counts as VERIFIED only when
 *   - tracking is NORMAL,
 *   - the marker has been seen at least [minSightings] times and those sightings agree (drift),
 *   - every independent reference point (measured separately, never used to align) lands within
 *     the trial threshold of where the tech actually finds it on the machine.
 * Anything else is UNVERIFIED with reasons, and the UI prompts for realignment. A manual alignment is
 * always MANUAL, never verified. These are AR preview gates; they are not fabrication tolerances.
 */
object Alignment {
    enum class Tracking { NORMAL, LIMITED, NONE }
    enum class Status { VERIFIED, UNVERIFIED, MANUAL }

    data class Thresholds(val residualMm: Double = 10.0, val driftMm: Double = 5.0, val driftDeg: Double = 1.0, val minSightings: Int = 3)
    data class Reference(val id: String, val jobMm: DoubleArray)
    /** Where the tech actually found reference [id] in this session (hit test on the physical point), metres. */
    data class Observation(val id: String, val sessionM: DoubleArray)
    data class Residual(val referenceId: String, val errorMm: Double)
    data class Result(val status: Status, val sessionFromJob: Mat4, val residuals: List<Residual>, val driftMm: Double, val driftDeg: Double,
                      val reasons: List<String>) {
        val maxErrorMm get() = residuals.maxOfOrNull { it.errorMm }
    }

    /** Fuse repeated marker sightings: use the latest, report the spread against it. */
    fun fuse(sightings: List<Mat4>, markerFromJob: Mat4): Triple<Mat4, Double, Double> {
        require(sightings.isNotEmpty())
        val poses = sightings.map { Frames.sessionFromJob(it, markerFromJob) }
        val last = poses.last()
        val drift = poses.maxOf { Frames.dist(it.translation(), last.translation()) } * 1000
        val ang = poses.maxOf { Frames.angleDeg(it, last) }
        return Triple(last, drift, ang)
    }

    fun check(
        sightings: List<Mat4>, markerFromJob: Mat4, tracking: Tracking, references: List<Reference>, observations: List<Observation>,
        t: Thresholds = Thresholds(), manual: Mat4? = null,
    ): Result {
        val reasons = mutableListOf<String>()
        val (sfj, drift, ang) = if (manual != null) Triple(manual, 0.0, 0.0) else fuse(sightings, markerFromJob)
        val byId = references.associateBy { it.id }
        val residuals = observations.mapNotNull { o -> byId[o.id]?.let { Residual(o.id, Frames.dist(sfj.apply(it.jobMm), o.sessionM) * 1000) } }
        if (manual != null) reasons += "manual alignment: for discussion only"
        if (tracking != Tracking.NORMAL) reasons += "tracking $tracking"
        if (manual == null && sightings.size < t.minSightings) reasons += "marker seen ${sightings.size}x, need ${t.minSightings}"
        if (drift > t.driftMm || ang > t.driftDeg) reasons += "marker sightings disagree by %.1f mm / %.2f deg".format(drift, ang)
        if (residuals.isEmpty()) reasons += "no independent reference point checked"
        residuals.filter { it.errorMm > t.residualMm }.forEach { reasons += "reference ${it.referenceId} off by %.1f mm (limit %.0f)".format(it.errorMm, t.residualMm) }
        val status = when { manual != null -> Status.MANUAL; reasons.isEmpty() -> Status.VERIFIED; else -> Status.UNVERIFIED }
        return Result(status, sfj, residuals, drift, ang, reasons)
    }
}
