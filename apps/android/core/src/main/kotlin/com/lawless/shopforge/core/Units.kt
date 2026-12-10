package com.lawless.shopforge.core

import java.math.BigInteger

/** Exact rational length parsing; the third decoder of fixtures/contracts/units_cases.json (Python, TypeScript, Kotlin). */
object Units {
    class UnitError(val code: String, message: String) : IllegalArgumentException(message)

    private data class Frac(val n: BigInteger, val d: BigInteger) {
        operator fun plus(o: Frac) = Frac(n * o.d + o.n * d, d * o.d)
        operator fun times(o: Frac) = Frac(n * o.n, d * o.d)
        fun neg() = Frac(n.negate(), d)
        fun toDouble(): Double = java.math.BigDecimal(n).divide(java.math.BigDecimal(d), java.math.MathContext.DECIMAL128).toDouble()
    }

    private val mmPer = mapOf(
        "mm" to Frac(BigInteger.ONE, BigInteger.ONE),
        "cm" to Frac(BigInteger.TEN, BigInteger.ONE),
        "m" to Frac(BigInteger.valueOf(1000), BigInteger.ONE),
        "in" to Frac(BigInteger.valueOf(254), BigInteger.TEN),
    )
    private const val DEC = """\d+(?:\.\d*)?|\.\d+"""
    private const val FR = """\d+/\d+"""
    private val pattern = Regex("""^\s*(-)?\s*(?:(\d+)(?:-|\s+)($FR)|($FR)|($DEC))\s*$""")

    private fun dec(s: String): Frac {
        val bd = java.math.BigDecimal(s)
        val scale = maxOf(bd.scale(), 0)
        return Frac(bd.movePointRight(scale).toBigIntegerExact(), BigInteger.TEN.pow(scale))
    }

    private fun frac(s: String): Frac {
        val (a, b) = s.split("/").map { BigInteger(it) }
        if (b.signum() == 0) throw UnitError("INVALID_LENGTH", "zero denominator")
        return Frac(a, b)
    }

    private fun magnitude(text: String): Frac {
        val m = pattern.matchEntire(text) ?: throw UnitError("INVALID_LENGTH", "cannot parse length '$text'")
        val g = m.groupValues
        val mag = when {
            g[3].isNotEmpty() -> Frac(BigInteger(g[2]), BigInteger.ONE) + frac(g[3])
            g[4].isNotEmpty() -> frac(g[4])
            else -> dec(g[5])
        }
        return if (g[1].isNotEmpty()) mag.neg() else mag
    }

    /** Parse [value] (a string like "5-1/2" or a JSON number rendered as text) in [unit]; mm rounded to 1e-9. */
    fun toMm(value: String, unit: String): Double {
        val f = mmPer[unit] ?: throw UnitError("UNSUPPORTED_UNIT", "unsupported unit '$unit'")
        val mm = (magnitude(value) * f).toDouble()
        return Math.round(mm * 1e9) / 1e9
    }
}
