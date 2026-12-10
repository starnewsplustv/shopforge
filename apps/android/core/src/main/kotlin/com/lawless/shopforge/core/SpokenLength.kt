package com.lawless.shopforge.core

/**
 * Voice-assisted entry for the pilot's typed-vs-voice comparison.
 *
 * Turns what speech recognition heard ("twelve and five eighths inches", "10 point 2 mil",
 * "2 feet 3 and a half") into the same entered text and unit a tech would type ("12-5/8", "in").
 * The tech sees the result and confirms it; nothing is saved from the voice alone.
 * Returns null when it cannot read one length. [Heard.unit] is null when no unit was said, so the
 * app asks for one instead of guessing. The result goes through [Units.toMm] like typed entry.
 */
object SpokenLength {
    data class Heard(val enteredText: String, val unit: String?)

    private val ones = mapOf("zero" to 0, "oh" to 0, "one" to 1, "two" to 2, "three" to 3, "four" to 4, "five" to 5, "six" to 6, "seven" to 7,
        "eight" to 8, "nine" to 9, "ten" to 10, "eleven" to 11, "twelve" to 12, "thirteen" to 13, "fourteen" to 14, "fifteen" to 15,
        "sixteen" to 16, "seventeen" to 17, "eighteen" to 18, "nineteen" to 19)
    private val tens = mapOf("twenty" to 20, "thirty" to 30, "forty" to 40, "fifty" to 50, "sixty" to 60, "seventy" to 70, "eighty" to 80, "ninety" to 90)
    private val denoms = mapOf("half" to 2, "halves" to 2, "quarter" to 4, "quarters" to 4, "fourth" to 4, "fourths" to 4, "eighth" to 8, "eighths" to 8,
        "sixteenth" to 16, "sixteenths" to 16, "thirtysecond" to 32, "thirtyseconds" to 32, "sixtyfourth" to 64, "sixtyfourths" to 64)
    private val units = mapOf("inch" to "in", "inches" to "in", "in" to "in", "\"" to "in",
        "millimeter" to "mm", "millimeters" to "mm", "millimetre" to "mm", "millimetres" to "mm", "mm" to "mm", "mil" to "mm", "mils" to "mm",
        "centimeter" to "cm", "centimeters" to "cm", "centimetre" to "cm", "centimetres" to "cm", "cm" to "cm",
        "meter" to "m", "meters" to "m", "metre" to "m", "metres" to "m")
    private val feetWords = setOf("foot", "feet", "ft", "'")
    private val filler = setOf("and", "a", "an", "of", "is", "its", "about", "exactly", "call", "it")

    private fun tokens(heard: String): List<String> = heard.lowercase()
        .replace(Regex("""thirty[\s-]seconds?""")) { if (it.value.endsWith("s")) "thirtyseconds" else "thirtysecond" }
        .replace(Regex("""sixty[\s-]fourths?""")) { if (it.value.endsWith("s")) "sixtyfourths" else "sixtyfourth" }
        .replace(Regex("""(\d)\s*/\s*(\d)"""), "$1/$2")
        .replace(Regex("""(\d)(mm|cm|in|ft)\b"""), "$1 $2")
        .replace("\"", " \" ").replace("'", " ' ").replace("’", " ' ")
        .replace(Regex("""(?<=[a-z])-(?=[a-z])"""), " ").replace(",", " ")
        .split(Regex("""\s+""")).filter { it.isNotBlank() && it !in filler }

    private class P(val t: List<String>) {
        var i = 0
        fun peek() = t.getOrNull(i)

        fun whole(): Long? {
            peek()?.let { if (it.matches(Regex("""\d+"""))) { i++; return it.toLong() } }
            // "twelve five eighths" is 12 then 5/8, not 17: a ones word only follows a tens word or "hundred"
            var total = 0L; var cur = 0L; var any = false; var last = ""
            loop@ while (i < t.size) {
                val w = t[i]
                when {
                    w in ones -> {
                        val v = ones.getValue(w)
                        if (any && !((last == "tens" && v in 1..9) || last == "hundred" || last == "thousand")) break@loop
                        cur += v; any = true; last = "ones"
                    }
                    w in tens -> {
                        if (any && last != "hundred" && last != "thousand") break@loop
                        cur += tens.getValue(w); any = true; last = "tens"
                    }
                    w == "hundred" && any && last != "hundred" -> { cur *= 100; last = "hundred" }
                    w == "thousand" && any && last != "thousand" -> { total += cur * 1000; cur = 0; last = "thousand" }
                    else -> break@loop
                }
                i++
            }
            return if (any) total + cur else null
        }

        /** "half", "five eighths", "3 sixteenths", "1/4" -> "n/d" */
        fun fraction(): String? {
            val save = i
            peek()?.let { if (it.matches(Regex("""\d+/\d+"""))) { i++; return it } }
            if (peek() in denoms) { val d = denoms.getValue(t[i]); i++; return "1/$d" }
            val n = whole()
            // "five eighths" is 5/8 but "three half" (from "three and a half") is 3 then 1/2: plural only after n > 1
            val w = peek()
            if (n != null && w in denoms && (n == 1L) == !w!!.endsWith("s")) { i++; return "$n/${denoms.getValue(w)}" }
            i = save
            return null
        }

        fun number(): String? {
            peek()?.let { if (it.matches(Regex("""\d+\.\d+|\.\d+"""))) { i++; return it } }
            fraction()?.let { return it }
            val w = whole() ?: return null
            if (peek() == "point") {
                i++
                val digits = StringBuilder()
                while (i < t.size) {
                    val d = t[i].takeIf { it.matches(Regex("""\d+""")) } ?: ones[t[i]]?.takeIf { it < 10 }?.toString() ?: break
                    digits.append(d); i++
                }
                return if (digits.isEmpty()) null else "$w.$digits"
            }
            return fraction()?.let { "$w-$it" } ?: "$w"
        }
    }

    fun parse(heard: String): Heard? {
        val p = P(tokens(heard))
        var text = p.number() ?: return null
        var unit: String? = null
        if (p.peek() in feetWords) {
            p.i++
            val feet = text.toLongOrNull() ?: return null
            val inches = if (p.peek() != null && p.peek() !in units) p.number() ?: return null else "0"
            text = addInches(feet * 12, inches) ?: return null
            unit = "in"
        }
        p.peek()?.let { u ->
            val said = units[u] ?: return null
            if (unit != null && said != unit) return null
            unit = said; p.i++
        }
        if (p.i != p.t.size) return null
        return try {
            Units.toMm(text, unit ?: "mm")
            Heard(text, unit)
        } catch (e: IllegalArgumentException) {
            null
        }
    }

    private fun addInches(base: Long, text: String): String? {
        val m = Regex("""^(?:(\d+)-)?(\d+)/(\d+)$|^(\d+)$""").matchEntire(text) ?: return null
        val g = m.groupValues
        return if (g[4].isNotEmpty()) "${base + g[4].toLong()}" else "${base + (g[1].toLongOrNull() ?: 0)}-${g[2]}/${g[3]}"
    }
}
