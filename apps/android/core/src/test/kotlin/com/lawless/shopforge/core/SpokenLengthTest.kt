package com.lawless.shopforge.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class SpokenLengthTest {
    private fun h(s: String) = SpokenLength.parse(s)

    @Test fun inchFractions() {
        assertEquals(SpokenLength.Heard("12-5/8", "in"), h("twelve and five eighths inches"))
        assertEquals(SpokenLength.Heard("12-5/8", "in"), h("12 5/8 inch"))
        assertEquals(SpokenLength.Heard("1/2", "in"), h("a half inch"))
        assertEquals(SpokenLength.Heard("3/4", "in"), h("three quarters of an inch"))
        assertEquals(SpokenLength.Heard("7-3/16", "in"), h("seven and three sixteenths inches"))
        assertEquals(SpokenLength.Heard("1-1/32", "in"), h("one and one thirty-second inch"))
        assertEquals(12.0 * 25.4 + 5.0 / 8 * 25.4, Units.toMm("12-5/8", "in"), 1e-9)
    }

    @Test fun metricAndDecimals() {
        assertEquals(SpokenLength.Heard("10.2", "mm"), h("ten point two mil"))
        assertEquals(SpokenLength.Heard("10.2", "mm"), h("10.2mm"))
        assertEquals(SpokenLength.Heard("343", "mm"), h("three hundred forty three millimeters"))
        assertEquals(SpokenLength.Heard("125", "mm"), h("one hundred twenty five millimetres"))
        assertEquals(SpokenLength.Heard("45", "cm"), h("forty-five centimeters"))
        assertEquals(SpokenLength.Heard("1205", "mm"), h("one thousand two hundred five mm"))
    }

    @Test fun feetAndInches() {
        assertEquals(SpokenLength.Heard("27-1/2", "in"), h("two feet three and a half"))
        assertEquals(SpokenLength.Heard("27-1/2", "in"), h("2 feet 3 and a half inches"))
        assertEquals(SpokenLength.Heard("36", "in"), h("three feet"))
        assertNull(h("two feet three millimeters"))  // mixed units: ask
    }

    @Test fun noUnitMeansAsk() {
        assertEquals(SpokenLength.Heard("12", null), h("twelve"))
        assertEquals(SpokenLength.Heard("5/8", null), h("five eighths"))
    }

    @Test fun refusesWhatItCannotRead() {
        assertNull(h(""))
        assertNull(h("about yay big"))
        assertNull(h("twelve inches and also make it wider"))
        assertNull(h("ten point mil"))
        assertNull(h("twelve twelve inches"))
    }
}
