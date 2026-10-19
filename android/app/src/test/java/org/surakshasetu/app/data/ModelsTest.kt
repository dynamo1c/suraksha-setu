package org.surakshasetu.app.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** Shelter kind / status parsing (docs/SHELTER_WORKFLOW.md) and the Home "nearest official shelter". */
class ModelsTest {
    private val areaJson = """
        {"emergency": null, "hazards": [], "roads": [], "sensors": [], "reports": [],
         "shelters": [
           {"id": 71, "name": "DEMO Engineering College", "la": 12.94247, "lo": 77.50441, "cap": 900, "free": 900, "ph": null, "km": 2.1, "k": "official", "st": "standby"},
           {"id": 53, "name": "qeq", "la": 12.96804, "lo": 77.50149, "cap": 200, "free": 180, "km": 0.4, "k": "camp", "st": "open"},
           {"id": 80, "name": "Govt School", "la": 12.97, "lo": 77.51, "cap": 300, "free": 300, "km": 1.0, "k": "building", "st": "open"},
           {"id": 9, "name": "Old row", "la": 12.9, "lo": 77.5, "cap": 10, "free": 10, "km": 5.0}
         ]}
    """.trimIndent()

    @Test fun areaShelterKindAndStatus() {
        val s = Area.parse(areaJson).shelters
        assertEquals(listOf("official", "camp", "building", "official"), s.map { it.kind })
        assertEquals(listOf("standby", "open", "open", "open"), s.map { it.status })   // missing "k"/"st" = official / open
        assertEquals("Engineering College", s[0].name)                                     // DEMO prefix dropped
    }

    @Test fun syncShelterKind() {
        val st = SyncState.parse("""{"tr": true, "e": {"id": 9, "n": "Cyclone - qeq", "k": "flood"},
            "sh": {"id": 53, "n": "qeq", "la": 12.968, "lo": 77.5015, "st": "open", "k": "camp"}, "v": 7}""")
        assertEquals("camp", st.shelter!!.kind)
        assertEquals("official", SyncState.parse("""{"sh": {"id": 1, "n": "X", "la": 1.0, "lo": 2.0}}""").shelter!!.kind)
    }

    @Test fun shelterIcons() {
        assertEquals("shelter_standby", shelterIcon("official", "standby"))
        assertEquals("shelter", shelterIcon("official", "open"))
        assertEquals("shelter_mine", shelterIcon("official", "open", mine = true))
        assertEquals("shelter_building", shelterIcon("building"))
        assertEquals("shelter_mine_camp", shelterIcon("camp", mine = true))
    }

    @Test fun nearestOfficialOnly() {
        val s = Area.parse(areaJson).shelters
        // From the camp's spot: the camp and the building are nearer, but only official shelters count.
        val (best, km) = nearestOfficial(s, 12.968, 77.5015)!!
        assertEquals(71L, best.id)
        assertEquals(2.9, km, 0.2)
        assertNull(nearestOfficial(s, 13.08, 80.27))     // Chennai: nothing within 10 km
    }
}
