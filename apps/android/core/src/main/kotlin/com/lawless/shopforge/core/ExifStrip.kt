package com.lawless.shopforge.core

import java.io.ByteArrayOutputStream

/**
 * Removes APP1..APP15 and COM segments (EXIF incl. GPS, XMP, IPTC, comments) from a JPEG
 * without re-encoding, so pixels stay byte-identical. Runs on the phone before a photo is
 * written to the capture store; the server rejects photos that still carry GPS.
 */
object ExifStrip {
    fun strip(data: ByteArray): ByteArray {
        require(data.size >= 4 && u(data, 0) == 0xFF && u(data, 1) == 0xD8) { "not a JPEG" }
        val out = ByteArrayOutputStream(data.size)
        out.write(data, 0, 2)
        var i = 2
        while (i + 4 <= data.size && u(data, i) == 0xFF) {
            val marker = u(data, i + 1)
            if (marker == 0xDA) break
            val len = (u(data, i + 2) shl 8) or u(data, i + 3)
            val drop = marker in 0xE1..0xEF || marker == 0xFE
            if (!drop) out.write(data, i, 2 + len)
            i += 2 + len
        }
        out.write(data, i, data.size - i)
        return out.toByteArray()
    }

    /** True if an EXIF block with a GPS IFD pointer (tag 0x8825) is present. */
    fun hasGps(data: ByteArray): Boolean {
        var i = 2
        while (i + 4 <= data.size && u(data, i) == 0xFF) {
            val marker = u(data, i + 1)
            if (marker == 0xDA || marker == 0xD9) return false
            val len = (u(data, i + 2) shl 8) or u(data, i + 3)
            if (marker == 0xE1 && String(data, i + 4, minOf(6, data.size - i - 4), Charsets.ISO_8859_1) == "Exif\u0000\u0000") {
                val t = i + 10
                val le = data[t] == 'I'.code.toByte()
                fun r16(o: Int) = if (le) u(data, t + o) or (u(data, t + o + 1) shl 8) else (u(data, t + o) shl 8) or u(data, t + o + 1)
                fun r32(o: Int) = if (le) r16(o) or (r16(o + 2) shl 16) else (r16(o) shl 16) or r16(o + 2)
                val ifd0 = r32(4)
                val n = r16(ifd0)
                for (k in 0 until n) if (r16(ifd0 + 2 + 12 * k) == 0x8825) return true
            }
            i += 2 + len
        }
        return false
    }

    private fun u(b: ByteArray, i: Int) = b[i].toInt() and 0xFF
}
