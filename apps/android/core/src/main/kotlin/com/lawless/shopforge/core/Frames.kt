package com.lawless.shopforge.core

import kotlin.math.*

/**
 * 4x4 matrix, column vectors, stored column-major (same layout as ARCore Pose.toMatrix, glTF, Three.js).
 * See docs/conventions.md and shopforge_contracts/frames.py for the frame definitions.
 */
class Mat4(val m: DoubleArray) {
    init { require(m.size == 16) }
    operator fun get(r: Int, c: Int) = m[c * 4 + r]
    operator fun times(o: Mat4) = Mat4(DoubleArray(16) { i -> val c = i / 4; val r = i % 4; (0 until 4).sumOf { k -> this[r, k] * o[k, c] } })
    fun apply(p: DoubleArray) = DoubleArray(3) { r -> this[r, 0] * p[0] + this[r, 1] * p[1] + this[r, 2] * p[2] + this[r, 3] }
    fun translation() = doubleArrayOf(this[0, 3], this[1, 3], this[2, 3])

    /** Inverse of a rigid transform with uniform scale s: (sR, t)^-1 = (R^T / s, -R^T t / s). */
    fun inverseSimilarity(): Mat4 {
        val s2 = this[0, 0] * this[0, 0] + this[1, 0] * this[1, 0] + this[2, 0] * this[2, 0]
        val out = DoubleArray(16)
        for (r in 0 until 3) for (c in 0 until 3) out[c * 4 + r] = this[c, r] / s2
        for (r in 0 until 3) out[12 + r] = -(0 until 3).sumOf { k -> out[k * 4 + r] * this[k, 3] }
        out[15] = 1.0
        return Mat4(out)
    }

    companion object {
        fun of(colMajor: List<Double>) = Mat4(colMajor.toDoubleArray())
        val IDENTITY get() = Mat4(doubleArrayOf(1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0))

        /** R = Rz * Ry * Rx (degrees), then translate by t. */
        fun rigid(rxDeg: Double = 0.0, ryDeg: Double = 0.0, rzDeg: Double = 0.0, t: DoubleArray = DoubleArray(3)): Mat4 {
            val (a, b, c) = listOf(rxDeg, ryDeg, rzDeg).map { Math.toRadians(it) }
            val rx = arrayOf(doubleArrayOf(1.0, 0.0, 0.0), doubleArrayOf(0.0, cos(a), -sin(a)), doubleArrayOf(0.0, sin(a), cos(a)))
            val ry = arrayOf(doubleArrayOf(cos(b), 0.0, sin(b)), doubleArrayOf(0.0, 1.0, 0.0), doubleArrayOf(-sin(b), 0.0, cos(b)))
            val rz = arrayOf(doubleArrayOf(cos(c), -sin(c), 0.0), doubleArrayOf(sin(c), cos(c), 0.0), doubleArrayOf(0.0, 0.0, 1.0))
            fun mm(x: Array<DoubleArray>, y: Array<DoubleArray>) = Array(3) { i -> DoubleArray(3) { j -> (0 until 3).sumOf { k -> x[i][k] * y[k][j] } } }
            val r = mm(rz, mm(ry, rx))
            return Mat4(DoubleArray(16) { i -> val col = i / 4; val row = i % 4
                when { row == 3 -> if (col == 3) 1.0 else 0.0; col == 3 -> t[row]; else -> r[row][col] } })
        }
    }
}

object Frames {
    /** (x, y, z) mm Z-up -> (x, z, -y) m Y-up. The ARCore image frame and glTF both use the right-hand side. */
    val Y_UP_M_FROM_Z_UP_MM = Mat4(doubleArrayOf(0.001, 0.0, 0.0, 0.0, 0.0, 0.0, -0.001, 0.0, 0.0, 0.001, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0))

    /** T_session_from_job = T_session_from_image x C x T_marker_from_job */
    fun sessionFromJob(sessionFromImage: Mat4, markerFromJob: Mat4) = sessionFromImage * Y_UP_M_FROM_Z_UP_MM * markerFromJob

    /** Model matrix for the revision GLB (vertices already C x p_job). */
    fun glbModelMatrix(sessionFromJob: Mat4) = sessionFromJob * Y_UP_M_FROM_Z_UP_MM.inverseSimilarity()

    fun dist(a: DoubleArray, b: DoubleArray) = sqrt((0 until 3).sumOf { (a[it] - b[it]).pow(2) })

    /** Angle between the rotation parts of two transforms with the same scale, degrees. */
    fun angleDeg(a: Mat4, b: Mat4): Double {
        val s = sqrt(a[0, 0].pow(2) + a[1, 0].pow(2) + a[2, 0].pow(2)) * sqrt(b[0, 0].pow(2) + b[1, 0].pow(2) + b[2, 0].pow(2))
        val tr = (0 until 3).sumOf { i -> (0 until 3).sumOf { k -> a[k, i] * b[k, i] } } / s
        return Math.toDegrees(acos(((tr - 1) / 2).coerceIn(-1.0, 1.0)))
    }
}
