package org.surakshasetu.app.wire

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/**
 * The Kotlin codec must produce EXACTLY the bytes of backend/app/core/wire.py.
 * Same cases as backend/tests/test_wire.py; the extra vectors below were printed by the Python
 * codec (python 3.14, wire.py of 17 Oct) and pasted here. If wire.py changes, regenerate them.
 */
class WireTest {
    private val t0 = java.time.Instant.parse("2023-12-04T03:00:00Z").toEpochMilli()

    /** Same helper as test_wire.py: a person walking south-east, one fix every 15 min. */
    private fun fixes(n: Int, stepMin: Int = 15) = (0 until n).map { i ->
        Fix(t0 + stepMin * i * 60_000L, 12.9716 + 0.002 * i, 80.2209 - 0.0015 * i)
    }

    private fun line400() = (0 until 400).map { i ->
        doubleArrayOf(80.2209 + 0.0001 * i, 12.9716 + 0.00012 * i + 0.0003 * (i % 3))
    }

    // ---------- primitives ----------

    @Test fun zigzag() {
        for (n in longArrayOf(0, -1, 1, -2, 2, 123456, -123456, 1L shl 40, -(1L shl 40)))
            assertEquals(n, Wire.unzigzag(Wire.zigzag(n)))
        assertEquals(listOf(0L, 1L, 2L, 3L), listOf(0L, -1L, 1L, -2L).map { Wire.zigzag(it) })
    }

    @Test fun varint() {
        for (n in longArrayOf(0, 1, 127, 128, 300, 1L shl 31, 1L shl 56)) {
            val b = ByteBuf(); Wire.putVarint(b, n)
            assertEquals(n, Reader(b.toByteArray()).varint())
        }
        val b = ByteBuf(); Wire.putVarint(b, 300)
        assertArrayEquals(byteArrayOf(0xac.toByte(), 0x02), b.toByteArray())
    }

    @Test fun polylineMatchesGoogleReference() {
        val pts = listOf(doubleArrayOf(-120.2, 38.5), doubleArrayOf(-120.95, 40.7), doubleArrayOf(-126.453, 43.252))
        assertEquals("_p~iF~ps|U_ulLnnqC_mqNvxq`@", Wire.encodePolyline(pts))
        val back = Wire.decodePolyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
        for ((a, b) in back.zip(pts)) {
            assertEquals(b[0], a[0], 1e-5); assertEquals(b[1], a[1], 1e-5)
        }
        assertEquals("oodnAscshNsASsAS~ASsAS", Wire.encodePolyline(line400().take(5)))   // Python vector
    }

    // ---------- uplink ----------

    @Test fun fixedVectorFromTheSpec() {
        val u = Uplink(seq = 1, fixes = fixes(2), batteryPct = 42, stateV = 0)
        assertEquals("AQABACoCsL-FO5CsngGUodMHhAeQA6sC", Wire.b64e(Wire.encodeUplink(u)))
    }

    @Test fun pythonVectorsByteForByte() {
        assertEquals(
            "AQkHAyoUsL-FO5CsngGUodMHhAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sC" +
                "hAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sCFHdhdGVyIGF0IGNoZXN0IGxldmVs",
            Wire.b64e(Wire.encodeUplink(Uplink(seq = 7, fixes = fixes(20), batteryPct = 42, sos = true,
                note = "water at chest level", stateV = 3))),
        )
        assertEquals("AQYCAH8AHw", Wire.b64e(Wire.encodeUplink(Uplink(seq = 2, atShelter = 31, safe = true))))
        // A Tamil note longer than 120 bytes is cut at 120 BYTES (as Python does), big seq/state_v, low battery.
        assertEquals(
            "AQisAtH6yMIBBQGwv4U7kKyeAZSh0wd44K6u4K6-4K6f4K6_4K6v4K6_4K6y4K-NIOCuh-CusOCvgeCuleCvjeCuleCuv-CuseCvi-CuruCvjSDgrq7g" +
                "rr7grp_grr_grq_grr_grrLgr40g4K6H4K6w4K-B4K6V4K-N4K6V4K6_4K6x4K-L4K6u4K-NIOCu",
            Wire.b64e(Wire.encodeUplink(Uplink(seq = 300, fixes = fixes(1), batteryPct = 5,
                note = "மாடியில் இருக்கிறோம் ".repeat(6), stateV = 408042833))),
        )
    }

    @Test fun roundTripKeepsEverything() {
        val u = Uplink(seq = 7, fixes = fixes(20), batteryPct = 42, sos = true, note = "water at chest level", stateV = 3)
        val d = Wire.decodeUplink(Wire.encodeUplink(u))
        assertEquals(listOf<Any?>(7L, 42, true, false, "water at chest level", 3L),
            listOf<Any?>(d.seq, d.batteryPct, d.sos, d.safe, d.note, d.stateV))
        assertEquals(20, d.fixes.size)
        for ((a, b) in d.fixes.zip(u.fixes)) {
            assertEquals(b.atMs, a.atMs); assertEquals(b.lat, a.lat, 1e-5); assertEquals(b.lon, a.lon, 1e-5)
        }
    }

    @Test fun twentyFixesFitInOneSmsWorthOfBytes() {
        assertTrue(Wire.encodeUplink(Uplink(seq = 1, fixes = fixes(20), batteryPct = 50)).size < 140)
    }

    @Test fun unknownBatteryAndShelterFlag() {
        val d = Wire.decodeUplink(Wire.encodeUplink(Uplink(seq = 2, atShelter = 31, safe = true)))
        assertNull(d.batteryPct)
        assertEquals(31L, d.atShelter); assertTrue(d.safe); assertTrue(d.fixes.isEmpty())
    }

    @Test fun garbageIsRejected() {
        val bad = listOf(
            byteArrayOf(), byteArrayOf(2, 0), byteArrayOf(1, 0, 1, 0, 0x32, 5),
            byteArrayOf(1, 8, 1, 0, 0x32, 0, 0x7f),
        )
        for (b in bad) {
            try { Wire.decodeUplink(b); fail("accepted garbage ${b.toList()}") } catch (_: WireException) {}
        }
    }

    @Test fun smsSplitMatchesPythonAndEachTextDecodes() {
        val u = Uplink(seq = 10, fixes = fixes(60), batteryPct = 20, sos = true, note = "help")
        val texts = Wire.uplinkSms(u)
        assertEquals(
            listOf(
                "S2 AQAKABQRsL-FO5CsngGUodMHhAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sC",
                "S2 AQALABQR9LaGO6DhngGo-dIHhAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sC",
                "S2 AQAMABQRuK6HO7CWnwG80dIHhAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sC",
                "S2 AQkNABQJ_KWIO8DLnwHQqdIHhAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sChAeQA6sCBGhlbHA",
            ),
            texts,
        )
        var got = 0
        texts.forEachIndexed { i, t ->
            assertTrue(t.length <= Wire.SMS_MAX)
            val d = Wire.decodeUplink(Wire.b64d(t.substring(Wire.SMS_UP_PREFIX.length)))
            assertEquals(10L + i, d.seq)
            assertEquals(i == texts.size - 1, d.sos)          // flags ride on the newest text only
            got += d.fixes.size
        }
        assertEquals(60, got)
    }

    // ---------- REPORT flag + S2E (Python vectors, 17 Oct night) ----------

    @Test fun reportVectorsMatchPython() {
        assertEquals("ARgJAD8CsL-FO5CsngGUodMHhAeQA6sCHFZlbGFjaGVyeSBtYWluIHJkIHdhaXN0IGRlZXABAw",
            Wire.b64e(Wire.encodeUplink(Uplink(seq = 9, fixes = fixes(2), batteryPct = 63, report = 1, reportPeople = 3,
                note = "Velachery main rd waist deep"))))
        assertEquals("ARAKAH8BsL-FO5CsngGUodMHBwA", Wire.b64e(Wire.encodeUplink(Uplink(seq = 10, fixes = fixes(1), report = 7))))
        val d = Wire.decodeUplink(Wire.encodeUplink(Uplink(seq = 9, fixes = fixes(2), report = 2, reportPeople = 12, sos = true, note = "x")))
        assertEquals(listOf<Any?>(2, 12, true, "x"), listOf<Any?>(d.report, d.reportPeople, d.sos, d.note))
        try { Wire.decodeUplink(byteArrayOf(1, 16, 1, 0, 127, 0, 0, 0)); fail("kind 0 accepted") } catch (_: WireException) {}
        val texts = Wire.uplinkSms(Uplink(seq = 1, fixes = fixes(60), report = 1, reportPeople = 2))
        assertEquals(List(texts.size - 1) { null } + 1, texts.map { Wire.decodeUplink(Wire.b64d(it.substring(3))).report })
    }

    @Test fun ackSmsMatchesPython() {
        assertEquals("S2A AQYC", Wire.ackSms(6, Wire.F_SAFE))
        assertEquals("S2A AawCGQ", Wire.ackSms(300, Wire.F_SOS or Wire.F_NOTE or Wire.F_REPORT))
        val a = Wire.parseAckSms("S2A AawCGQ")
        assertEquals(300L, a.seq); assertEquals(25, a.flags)
    }

    @Test fun emergencySmsMatchesPython() {
        val t = Wire.emergencySms(3, "cyclone", "Cyclone Michaung - Chennai (DEMO replay)")
        assertEquals("S2E AQMBQ3ljbG9uZSBNaWNoYXVuZyAtIENoZW5uYWkgKERFTU8gcmVwbGF5KQ", t)
        val e = Wire.parseEmergencySms(t)
        assertEquals(listOf<Any>(3L, "cyclone", "Cyclone Michaung - Chennai (DEMO replay)"), listOf<Any>(e.emergencyId, e.kind, e.name))
        assertEquals("S2E AQwCV2F5YW5hZCBsYW5kc2xpZGVzIC0gS2VyYWxh", Wire.emergencySms(12, "flood", "Wayanad landslides — Kerala"))
        assertEquals(Wire.MAX_EM_NAME, Wire.parseEmergencySms(Wire.emergencySms(1, "flood", "x".repeat(90))).name.length)
    }

    // ---------- downlink ----------

    @Test fun routeSmsMatchesPythonFitsAndKeepsEnds() {
        val line = line400()
        val t = Wire.routeSms(12, 2430.0, "road flooded", line)
        assertEquals("S2R AQzzAQJvb2RuQXNjc2hOZ2pIa3hG", t)
        assertTrue(t.length <= Wire.SMS_MAX)
        val r = Wire.parseRouteSms(t)
        assertEquals(listOf<Any>(12L, 2430L, "road flooded"), listOf<Any>(r.shelterId, r.distanceM, r.reason))
        assertEquals(line[0][0], r.coords[0][0], 1e-5)
        assertEquals(line.last()[1], r.coords.last()[1], 1e-5)

        assertEquals("S2R AQVSA29vZG5Bc2NzaE5rSHdCc0RrSA", Wire.routeSms(5, 815.0, "shelter full",
            listOf(doubleArrayOf(80.2209, 12.9716), doubleArrayOf(80.2215, 12.9731), doubleArrayOf(80.2230, 12.9740))))
        assertEquals("S2R AQMAAA", Wire.routeSms(3, 0.0, "update", emptyList()))
    }

    @Test fun simplifyMatchesPython() {
        assertEquals(2, Wire.simplify(listOf(doubleArrayOf(80.0, 13.0), doubleArrayOf(80.001, 13.0), doubleArrayOf(80.002, 13.0)), 5.0).size)
        assertEquals(267, Wire.simplify(line400(), 10.0).size)
        assertEquals(201, Wire.simplify(line400(), 40.0).size)
    }

    // ---------- ping policy ----------

    @Test fun riskReportsOftenSafeRarelyLowBatteryStretches() {
        assertEquals(120, Wire.nextPingS("RESCUE", true, false, 80))
        assertEquals(300, Wire.nextPingS("OK", true, false, 80))
        assertEquals(900, Wire.nextPingS("OK", false, false, 80))
        assertEquals(1800, Wire.nextPingS("OK", false, true, 80))
        assertEquals(900, Wire.nextPingS("OK", true, false, 10))
    }
}
