package org.surakshasetu.app.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Evacuation order, broadcasts, "at the shelter" and shelter jobs in the sync state. */
class OrdersTest {
    @Test fun parsesOrdersAndShelterParts() {
        val s = SyncState.parse("""
            {"tr": true, "v": 3,
             "ev": {"id": 4, "l": "EVACUATE", "z": "Velachery", "lb": "2023-12-04T05:00:00+00:00", "ia": "2023-12-04T06:30:00+00:00",
                    "m": "EVACUATE: Velachery: leave now", "v": true},
             "bc": [{"id": 9, "l": "urgent", "x": "Water rising", "at": "2023-12-04T04:50:00+00:00"},
                    {"id": 7, "l": "info", "x": "Stay indoors", "at": "2023-12-04T03:00:00+00:00"}],
             "in": {"id": 17, "n": "DEMO Govt School"},
             "sr": [{"id": 3, "r": "food", "rl": "Food distribution", "s": "asked", "st": "2023-12-04T06:30:00+00:00", "en": "2023-12-04T10:30:00+00:00"}]}
        """.trimIndent())
        val e = s.evac!!
        assertTrue(e.evacuate); assertTrue(e.vulnerable); assertEquals("Velachery", e.zone)
        assertEquals(isoMs("2023-12-04T05:00:00Z"), e.leaveByMs)
        assertEquals(listOf(9L, 7L), s.broadcasts.map { it.id }); assertEquals("urgent", s.broadcasts[0].level)
        assertEquals("Govt School", s.atShelter!!.name)                 // the demo prefix is dropped
        assertTrue(s.roles.single().asked); assertEquals("Food distribution", s.roles[0].label)
    }

    @Test fun absentPartsAreEmpty() {
        val s = SyncState.parse("""{"tr": true, "v": 1}""")
        assertNull(s.evac); assertNull(s.atShelter)
        assertTrue(s.broadcasts.isEmpty()); assertTrue(s.roles.isEmpty())
    }
}
