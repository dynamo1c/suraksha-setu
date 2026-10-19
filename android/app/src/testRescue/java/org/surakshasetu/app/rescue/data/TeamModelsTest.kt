package org.surakshasetu.app.rescue.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.surakshasetu.app.wire.Wire

/** GET /api/team/sync and friends, parsed from fixtures written from docs/RESCUE_CONTRACT.md. */
class TeamModelsTest {

    /** The contract's team state, field for field (times as the server writes them: ISO with offset). */
    private val sync = """
    {"v": 3141592653,
     "team": {"id": 4, "name": "Boat 3", "kind": "boat", "capacity": 8, "status": "busy"},
     "emergency": {"id": 3, "name": "Cyclone Michaung - Chennai", "z": "${Wire.encodePolyline(listOf(doubleArrayOf(80.20, 12.95), doubleArrayOf(80.25, 12.95), doubleArrayOf(80.25, 13.00)))}"},
     "tasks": [
       {"id": 17, "kind": "cluster", "status": "searching", "priority": 142.5, "lat": 12.9716, "lon": 80.2209,
        "label": "Velachery, 3 people", "households": 2, "reasons": ["SOS pressed", "in a 90% flood zone 3 h"],
        "people": [
          {"id": 501, "name": "Lakshmi R", "age": 67, "gender": "female", "phone": "9876500001", "blood_group": "B+",
           "medical_notes": "Diabetic, insulin", "needs": {"elderly": 1, "disabled": 0, "pregnant": 0},
           "fix": {"lat": 12.97161, "lon": 80.22093, "at": "2023-12-04T09:10:00+00:00"}, "battery": 23},
          {"id": 502, "name": "Arun", "age": null, "gender": null, "phone": null, "blood_group": null, "medical_notes": null,
           "needs": {"elderly": 0, "disabled": 0, "pregnant": 1}, "fix": null, "battery": null}
        ],
        "question": {"kind": "see_team", "asked_at": "2023-12-04T09:20:00+00:00", "deadline": "2023-12-04T09:30:00+00:00"},
        "reply": {"kind": "see_team_no", "reason": "stuck_roof", "people_left": 3, "at": "2023-12-04T09:24:30+00:00"},
        "dismiss_allowed": false,
        "messages": [
          {"id": 90, "from": "cc", "name": "Command center", "text": "Boat 3, the family is on the roof", "at": "2023-12-04T09:25:00+00:00"},
          {"id": 91, "from": "citizen", "name": "Lakshmi R", "text": "We can hear a boat", "at": "2023-12-04T09:26:00Z"}
        ],
        "updated_at": "2023-12-04T09:26:00+00:00"},
       {"id": 18, "kind": "zone", "status": "assigned", "priority": 80, "lat": 12.95, "lon": 80.21,
        "label": "Sweep: Pallikaranai marsh", "households": 0, "reasons": [], "people": [], "question": null, "reply": null,
        "dismiss_allowed": false, "messages": [], "updated_at": "2023-12-04T08:00:00+00:00"},
       {"id": 12, "kind": "cluster", "status": "closed", "priority": 300, "lat": 12.9, "lon": 80.2, "label": "Done one",
        "households": 1, "reasons": [], "people": [], "question": null, "reply": null, "dismiss_allowed": false, "messages": [],
        "updated_at": "2023-12-04T07:00:00+00:00"}
     ],
     "channel": [{"id": 70, "from": "cc", "name": "Command center", "text": "All boats: fuel at Velachery depot", "at": "2023-12-04T08:30:00+00:00"},
                 {"id": 71, "from": "team", "name": "Ravi", "text": "Boat 3 ok", "at": "2023-12-04T08:31:00+00:00"}]}
    """.trimIndent()

    @Test fun parsesTheContractState() {
        val s = TeamState.parse(sync)
        assertEquals(3141592653L, s.v)
        assertEquals(Team(4, "Boat 3", "boat", 8, "busy"), s.team)
        assertEquals(3L, s.emergency!!.id)
        assertEquals(3, s.emergency!!.zone.size)
        assertEquals(80.25, s.emergency!!.zone[1][0], 1e-9)          // [lon, lat]
        assertEquals(3, s.tasks.size)
        assertEquals(2, s.channel.size)
        assertEquals("team", s.channel[1].from)
    }

    @Test fun parsesATaskWithPeopleQuestionReplyAndThread() {
        val t = TeamState.parse(sync).tasks[0]
        assertEquals(17L, t.id); assertEquals("cluster", t.kind); assertEquals("searching", t.status)
        assertEquals(142.5, t.priority, 0.0); assertEquals(2, t.households)
        assertEquals(listOf("SOS pressed", "in a 90% flood zone 3 h"), t.reasons)
        assertTrue(t.active); assertFalse(t.final); assertFalse(t.isZone)
        assertEquals(2, t.peopleCount)

        val p = t.people[0]
        assertEquals("Lakshmi R", p.name); assertEquals(67, p.age); assertEquals("B+", p.bloodGroup)
        assertEquals("Diabetic, insulin", p.medicalNotes); assertEquals(listOf("Elderly"), p.needs)
        assertEquals(12.97161, p.fixLat!!, 1e-9); assertEquals(1701681000000L, p.fixAtMs)   // 2023-12-04T09:10Z
        assertEquals(23, p.battery)
        val q = t.people[1]
        assertNull(q.age); assertNull(q.phone); assertNull(q.medicalNotes); assertFalse(q.hasFix); assertNull(q.battery)
        assertEquals(listOf("Pregnant"), q.needs)

        assertEquals(Question("see_team", 1701681600000L, 1701682200000L), t.question)
        val r = t.reply!!
        assertEquals("see_team_no", r.kind); assertEquals("stuck_roof", r.reason); assertEquals(3, r.peopleLeft); assertTrue(r.negative)
        assertFalse(t.dismissAllowed)
        assertEquals(listOf(90L, 91L), t.messages.map { it.id })
        assertEquals("citizen", t.messages[1].from)
        assertEquals(1701681960000L, t.messages[1].atMs)              // "Z" suffix works too
    }

    @Test fun activeTasksAreByPriorityAndSkipFinishedOnes() {
        val s = TeamState.parse(sync)
        assertEquals(listOf(17L, 18L), s.activeTasks.map { it.id })
        assertTrue(s.tasks.first { it.id == 18L }.isZone)
        assertTrue(s.tasks.first { it.id == 12L }.final)
    }

    @Test fun acceptsWireCodesInsteadOfNames() {
        // A server may send the Wire codes (status 3 = en_route, reply 2 = rescued_no, reason 7 = medical, from 2 = cc).
        val t = TeamTask.parse(org.json.JSONObject("""
            {"id": 5, "status": 3, "reply": {"kind": 2, "reason": 7, "people_left": 1, "at": 1701681000},
             "question": {"kind": 1, "asked_at": 1701681000, "deadline": 1701681600},
             "messages": [{"id": 1, "from": 2, "name": "", "text": "hi", "at": "2023-12-04T09:10:00"}]}"""))
        assertEquals("en_route", t.status)
        assertEquals("rescued_no", t.reply!!.kind); assertEquals("medical", t.reply!!.reason)
        assertEquals(1701681000000L, t.reply!!.atMs)                  // epoch seconds -> ms
        assertEquals("confirm", t.question!!.kind)
        assertEquals("cc", t.messages[0].from)
        assertEquals(1701681000000L, t.messages[0].atMs)              // no offset = UTC
        assertEquals("Task 5", t.label)                                // missing label
    }

    @Test fun toleratesAnEmptyOrMinimalState() {
        val s = TeamState.parse("""{"v": 0}""")
        assertNull(s.team); assertNull(s.emergency); assertTrue(s.tasks.isEmpty()); assertTrue(s.channel.isEmpty())
        val t = TeamTask.parse(org.json.JSONObject("""{"id": 9}"""))
        assertEquals("open", t.status); assertEquals("cluster", t.kind); assertNull(t.question); assertNull(t.reply)
        assertEquals(0L, t.updatedAtMs)
    }

    @Test fun needsCanBeFlags() {
        val p = Person.parse(org.json.JSONObject("""{"id": 1, "name": "A", "needs": {"elderly": true, "disabled": 2, "pregnant": false}}"""))
        assertEquals(listOf("Elderly", "2 disabled"), p.needs)
    }

    @Test fun routePointsBecomeLonLat() {
        val r = TeamRoute.parse("""{"distance_m": 2450.5, "time_s": 600, "points": [[12.97, 80.22], [12.98, 80.23]]}""", "car")
        assertEquals(2450.5, r.distanceM, 0.0); assertEquals(600.0, r.timeS, 0.0)
        assertEquals(80.22, r.points[0][0], 0.0); assertEquals(12.97, r.points[0][1], 0.0)
    }

    @Test fun dropOffsAreOpenInScopeSheltersWithFreePlaces() {
        val d = DropOff.parseList("""[
            {"id": 1, "name": "DEMO Govt School", "lat": 12.9, "lon": 80.2, "capacity": 300, "status": "open", "in_scope": true, "assigned": 120, "checked_in": 80, "kind": "official"},
            {"id": 2, "name": "Closed hall", "lat": 12.9, "lon": 80.2, "capacity": 100, "status": "standby"},
            {"id": 3, "name": "Far camp", "lat": 13.5, "lon": 80.2, "capacity": 50, "status": "open", "in_scope": false}]""")
        assertEquals(1, d.size)
        assertEquals("Govt School", d[0].name)
        assertEquals(180, d[0].free)
    }

    @Test fun timeParsing() {
        assertEquals(0L, timeMs(null)); assertEquals(0L, timeMs("")); assertEquals(0L, timeMs("garbage"))
        assertEquals(1701681000000L, timeMs("2023-12-04T14:40:00+05:30"))
        assertEquals(1701681000000L, timeMs(1701681000000L))
        assertNotNull(timeMs("2023-12-04T09:10:00.123456+00:00").takeIf { it == 1701681000123L })
    }
}
